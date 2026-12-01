"""CQC's location and provider records as models, and the care home built from a location."""

import json
from datetime import date
from pathlib import Path

import pytest
from pydantic.alias_generators import to_camel
from support.cqc import LOCATION, PROVIDER

from app.carehomes.cqc_models import (
    CqcLocation,
    CqcProvider,
    LocationPage,
    care_home_from,
    provider_from,
    to_date,
)


def test_location_reads_cqcs_shape():
    location = CqcLocation.model_validate(LOCATION)
    assert location.postal_address_line1 == "1 Example Street"
    assert location.registration_date == date(2011, 1, 17)
    assert location.last_inspection.date == date(2025, 5, 6)
    assert location.regulated_activities[0].contacts[0].person_roles == ["Registered Manager"]
    assert location.current_ratings.overall.key_question_ratings[4].name == "Well-led"
    assert location.historic_ratings[0].overall.rating == "Good"
    assert location.reports[0].related_documents[0].document_type == "Use of Resources"
    asg = location.assessment[0].ratings.asg_ratings[0]
    assert asg.key_question_ratings[0].percengtage_score == "58"
    assert location.is_care_home and location.is_registered


def test_location_tolerates_an_empty_record_and_odd_dates():
    location = CqcLocation.model_validate({"registrationDate": "soon", "lastInspection": {}})
    assert location.registration_date is None
    assert location.location_id == "" and not location.is_care_home
    assert to_date("2025-06-20T00:00:00Z") == to_date("20/06/2025") == to_date("20 June 2025")


def test_care_home_from_a_location():
    home = care_home_from(CqcLocation.model_validate(LOCATION), provider_name="Example Care Ltd")
    assert home.model_dump() == {
        "location_id": "1-101",
        "name": "Ty Example",
        "also_known_as": "The Example",
        "brand_name": "BRAND Example Care",
        "address": "1 Example Street, Redland",
        "town": "Bristol",
        "county": "",
        "postcode": "BS1 9ZZ",
        "local_authority": "Bristol, City of",
        "region": "South West",
        "constituency": "Bristol Central",
        "latitude": 51.454513,
        "longitude": -2.58791,
        "rating": "Requires improvement",
        "rating_published": date(2025, 6, 20),
        "rating_safe": "Requires improvement",
        "rating_effective": "Good",
        "rating_caring": "Good",
        "rating_responsive": "Good",
        "rating_well_led": "Requires improvement",
        "last_inspected": date(2025, 5, 6),
        "registered": date(2011, 1, 17),
        "beds": 42,
        "inspection_category": "Residential social care",
        "service_types": ["Care home service with nursing"],
        "specialisms": ["Dementia", "Caring for adults over 65 yrs"],
        "regulated_activities": ["Accommodation for persons who require nursing or personal care"],
        "phone": "01234567890",
        "website": "https://www.example.org",
        "provider_id": "1-9",
        "provider_name": "Example Care Ltd",
    }
    assert list(home.key_question_ratings) == [
        "Safe",
        "Effective",
        "Caring",
        "Responsive",
        "Well-led",
    ]


def assessed(rating: str, on: str, status: str = "Current") -> dict:
    return {
        "assessmentPlanPublishedDateTime": f"{on} 09:00:00",
        "ratings": {
            "asgRatings": [
                {
                    "name": "Care Homes",
                    "rating": rating,
                    "status": status,
                    "assessmentDate": on,
                    "keyQuestionRatings": [
                        {"name": "Safe", "rating": rating},
                        {"name": "Caring", "rating": "No Approved Rating"},
                    ],
                }
            ]
        },
    }


def test_a_rating_from_the_newer_assessment_framework_is_used():
    # Homes assessed since 2024 carry the rating under `assessment`, with no `currentRatings`.
    record = {k: v for k, v in LOCATION.items() if k not in {"currentRatings", "lastInspection"}}
    record["assessment"] = [
        assessed("Good", "2024-04-04"),
        assessed("Requires Improvement", "2025-08-15"),
        assessed("Inadequate", "2026-01-01", status="Historic"),
    ]
    home = care_home_from(CqcLocation.model_validate(record))
    assert home is not None
    assert (home.rating, home.rating_safe, home.rating_caring) == (
        "Requires improvement",
        "Requires improvement",
        "Not rated",
    )
    assert (home.rating_published, home.last_inspected) == (date(2025, 8, 15), date(2025, 8, 15))

    # An older assessment does not displace a later rating, and a later one does.
    older = care_home_from(
        CqcLocation.model_validate(LOCATION | {"assessment": [assessed("Good", "2001-01-01")]})
    )
    assert (
        older is not None
        and older.rating == care_home_from(CqcLocation.model_validate(LOCATION)).rating
    )
    later = care_home_from(
        CqcLocation.model_validate(
            LOCATION | {"assessment": [assessed("Outstanding", "2099-01-01")]}
        )
    )
    assert later is not None and later.rating == "Outstanding"


def test_only_registered_care_homes_with_coordinates_become_care_homes():
    for change in (
        {"careHome": "N"},
        {"registrationStatus": "Deregistered"},
        {"onspdLatitude": None},
        {"locationId": ""},
    ):
        assert care_home_from(CqcLocation.model_validate(LOCATION | change)) is None, change
    unrated = care_home_from(CqcLocation.model_validate(LOCATION | {"currentRatings": None}))
    assert (unrated.rating, unrated.rating_safe, unrated.key_question_ratings) == (
        "Not rated",
        None,
        {},
    )


def test_provider_reads_cqcs_shape():
    provider = CqcProvider.model_validate(
        {
            "providerId": "1-9",
            "locationIds": ["1-101", "1-102"],
            "organisationType": "Provider",
            "ownershipType": "Organisation",
            "companiesHouseNumber": "01234567",
            "name": "Example Care Ltd",
            "registrationDate": "2010-10-01",
            "regulatedActivities": [
                {
                    "name": "Personal care",
                    "code": "RA1",
                    "nominatedIndividual": {"personGivenName": "A", "personFamilyName": "Person"},
                }
            ],
            "reports": [
                {
                    "linkId": "p1",
                    "reportDate": "2024-01-01",
                    "reportUri": "/reports/p1",
                    "reportType": "Provider",
                    "inspectionLocations": [{"locationId": "1-101"}],
                }
            ],
        }
    )
    assert provider.location_ids == ["1-101", "1-102"]
    assert provider.regulated_activities[0].nominated_individual.person_family_name == "Person"
    assert provider.reports[0].inspection_locations[0].location_id == "1-101"


def test_provider_from_a_cqc_provider():
    provider = provider_from(CqcProvider.model_validate(PROVIDER))
    assert provider.model_dump() == {
        "provider_id": "1-9",
        "name": "Example Care Ltd",
        "also_known_as": "",
        "brand_name": "BRAND Example Care",
        "kind": "Social Care Org",
        "ownership_type": "Organisation",
        "companies_house_number": "01234567",
        "charity_number": "",
        "address": "2 Head Office Road",
        "town": "Bristol",
        "county": "",
        "postcode": "BS2 8ZZ",
        "region": "South West",
        "phone": "01234000000",
        "website": "https://www.example.org",
        "registered": date(2010, 10, 1),
        "care_homes": 0,
    }
    assert provider.cqc_url == "https://www.cqc.org.uk/provider/1-9"
    assert provider_from(CqcProvider.model_validate({"name": "No id"})) is None


def test_location_list_page():
    page = LocationPage.model_validate(
        {
            "total": 2,
            "page": 1,
            "perPage": 1,
            "totalPages": 2,
            "nextPageUri": "/locations?page=2",
            "locations": [
                {"locationId": "1-101", "locationName": "Ty Example", "postCode": "BS1 9ZZ"}
            ],
        }
    )
    assert (page.total_pages, page.locations[0].location_id) == (2, "1-101")


# ---------------------------------------------------------------- CQC's published schemas
# src/app/carehomes/schemas holds CQC's JSON schemas for the syndication API, as published.


@pytest.mark.parametrize(
    ("schema", "model"),
    [("Syndication_Location_Id.json", CqcLocation), ("Syndication_Provider_Id.json", CqcProvider)],
)
def test_the_models_read_every_property_cqc_schemas_name(schema, model):
    path = Path(__file__).parents[3] / "src/app/carehomes/schemas" / schema
    properties = set(json.loads(path.read_text())["properties"])
    read = {field.alias or to_camel(name) for name, field in model.model_fields.items()}
    assert properties - read == set(), f"{model.__name__} does not read these"
    assert read - properties == set(), f"{schema} does not name these"
