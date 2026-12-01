"""The CQC API client (app.carehomes.cqc_api), against a stand-in for CQC's API (no network)."""

import httpx
import pytest
from support.cqc import BASE, KEY, cqc_client

from app.carehomes.cqc_api import CqcApi, CqcApiError


async def test_reads_every_care_home_with_who_runs_it(cqc):
    stages = []
    async with cqc_client(cqc, partner_code="ScallywagsTest") as api:
        homes, providers = await api.care_homes(progress=lambda *step: stages.append(step))
    assert [(h.location_id, h.name, h.provider_name) for h in homes] == [
        ("1-101", "Ty Example", "Example Care Ltd"),
        ("1-102", "Ail Example", "Example Care Ltd"),
    ]
    assert homes[0].rating_well_led == "Requires improvement"
    assert [(p.provider_id, p.ownership_type, p.companies_house_number) for p in providers] == [
        ("1-9", "Organisation", "01234567")
    ]
    paths = [r.url.path.removeprefix("/public/v1") for r in cqc.requests]
    assert paths.count("/locations") == 2 and paths.count("/providers/1-9") == 1
    assert all(r.url.params["partnerCode"] == "ScallywagsTest" for r in cqc.requests)
    assert stages == [("care homes", 3, 3), ("providers", 1, 1)]


async def test_waits_as_long_as_the_api_asks_then_retries(cqc):
    waits = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    cqc.throttle = 2
    async with cqc_client(cqc, sleep=sleep) as api:
        assert (await api.location("1-101")).name == "Ty Example"
    assert waits == [3.0, 3.0]


async def test_a_refused_key_says_where_to_find_the_right_one(cqc):
    async with cqc_client(cqc, key="wrong") as api:
        with pytest.raises(CqcApiError, match="CQC_API_KEY.*api-portal.service.cqc.org.uk"):
            await api.location("1-101")


async def test_one_record_cqc_cannot_serve_does_not_stop_the_import(cqc):
    def flaky(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/locations/1-102"):
            return httpx.Response(500)
        return cqc(request)

    waits: list[float] = []
    async with CqcApi(BASE, KEY, transport=httpx.MockTransport(flaky), sleep=_record(waits)) as api:
        homes, _ = await api.care_homes()
    assert [home.location_id for home in homes] == ["1-101"]
    assert len(waits) == 4  # the 500 was retried before the record was left out


def _record(waits: list[float]):
    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    return sleep


async def test_without_the_provider_requests_homes_keep_only_the_providers_id(cqc):
    async with cqc_client(cqc) as api:
        homes, providers = await api.care_homes(provider_names=False)
    assert providers == []
    assert {(h.provider_id, h.provider_name) for h in homes} == {("1-9", "")}
    assert not any("/providers/" in r.url.path for r in cqc.requests)
