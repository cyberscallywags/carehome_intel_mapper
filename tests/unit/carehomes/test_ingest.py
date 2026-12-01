"""The ingest command (`uv run task ingest`) and the read the API does itself at start-up,
against a stand-in for CQC's API and site (no network)."""

import httpx
import pytest
from pydantic import SecretStr
from support.cqc import BASE, cqc_settings, directory_file

from app.carehomes import ingest
from app.carehomes.store import MemoryCareHomeStore, read_snapshot, sample_snapshot
from app.config import Settings
from app.meta import get_meta


async def test_ingest_from_the_api(cqc):
    snapshot = await ingest.from_api(cqc_settings(), transport=httpx.MockTransport(cqc))
    assert (snapshot.dataset.source, snapshot.dataset.name, snapshot.dataset.count) == (
        "cqc-api",
        BASE,
        2,
    )
    assert [(p.provider_id, p.name) for p in snapshot.providers] == [("1-9", "Example Care Ltd")]
    with pytest.raises(ingest.IngestError, match="Set CQC_API_KEY"):
        await ingest.from_api(Settings(cqc_api_key=None))


async def test_api_start_reads_cqc_when_there_is_a_key_and_no_data(cqc, tmp_path):
    out = tmp_path / "data" / "carehomes.json"
    config = cqc_settings().model_copy(update={"carehomes_file": out})
    store = MemoryCareHomeStore()
    await store.replace(sample_snapshot())
    assert ingest.wants_api_load(config, await store.dataset())
    assert not ingest.wants_api_load(Settings(cqc_api_key=None, carehomes_file=out), None)

    dataset = await ingest.load_from_api(store, config, transport=httpx.MockTransport(cqc))
    assert dataset is not None and (dataset.source, dataset.count) == ("cqc-api", 2)
    assert [home.location_id for home in store.homes] == ["1-102", "1-101"]
    assert (await store.provider("1-9")).care_homes == 2
    saved = read_snapshot(out)  # saved, so the next start loads the file
    assert (saved.dataset.count, len(saved.providers)) == (2, 1)
    assert not ingest.wants_api_load(config, dataset)


async def test_api_start_keeps_its_data_when_cqc_cannot_be_read(cqc, tmp_path):
    config = Settings(
        cqc_api_url=BASE, cqc_api_key=SecretStr("wrong"), carehomes_file=tmp_path / "c.json"
    )
    store = MemoryCareHomeStore()
    await store.replace(sample_snapshot())
    assert await ingest.load_from_api(store, config, transport=httpx.MockTransport(cqc)) is None
    assert (await store.dataset()).source == "sample"


async def test_check_proves_the_connection_with_two_requests(cqc):
    said = await ingest.check_api(cqc_settings(), transport=httpx.MockTransport(cqc))
    assert f"Connected to {BASE}: it lists 3 care homes." in said
    assert "Read 1-101, Ty Example: Requires improvement" in said
    assert len(cqc.requests) == 2
    assert cqc.requests[0].url.params["perPage"] == "1"


async def test_check_says_what_is_wrong_with_the_key(cqc):
    with pytest.raises(ingest.IngestError, match="Set CQC_API_KEY"):
        await ingest.check_api(Settings(cqc_api_key=None))
    with pytest.raises(ingest.IngestError, match="refused the subscription key"):
        await ingest.check_api(
            Settings(cqc_api_url=BASE, cqc_api_key=SecretStr("wrong")),
            transport=httpx.MockTransport(cqc),
        )


def test_check_command_writes_nothing(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(ingest, "get_settings", lambda: Settings(cqc_api_key=None))
    out = tmp_path / "carehomes.json"
    assert ingest.main(["--check", "--out", str(out)]) == 1
    assert "Set CQC_API_KEY" in capsys.readouterr().err
    assert not out.exists()


def test_ingest_command_writes_the_snapshot_from_a_spreadsheet(tmp_path, capsys):
    source = tmp_path / "2_November_2026_HSCA_Active_Locations.ods"
    directory_file(source)
    out = tmp_path / "data" / "carehomes.json"
    assert ingest.main([str(source), "--out", str(out)]) == 0
    snapshot = read_snapshot(out)
    assert [h.name for h in snapshot.homes] == ["Ty Example"]
    assert (snapshot.dataset.source, str(snapshot.dataset.as_of)) == ("cqc-directory", "2026-11-02")
    printed = capsys.readouterr().out
    assert "2 locations, 1 of them care homes" in printed
    assert "Wrote 1 care homes, run by 1 providers" in printed
    assert "Requires improvement 1" in printed and "Open Government Licence" in printed


def test_ingest_command_explains_a_wrong_file(tmp_path, capsys):
    wrong = tmp_path / "CQC_directory.csv"
    wrong.write_text("Name,Postcode\nTy Example,BS1 9ZZ\n")
    out = tmp_path / "carehomes.json"
    assert ingest.main([str(wrong), "--out", str(out)]) == 1
    assert "care directory with filters" in capsys.readouterr().err
    assert not out.exists()
    assert ingest.main([str(tmp_path / "missing.ods"), "--out", str(out)]) == 1


def cqc_site(tmp_path, status: int = 200):
    source = tmp_path / "source.ods"
    directory_file(source)
    fetched = []

    def handler(request: httpx.Request) -> httpx.Response:
        fetched.append(str(request.url))
        assert request.headers["User-Agent"].startswith(f"{get_meta().slug}/")
        if request.url.path.endswith("using-cqc-data"):
            link = "/system/files/2026-11/2_November_2026_HSCA_Active_Locations.ods"
            return httpx.Response(200, text=f'<a href="{link}">Care directory with filters</a>')
        return httpx.Response(status, content=source.read_bytes() if status == 200 else b"")

    return httpx.MockTransport(handler), fetched


def test_download_finds_the_directory_and_fetches_it_once(tmp_path):
    transport, fetched = cqc_site(tmp_path)
    page = "https://www.cqc.test/about-us/transparency/using-cqc-data"
    path = ingest.download_directory(page, tmp_path / "data", transport)
    assert path.name == "2_November_2026_HSCA_Active_Locations.ods"
    assert fetched[1] == "https://www.cqc.test/system/files/2026-11/" + path.name
    assert ingest.from_directory(path)[0].dataset.count == 1
    ingest.download_directory(page, tmp_path / "data", transport)
    assert len(fetched) == 3  # the page again, but not the file


def test_download_refused_says_how_to_do_it_by_hand(tmp_path):
    transport, _ = cqc_site(tmp_path, status=403)
    page = "https://www.cqc.test/about-us/transparency/using-cqc-data"
    with pytest.raises(ingest.IngestError, match="HTTP 403.*in a browser.*task ingest <the file>"):
        ingest.download_directory(page, tmp_path / "data", transport)
    assert not list((tmp_path / "data").glob("*.ods"))
