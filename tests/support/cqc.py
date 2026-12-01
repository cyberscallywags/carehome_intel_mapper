"""CQC stand-ins for the tests: a location record in CQC's shape, a fake of its API, and
builders for its care directory spreadsheet. Nothing here touches the network."""

import zipfile

import httpx
from pydantic import SecretStr

from app.carehomes.cqc_api import KEY_HEADER, CqcApi
from app.config import Settings

BASE = "https://cqc.test/public/v1"
KEY = "test-subscription-key"


class FakeCqc:
    """Three locations (one not a care home) from one provider, two per list page. Counts
    requests, checks the key, and can ask the client to slow down."""

    def __init__(self) -> None:
        self.locations = {
            "1-101": LOCATION,
            "1-102": LOCATION | {"locationId": "1-102", "name": "Ail Example"},
            "1-103": LOCATION | {"locationId": "1-103", "careHome": "N"},
        }
        self.requests: list[httpx.Request] = []
        self.throttle = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.headers.get(KEY_HEADER) != KEY:
            return httpx.Response(401, json={"message": "Access denied due to invalid key"})
        if self.throttle:
            self.throttle -= 1
            return httpx.Response(429, headers={"Retry-After": "3"})
        path = request.url.path.removeprefix("/public/v1")
        if path == "/locations":
            assert request.url.params["careHome"] == "Y"
            page = int(request.url.params["page"])
            ids = sorted(self.locations)[(page - 1) * 2 : page * 2]
            return httpx.Response(
                200,
                json={
                    "total": 3,
                    "page": page,
                    "totalPages": 2,
                    "locations": [{"locationId": i, "locationName": "x"} for i in ids],
                },
            )
        if path.startswith("/locations/"):
            found = self.locations.get(path.rsplit("/", 1)[-1])
            return httpx.Response(200, json=found) if found else httpx.Response(404, json={})
        if path == "/providers/1-9":
            return httpx.Response(200, json=PROVIDER)
        return httpx.Response(404, json={})


def cqc_client(cqc: FakeCqc, key: str = KEY, **options) -> CqcApi:
    """The real client, talking to the fake."""
    return CqcApi(BASE, key, transport=httpx.MockTransport(cqc), **options)


def cqc_settings(**changes) -> Settings:
    """Settings that point at the fake, with its key."""
    return Settings(cqc_api_url=BASE, cqc_api_key=SecretStr(KEY), **changes)


# A location in the shape of CQC's Syndication_Location_Id.json schema.
LOCATION = {
    "locationId": "1-101",
    "providerId": "1-9",
    "organisationType": "Location",
    "type": "Social Care Org",
    "name": "Ty Example",
    "alsoKnownAs": "The Example",
    "brandName": "BRAND Example Care",
    "registrationStatus": "Registered",
    "registrationDate": "2011-01-17",
    "numberOfBeds": 42,
    "website": "www.example.org",
    "postalAddressLine1": "1 Example Street",
    "postalAddressLine2": "Redland",
    "postalAddressTownCity": "Bristol",
    "region": "South West",
    "postalCode": "bs1 9zz",
    "onspdLatitude": 51.454513,
    "onspdLongitude": -2.58791,
    "careHome": "Y",
    "mainPhoneNumber": "01234567890",
    "constituency": "Bristol Central",
    "localAuthority": "Bristol, City of",
    "lastInspection": {"date": "2025-05-06"},
    "lastReport": {"publicationDate": "2025-06-20"},
    "regulatedActivities": [
        {
            "name": "Accommodation for persons who require nursing or personal care",
            "code": "RA2",
            "contacts": [
                {
                    "personTitle": "Ms",
                    "personGivenName": "A",
                    "personFamilyName": "Manager",
                    "personRoles": ["Registered Manager"],
                }
            ],
        }
    ],
    "gacServiceTypes": [{"name": "Nursing homes", "description": "Care home service with nursing"}],
    "inspectionCategories": [
        {"code": "S2", "name": "Community based adult social care services"},
        {"code": "S1", "primary": "true", "name": "Residential social care"},
    ],
    "specialisms": [{"name": "Dementia"}, {"name": "Caring for adults over 65 yrs"}],
    "currentRatings": {
        "overall": {
            "rating": "Requires improvement",
            "reportDate": "2025-06-20",
            "reportLinkId": "abc",
            "keyQuestionRatings": [
                {
                    "name": "Safe",
                    "rating": "Requires improvement",
                    "reportDate": "2025-06-20",
                    "reportLinkId": "abc",
                },
                {
                    "name": "Effective",
                    "rating": "Good",
                    "reportDate": "2025-06-20",
                    "reportLinkId": "abc",
                },
                {
                    "name": "Caring",
                    "rating": "Good",
                    "reportDate": "2025-06-20",
                    "reportLinkId": "abc",
                },
                {
                    "name": "Responsive",
                    "rating": "Good",
                    "reportDate": "2025-06-20",
                    "reportLinkId": "abc",
                },
                {
                    "name": "Well-led",
                    "rating": "Requires improvement",
                    "reportDate": "2025-06-20",
                    "reportLinkId": "abc",
                },
            ],
        },
        "reportDate": "2025-06-20",
    },
    "historicRatings": [
        {
            "reportLinkId": "old",
            "reportDate": "2022-03-01",
            "overall": {
                "rating": "Good",
                "keyQuestionRatings": [{"name": "Safe", "rating": "Good"}],
            },
        }
    ],
    "reports": [
        {
            "linkId": "abc",
            "reportDate": "2025-06-20",
            "reportUri": "/reports/abc",
            "relatedDocuments": [
                {"documentUri": "/reports/abc/1", "documentType": "Use of Resources"}
            ],
        }
    ],
    "assessment": [
        {
            "title": "Assessment",
            "assessmentDate": "2025-05-06",
            "assessmentPlanStatus": "Published",
            "assessmentPlanPublishedDateTime": "2025-06-20T09:00:00Z",
            "ratings": {
                "asgRatings": [
                    {
                        "name": "Overall",
                        "rating": "Requires improvement",
                        "keyQuestionRatings": [
                            {
                                "name": "Safe",
                                "rating": "Requires improvement",
                                "percengtageScore": "58",
                            }
                        ],
                    }
                ]
            },
        }
    ],
    "somethingCqcAddsLater": {"ignored": True},
}


# The provider that runs it, in the shape of CQC's Syndication_Provider_Id.json schema.
PROVIDER = {
    "providerId": "1-9",
    "locationIds": ["1-101", "1-102", "1-103"],
    "organisationType": "Provider",
    "ownershipType": "Organisation",
    "type": "Social Care Org",
    "name": "Example Care Ltd",
    "brandName": "BRAND Example Care",
    "companiesHouseNumber": "01234567",
    "charityNumber": "",
    "registrationStatus": "Registered",
    "registrationDate": "2010-10-01",
    "website": "www.example.org",
    "postalAddressLine1": "2 Head Office Road",
    "postalAddressTownCity": "Bristol",
    "region": "South West",
    "postalCode": "bs2 8zz",
    "mainPhoneNumber": "01234000000",
}


# ---------------------------------------------------------------- the care directory spreadsheet

HEADINGS = [
    "Location ID",
    "Location HSCA start date",
    "Care home?",
    "Location Name",
    "Location Telephone Number",
    "Location Web Address",
    "Care homes beds",
    "Location Latest Overall Rating",
    "Publication Date",
    "Location Region",
    "Location Local Authority",
    "Location Street Address",
    "Location Address Line 2",
    "Location City",
    "Location County",
    "Location Postal Code",
    "Location Latitude",
    "Location Longitude",
    "Provider ID",
    "Provider Name",
    "Service type - Care home service with nursing",
    "Service type - Care home service without nursing",
    "Service user band - Dementia",
    "Service user band - Younger Adults",
    "Regulated activity - Accommodation for persons who require nursing or personal care",
    "Location Primary Inspection Category",
    "Location Parliamentary Constituency",
    "Brand Name",
]


def directory_row(**changes: str) -> list[str]:
    row = {
        "Location ID": "1-101",
        "Location HSCA start date": "2011-01-17",
        "Care home?": "Y",
        "Location Name": "Ty Example",
        "Location Telephone Number": "01234567890",
        "Location Web Address": "www.example.org",
        "Care homes beds": "42",
        "Location Latest Overall Rating": "Requires improvement",
        "Publication Date": "2025-06-20",
        "Location Region": "South West",
        "Location Local Authority": "Bristol, City of",
        "Location Street Address": "1 Example Street",
        "Location Address Line 2": "Redland",
        "Location City": "Bristol",
        "Location County": "",
        "Location Postal Code": "bs1 9zz",
        "Location Latitude": "51.454513",
        "Location Longitude": "-2.587910",
        "Provider ID": "1-9",
        "Provider Name": "Example Care Ltd",
        "Service type - Care home service with nursing": "Y",
        "Service type - Care home service without nursing": "",
        "Service user band - Dementia": "Y",
        "Service user band - Younger Adults": "",
        "Regulated activity - Accommodation for persons who require nursing or personal care": "Y",
        "Location Primary Inspection Category": "Residential social care",
        "Location Parliamentary Constituency": "Bristol Central",
        "Brand Name": "-",
    } | changes
    return [row[heading] for heading in HEADINGS]


def cell(value: str, kind: str = "string", repeat: int = 1) -> str:
    stored = {"float": f' office:value="{value}"', "date": f' office:date-value="{value}"'}
    repeated = f' table:number-columns-repeated="{repeat}"' if repeat > 1 else ""
    shown = "shown differently" if kind != "string" else value
    body = f"<text:p>{shown}</text:p>" if value else ""
    return (
        f'<table:table-cell office:value-type="{kind}"{stored.get(kind, "")}{repeated}>'
        f"{body}</table:table-cell>"
    )


def write_ods(path, sheets: dict[str, list[str]]) -> None:
    """A minimal .ods: `sheets` maps a sheet name to its rows, each a string of cell XML."""
    tables = "".join(
        f'<table:table table:name="{name}">'
        + "".join(f"<table:table-row>{row}</table:table-row>" for row in rows)
        + '<table:table-row table:number-rows-repeated="1048000"><table:table-cell '
        'table:number-columns-repeated="16384"/></table:table-row></table:table>'
        for name, rows in sheets.items()
    )
    content = (
        '<?xml version="1.0" encoding="UTF-8"?><office:document-content '
        'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
        'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
        f"<office:body><office:spreadsheet>{tables}</office:spreadsheet></office:body>"
        "</office:document-content>"
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("mimetype", "application/vnd.oasis.opendocument.spreadsheet")
        archive.writestr("content.xml", content)


def directory_file(path) -> None:
    rows = [HEADINGS, directory_row(), directory_row(**{"Location ID": "1-102", "Care home?": "N"})]
    write_ods(path, {"HSCA_Active_Locations": ["".join(cell(v) for v in row) for row in rows]})
