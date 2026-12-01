"""The care home map (app.carehomes.mapview)."""

from support.cqc import LOCATION

from app.carehomes.cqc_models import CqcLocation, care_home_from
from app.carehomes.mapview import render_map
from app.carehomes.store import sample_snapshot
from app.models import CareHome, CareHomeDataset


def home(location_id: str = "1-1", **fields) -> CareHome:
    defaults = {"name": "Ty Example", "latitude": 51.7, "longitude": -5.0, "postcode": "SA73 2JA"}
    return CareHome(location_id=location_id, **(defaults | fields))


def test_map_has_a_marker_row_and_a_key_for_every_rating():
    snapshot = sample_snapshot()
    html = render_map(snapshot.homes, snapshot.dataset)
    assert '"Harbour View (sample)"' in html
    assert "Outstanding (3)" in html and "Not rated (2)" in html
    assert "Sample data: these homes are made up" in html
    assert "markerClusterGroup" in html


def test_map_text_cannot_become_markup():
    evil = home(name="</script><script>alert(1)</script>")
    html = render_map([evil], focus=evil)
    assert "<script>alert(1)" not in html
    assert "openPopup" in html


def test_map_of_nothing_says_so():
    html = render_map([], CareHomeDataset(source="cqc-directory", name="x.ods"))
    assert "No care homes match this search" in html
    assert "made up" not in html


def test_map_popup_carries_the_key_question_ratings():
    home = care_home_from(CqcLocation.model_validate(LOCATION))
    html = render_map([home])
    assert "[2, 1, 1, 1, 2]" in html  # Safe .. Well-led as rating numbers
    assert "'Safe', 'Effective', 'Caring', 'Responsive', 'Well-led'" in html
