"""Fetch care homes from the Care Quality Commission and write the snapshot the API loads.

    uv run task ingest data/2_November_2026_HSCA_Active_Locations.ods   # one you downloaded
    uv run task ingest --download     # find this month's spreadsheet on CQC's site and fetch it
    uv run task ingest --api          # read CQC's API instead; needs CQC_API_KEY
    uv run task ingest --check        # test the connection to CQC's API; writes nothing

The spreadsheet is CQC's "care directory with filters", linked from
https://www.cqc.org.uk/about-us/transparency/using-cqc-data and updated monthly. The API is
updated daily and adds the five key-question ratings, the last inspection date and the record
of the provider that owns each home, at one request per home and one per provider. Either way
the result is `data/carehomes.json` (CAREHOMES_FILE); restart the API to load it.
"""

import argparse
import asyncio
import logging
import re
import sys
from pathlib import Path
from urllib.parse import urljoin

import httpx

from app.carehomes import ATTRIBUTION
from app.carehomes.cqc_api import CqcApi, CqcApiError
from app.carehomes.cqc_models import care_home_from
from app.carehomes.directory import Report, file_date, read_directory
from app.carehomes.store import CareHomeStore, Snapshot, owners, write_snapshot
from app.config import Settings, get_settings
from app.meta import get_meta
from app.models import RATINGS, CareHome, CareHomeDataset

log = logging.getLogger(__name__)

DIRECTORY_LINK = re.compile(r'href="([^"]+HSCA_Active_Locations[^"]*\.ods)"', re.I)


class IngestError(RuntimeError):
    """Something the person running the command can put right; the message says how."""


def user_agent() -> str:
    meta = get_meta()
    return f"{meta.slug}/{meta.version}"


def download_directory(
    page_url: str, folder: Path, transport: httpx.BaseTransport | None = None
) -> Path:
    """Find the care directory on CQC's data page and save it under `folder`; returns the file.
    A copy already there is kept, so running this twice in a month downloads once."""
    manual = (
        f"Download 'Care directory with filters' from {page_url} in a browser, then run: "
        "uv run task ingest <the file>"
    )
    headers = {"User-Agent": user_agent()}
    with httpx.Client(
        headers=headers, timeout=120, follow_redirects=True, transport=transport
    ) as client:
        try:
            page = client.get(page_url)
            page.raise_for_status()
            if not (link := DIRECTORY_LINK.search(page.text)):
                raise IngestError(f"No link to the care directory was found on the page. {manual}")
            url = urljoin(page_url, link.group(1))
            target = folder / url.rsplit("/", 1)[-1]
            if target.is_file():
                return target
            folder.mkdir(parents=True, exist_ok=True)
            partial = target.with_suffix(".part")
            with client.stream("GET", url) as resp:
                resp.raise_for_status()
                with partial.open("wb") as out:
                    for chunk in resp.iter_bytes():
                        out.write(chunk)
            partial.replace(target)
            return target
        except httpx.HTTPStatusError as exc:
            raise IngestError(
                f"CQC's site answered HTTP {exc.response.status_code} for {exc.request.url}; it "
                f"turns away some automated downloads. {manual}"
            ) from exc
        except httpx.HTTPError as exc:
            raise IngestError(f"Could not reach CQC's site ({exc}). {manual}") from exc


def from_directory(path: Path) -> tuple[Snapshot, Report]:
    if not path.is_file():
        raise IngestError(f"{path} is not a file")
    report = Report()
    try:
        homes = read_directory(path, report)
    except (ValueError, KeyError, OSError) as exc:
        raise IngestError(f"Could not read {path.name}: {exc}") from exc
    dataset = CareHomeDataset(
        source="cqc-directory", name=path.name, as_of=file_date(path.name), count=len(homes)
    )
    return Snapshot(dataset=dataset, homes=homes), report


def api_key(settings: Settings) -> str:
    if settings.cqc_api_key is None:
        raise IngestError(
            "Set CQC_API_KEY to your subscription key. Register and request one at "
            "https://api-portal.service.cqc.org.uk (it is on your profile page afterwards)."
        )
    return settings.cqc_api_key.get_secret_value()


async def check_api(settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> str:
    """Ask CQC's API for the care home count and one record; returns what to tell the person."""
    key = api_key(settings)
    try:
        async with CqcApi(
            settings.cqc_api_url, key, settings.cqc_partner_code, transport=transport
        ) as api:
            total, location = await api.check()
    except CqcApiError as exc:
        raise IngestError(str(exc)) from exc
    except httpx.HTTPError as exc:
        raise IngestError(f"The CQC API request failed: {exc}") from exc
    lines = [f"Connected to {settings.cqc_api_url}: it lists {total:,} care homes."]
    if location is not None:
        home = care_home_from(location, "")
        rating = home.rating if home else "no coordinates, so it would be left out"
        lines.append(f"  Read {location.location_id}, {location.name}: {rating}")
    return "\n".join(lines)


async def from_api(
    settings: Settings,
    provider_names: bool = True,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Snapshot:
    key = api_key(settings)

    def progress(stage: str, done: int, total: int) -> None:
        print(f"  {stage}: {done:,} of {total:,}", flush=True)

    try:
        async with CqcApi(
            settings.cqc_api_url,
            key,
            settings.cqc_partner_code,
            transport=transport,
        ) as api:
            homes, providers = await api.care_homes(
                provider_names=provider_names, progress=progress
            )
    except CqcApiError as exc:
        raise IngestError(str(exc)) from exc
    except httpx.HTTPError as exc:
        raise IngestError(f"The CQC API request failed: {exc}") from exc
    dataset = CareHomeDataset(source="cqc-api", name=settings.cqc_api_url, count=len(homes))
    return Snapshot(dataset=dataset, homes=homes, providers=providers)


def wants_api_load(settings: Settings, current: CareHomeDataset | None) -> bool:
    """Whether the API should read CQC's API itself when it starts: there is a key, no snapshot
    file to load, and the store holds nothing real yet."""
    return (
        settings.cqc_api_key is not None
        and not settings.carehomes_file.is_file()
        and (current is None or current.source == "sample")
    )


async def load_from_api(
    store: CareHomeStore,
    settings: Settings,
    transport: httpx.AsyncBaseTransport | None = None,
) -> CareHomeDataset | None:
    """Read every care home from CQC's API and put them in the store: what the API does in
    the background when it starts with a key and no data (`wants_api_load`). The snapshot is
    also saved to CAREHOMES_FILE where that can be written, so the next start loads the file.
    A failure is logged, not raised: the store keeps what it had."""
    log.info("reading care homes from %s; the map fills when this finishes", settings.cqc_api_url)
    try:
        snapshot = await from_api(settings, transport=transport)
        if not snapshot.homes:
            log.error("CQC's API returned no care homes; keeping the current data")
            return None
        await store.replace(snapshot)
    except IngestError as exc:
        log.error("could not load care homes from CQC's API: %s", exc)
        return None
    except Exception:
        log.exception("could not load care homes from CQC's API")
        return None
    log.info("loaded %d care homes from CQC's API", len(snapshot.homes))
    try:
        await asyncio.to_thread(write_snapshot, settings.carehomes_file, snapshot)
    except OSError:  # e.g. the read-only ./data mount in docker compose; the store has them
        log.info("did not save %s (not writable)", settings.carehomes_file)
    return await store.dataset()


def summary(homes: list[CareHome]) -> str:
    counts = {rating: sum(home.rating == rating for home in homes) for rating in RATINGS}
    return ", ".join(f"{rating} {count:,}" for rating, count in counts.items())


def parse(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="task ingest", description="Write the care home snapshot from CQC's public data."
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("file", nargs="?", type=Path, help="CQC's care directory (.ods or .csv)")
    source.add_argument("--download", action="store_true", help="fetch the directory from CQC")
    source.add_argument("--api", action="store_true", help="read CQC's API (needs CQC_API_KEY)")
    source.add_argument(
        "--check", action="store_true", help="test the connection to CQC's API; writes nothing"
    )
    parser.add_argument(
        "--no-provider-names",
        action="store_true",
        help="with --api: skip the extra request per provider for its record; homes keep the "
        "provider's id but not its name",
    )
    parser.add_argument("--out", type=Path, help="snapshot to write (default: CAREHOMES_FILE)")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse(argv)
    settings = get_settings()
    out: Path = args.out or settings.carehomes_file
    try:
        if args.check:
            print(asyncio.run(check_api(settings)))
            return 0
        if args.api:
            print(f"Reading care homes from {settings.cqc_api_url} ...")
            snapshot = asyncio.run(from_api(settings, provider_names=not args.no_provider_names))
        else:
            path = args.file or download_directory(settings.cqc_data_page, out.parent)
            print(f"Reading {path} ...")
            snapshot, report = from_directory(path)
            print(f"  {report.rows:,} locations, {report.care_homes:,} of them care homes")
            for reason, count in report.skipped.items():
                print(f"  left out {count:,}: {reason}")
        if not snapshot.homes:
            raise IngestError("No care homes were found, so nothing was written.")
    except IngestError as exc:
        print(f"ingest: {exc}", file=sys.stderr)
        return 1
    write_snapshot(out, snapshot)
    print(
        f"Wrote {len(snapshot.homes):,} care homes, run by {len(owners(snapshot)):,} providers, "
        f"to {out}"
    )
    print(f"  {summary(snapshot.homes)}")
    print(f"  {ATTRIBUTION}")
    print("Restart the API to load them.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
