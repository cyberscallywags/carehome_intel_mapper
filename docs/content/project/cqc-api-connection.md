# Connecting to the CQC API

The code that talks to the Care Quality Commission's syndication API is in place and tested
against a stand-in. What it still needs is a subscription key, which only you can request.
This page is the list of steps to finish the connection, and how to tell it worked.

## What is already done

| Piece | Where |
|---|---|
| The client: key header, paging, waiting and retrying when asked to slow down | `src/app/carehomes/cqc_api.py` |
| CQC's location and provider shapes, checked against CQC's JSON schemas | `src/app/carehomes/cqc_models.py`, `src/app/carehomes/schemas/` |
| The connection test | `uv run task ingest --check` |
| The full import | `uv run task ingest --api` |
| The live record for one home | `GET /carehomes/{location_id}/cqc` |
| The provider that owns each home, and the live record for one | `GET /providers/{provider_id}`, `GET /providers/{provider_id}/cqc` |
| Settings | `CQC_API_KEY`, `CQC_API_URL`, `CQC_PARTNER_CODE` |

## Steps to complete it

- [ ] **1. Register.** Sign up at the [CQC API portal](https://api-portal.service.cqc.org.uk)
  and activate the account from the email it sends.
- [ ] **2. Get a subscription key.** Request one in the portal. Once granted it is on your
  profile page, as a primary and a secondary key; either works.
- [ ] **3. Give the key to the app.** Put it in a file named `.env` in the project folder.
  Git ignores that file. Do not put it in `.env.test`, which is committed.

    ```bash
    CQC_API_KEY=your-key-here
    ```

- [ ] **4. Test the connection.**

    ```bash
    uv run task ingest --check
    ```

    It makes two requests and writes nothing. When the connection works it prints the number
    of care homes CQC lists and the name and rating of the first one:

    ```text
    Connected to https://api.service.cqc.org.uk/public/v1: it lists 14,000 care homes.
      Read 1-000000001, Example House: Good
    ```

    (The count and the home here are made up; yours will differ.)

- [ ] **5. Load the data.** This reads every care home, one request each, so allow several
  minutes. It writes `data/carehomes.json`.

    ```bash
    uv run task ingest --api
    ```

    Or skip this step: with the key set and no `data/carehomes.json`, `uv run task up`
    starts the API, which reads CQC's API in the background and fills the map when done.

- [ ] **6. Restart the API** so it loads the new snapshot: stop and start `uv run task dev`,
  or `docker compose restart api`.
- [ ] **7. Check the live record.** Take a location id from the map and open
  `http://localhost:8000/carehomes/<location_id>/cqc`. It should return CQC's full record.
- [ ] **8. Set the key where the app runs.** For Docker, the `api` service takes
  `CQC_API_KEY` from your shell or from the env file: add it to `.env.production` (never
  committed) for production. Only the live record needs the key at run time.

## If the test fails

| What it says | What to do |
|---|---|
| `Set CQC_API_KEY to your subscription key` | The app found no key. Check `.env` is in the project folder and the line starts `CQC_API_KEY=`. |
| `The CQC API refused the subscription key (HTTP 401)` | The key is wrong or not active yet. Copy it again from your profile page on the portal. |
| `The CQC API request failed` | The API could not be reached or returned an error. Try again later; check `CQC_API_URL` if you changed it. |

When trying the API by hand, send the key as the `Ocp-Apim-Subscription-Key` header. A
request with no key header at all was answered with HTTP 502, not 401, when this page was
written (November 2026), so a 502 from `curl` usually means the header is missing.

```bash
curl -H "Ocp-Apim-Subscription-Key: $CQC_API_KEY" \
  "https://api.service.cqc.org.uk/public/v1/locations?careHome=Y&perPage=1"
```

## Good to know

- CQC may give your organisation a partner code. If it does, set `CQC_PARTNER_CODE` and it
  is added to every request.
- The data is published under the Open Government Licence v3.0. The app already shows the
  attribution; keep it.
- The spreadsheet route (`uv run task ingest --download`) needs no key. It lacks the five
  key-question ratings and the last inspection date. See [Care home data](care-home-data.md).
