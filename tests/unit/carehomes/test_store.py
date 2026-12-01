"""The care home store: the search, and the snapshot loaded at start-up."""

from datetime import date

from app.carehomes.store import (
    MemoryCareHomeStore,
    Query,
    Snapshot,
    load_startup_data,
    owners,
    read_snapshot,
    write_snapshot,
)
from app.models import CareHome, CareHomeDataset, Provider


def home(location_id: str = "1-1", **fields) -> CareHome:
    defaults = {"name": "Ty Example", "latitude": 51.7, "longitude": -5.0, "postcode": "SA73 2JA"}
    return CareHome(location_id=location_id, **(defaults | fields))


async def names(store, **search) -> list[str]:
    _, found = await store.search(Query.of(**search))
    return [h.name.removesuffix(" (sample)") for h in found]


async def test_search_by_name_location_postcode_and_rating(store):
    assert await names(store, name="house RIVERSIDE") == ["Riverside House"]
    assert await names(store, location="london") == ["Kingsmead", "Parkside Lodge"]
    assert await names(store, location="yorkshire leeds") == ["Oak Lodge"]
    assert await names(store, postcode="se1") == ["Kingsmead"]
    assert await names(store, postcode=" s1 9") == ["Beacon Court"]
    assert await names(store, location="london", ratings=["Outstanding"]) == ["Parkside Lodge"]
    assert await names(store, name="nowhere") == []


async def test_search_pages_in_name_order(store):
    total, page = await store.search(Query.of(), limit=3, offset=2)
    assert total == 14
    assert [h.name for h in page] == [
        "Castle Rise (sample)",
        "Cedar Grange (sample)",
        "Harbour View (sample)",
    ]


def linked() -> Snapshot:
    """Three homes: two run by a provider CQC's API gave a record for, one by a provider
    known only from the id and name on the home, and one with no provider at all."""
    return Snapshot(
        dataset=CareHomeDataset(source="cqc-api", name="test"),
        homes=[
            home("1-1", provider_id="1-9", provider_name="Example Care Ltd"),
            home("1-2", name="Ail", provider_id="1-9", provider_name="Example Care Ltd"),
            home("1-3", name="Bryn", provider_id="1-8", provider_name="Another Owner"),
            home("1-4", name="Cwm"),
        ],
        providers=[
            Provider(provider_id="1-9", name="Example Care Ltd", ownership_type="Organisation"),
            Provider(provider_id="1-7", name="Runs no home here"),
        ],
    )


def test_every_home_with_a_provider_id_has_an_owner():
    found = owners(linked())
    assert [(p.provider_id, p.name, p.ownership_type, p.care_homes) for p in found] == [
        ("1-8", "Another Owner", "", 1),
        ("1-9", "Example Care Ltd", "Organisation", 2),
    ]


async def test_homes_are_linked_to_the_provider_that_runs_them():
    memory = MemoryCareHomeStore()
    await memory.replace(linked())
    assert (await memory.dataset()).providers == 2
    assert (await memory.provider("1-9")).care_homes == 2
    assert await memory.provider("1-7") is None
    assert await names(memory, provider="1-9") == ["Ail", "Ty Example"]
    assert await names(memory, provider="1-9", name="ail") == ["Ail"]
    assert await names(memory, provider="1-0") == []


async def test_startup_reloads_a_store_filled_before_homes_had_providers(tmp_path):
    path = tmp_path / "carehomes.json"
    write_snapshot(path, linked())
    memory = MemoryCareHomeStore()
    await load_startup_data(memory, path)
    memory.providers, memory.info = {}, memory.info.model_copy(update={"providers": 0})
    assert (await load_startup_data(memory, path)).providers == 2
    assert await memory.provider("1-8") is not None


async def test_startup_loads_the_sample_until_a_snapshot_exists(tmp_path):
    memory = MemoryCareHomeStore()
    path = tmp_path / "carehomes.json"
    assert (await load_startup_data(memory, path)).source == "sample"

    dataset = CareHomeDataset(source="cqc-directory", name="directory.ods", as_of=date(2026, 11, 2))
    write_snapshot(path, Snapshot(dataset=dataset, homes=[home(), home("1-2", name="Ail")]))
    assert read_snapshot(path).dataset.name == "directory.ods"
    loaded = await load_startup_data(memory, path)
    assert (loaded.source, loaded.count) == ("cqc-directory", 2)
    assert [h.name for h in memory.homes] == ["Ail", "Ty Example"]

    held = memory.homes
    await load_startup_data(memory, path)  # the same snapshot is not loaded twice
    assert memory.homes is held


async def test_startup_survives_a_broken_snapshot(tmp_path):
    path = tmp_path / "carehomes.json"
    path.write_text("{not json")
    assert await load_startup_data(MemoryCareHomeStore(), path) is None
