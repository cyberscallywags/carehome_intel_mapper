"""The API's care home endpoints: search, one home, the map, and CQC's live record."""

import httpx
import pytest
from support.cqc import cqc_client

from app.api.main import app
from app.carehomes import routes
from app.config import Settings


@pytest.fixture
async def client(store):
    app.state.carehomes = store  # ASGITransport skips the lifespan
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://api") as c:
        yield c


async def test_api_search(client):
    r = await client.get("/carehomes", params={"location": "london", "limit": 1})
    body = r.json()
    assert r.status_code == 200
    assert (body["total"], [h["name"] for h in body["items"]]) == (2, ["Kingsmead (sample)"])
    assert body["dataset"]["source"] == "sample"
    r = await client.get("/carehomes", params=[("rating", "Good"), ("rating", "Inadequate")])
    assert r.json()["total"] == 7


async def test_api_rejects_an_unknown_rating(client):
    assert (await client.get("/carehomes", params={"rating": "Bad"})).status_code == 422


async def test_api_one_home(client):
    assert (await client.get("/carehomes/SAMPLE-001")).json()["rating"] == "Outstanding"
    assert (await client.get("/carehomes/none")).status_code == 404


async def test_api_map_is_html_for_the_search(client):
    r = await client.get("/carehomes/map", params={"postcode": "LS1", "focus": "SAMPLE-004"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    assert "Oak Lodge (sample)" in r.text
    assert "The Willows (sample)" in r.text  # the focused home, though outside the search
    assert "Harbour View" not in r.text


async def test_api_provider_and_the_homes_it_runs(client):
    home = (await client.get("/carehomes/SAMPLE-001")).json()
    r = await client.get(f"/providers/{home['provider_id']}")
    assert r.status_code == 200
    assert (r.json()["name"], r.json()["care_homes"]) == ("Sample Care Provider (made up)", 14)
    r = await client.get(f"/providers/{home['provider_id']}/carehomes", params={"limit": 2})
    assert (r.json()["total"], len(r.json()["items"])) == (14, 2)
    r = await client.get("/carehomes", params={"provider": "SAMPLE", "location": "london"})
    assert r.json()["total"] == 2
    assert (await client.get("/carehomes", params={"provider": "none"})).json()["total"] == 0
    assert (await client.get("/providers/none")).status_code == 404
    assert (await client.get("/providers/none/carehomes")).status_code == 404


# ---------------------------------------------------------------- CQC's live record


@pytest.fixture
async def api_client(cqc):
    app.dependency_overrides[routes.get_cqc_api] = lambda: cqc_client(cqc)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://api") as c:
        yield c
    app.dependency_overrides.clear()


async def test_live_cqc_record(api_client):
    r = await api_client.get("/carehomes/1-101/cqc")
    assert r.status_code == 200
    body = r.json()
    assert body["current_ratings"]["overall"]["key_question_ratings"][0] == {
        "name": "Safe",
        "rating": "Requires improvement",
        "report_date": "2025-06-20",
        "report_link_id": "abc",
        "organisation_id": None,
    }
    assert body["historic_ratings"][0]["overall"]["rating"] == "Good"
    assert (await api_client.get("/carehomes/1-999/cqc")).status_code == 404
    assert (await api_client.get("/carehomes/bad id!/cqc")).status_code == 422


async def test_live_cqc_provider_record(api_client):
    r = await api_client.get("/providers/1-9/cqc")
    assert r.status_code == 200
    body = r.json()
    assert (body["name"], body["ownership_type"]) == ("Example Care Ltd", "Organisation")
    assert body["location_ids"] == ["1-101", "1-102", "1-103"]
    assert (await api_client.get("/providers/1-999/cqc")).status_code == 404
    assert (await api_client.get("/providers/bad id!/cqc")).status_code == 422


async def test_live_cqc_record_needs_a_key_on_the_server(monkeypatch):
    monkeypatch.setattr(routes, "get_settings", lambda: Settings(cqc_api_key=None))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://api") as c:
        r = await c.get("/carehomes/1-101/cqc")
    assert r.status_code == 503 and "CQC_API_KEY" in r.json()["detail"]
