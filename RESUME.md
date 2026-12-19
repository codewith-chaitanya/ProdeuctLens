# Resume ProductLens

Backend only. Start with AGENTS.md, PROGRESS.md and TEST_REPORT.md. Source files and tests are checkpointed in local Git. There is no frontend or public deployment.

## Start on this Windows machine

From the project root in PowerShell, run the following command.

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --workers 1 --no-proxy-headers --no-access-log
```

Use one worker because admission control, robots caching and host throttling are process-local. Stop the server with Ctrl+C. No server needs to be left running between sessions.

For a clean installation use Python 3.14 on this machine and the following commands.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
& 'C:\Program Files\Tesseract-OCR\tesseract.exe' --list-langs
```

Tesseract 5.4 is already installed with English and orientation data. If absent on another Windows machine, install the open-source engine with `winget install --exact --id UB-Mannheim.TesseractOCR` and verify the executable and English language data. Set `TESSERACT_CMD` to a different executable path if needed. Set `OCR_LANG` only for installed languages. The barcode decoder needs no external binary.

## API

```powershell
$base = 'http://127.0.0.1:8000'
Invoke-RestMethod "$base/health"
$body = @{text='8901058900194'; discover=$false} | ConvertTo-Json
$run = Invoke-RestMethod "$base/research" -Method Post -ContentType 'application/json' -Body $body
$run.observations | ConvertTo-Json -Depth 8
Invoke-RestMethod "$base/research/$($run.id)"
```

- `POST /research` accepts JSON with `text` for a name, pasted description, URL or GTIN. Optional `max_pages` defaults to 4 and allows 1–6 discovered listing pages. Direct URLs, provider queries, sitemaps and barcode lookups are separate.
- Set `discover` to false for a direct page only, or a barcode lookup through Open Facts and previously seen public listing links. This still uses the network. Text-only searches require discovery.
- `POST /research/photo` accepts a JPEG, WebP or PNG in multipart field `file`, up to 8 MiB and 20 megapixels. In PowerShell 7 use `Invoke-RestMethod "$base/research/photo" -Method Post -Form @{file=Get-Item -LiteralPath $path}` with a local photo path.
- `GET /research/{id}` reads saved evidence locally. `GET /openapi.json` exposes the API schema.
- A successful HTTP response can contain a blocked or inconclusive search. Inspect the run status, each source status, and the match and evidence of each observation. `source_id` joins to `sources[].id`. Scores rank leads and are not calibrated probabilities. `direct` means supplied page, `exact` requires a validated GTIN, `model` means matching model number and `visual` indicates nearly identical package pixels. `likely`, `unverified` and `conflict` are weaker or incompatible observations. Do not merge them.
- Images are source URLs. Source statements are unverified claims. Prices are snapshots in the stated currency. Availability, delivery postcode, taxes and discounts can change. A low/high range is distinct from an individual offer.

## Local data and optional providers

The default database is `runtime/productlens.db`. Set `DATABASE_PATH` before startup to choose another local path. This checkout is under OneDrive. Use a non-synced path if the database must stay off cloud storage. Stored data includes input text, OCR text, source URLs, timestamps, body digests, evidence values, locators and retrieval outcomes. Original uploads and comparison thumbnails are not stored. Runtime artifacts are ignored by Git.

Outbound requests include the entered URL, a product barcode or a short query derived from input. Images are read locally and never sent to a search service. For OCR-only searches up to four public candidate images may be fetched for comparison. Avoid private text and signed URLs. Discovery is live, so external network access is required. Only sitemap responses are cached in SQLite for six hours. A blocked host is given a cooldown. Do not work around access controls.

To enable [SearXNG JSON search](https://docs.searxng.org/dev/search_api.html), point `SEARXNG_URL` at an authorized JSON-enabled HTTPS origin, or set `$env:SEARXNG_URL='http://127.0.0.1:8080'` for an existing loopback instance on that port. The operator setting accepts a port only on literal loopback. The exception permits just the fixed search route and disallows redirects. User URLs never have loopback access. No SearXNG instance was configured here.

The Open Food Facts and Open Beauty Facts community records retain their original source URLs. Review [the project API documentation and attribution terms](https://openfoodfacts.github.io/openfoodfacts-server/api/) before redistribution. Product data and photos may have different license terms.

## Verification

```powershell
.\.venv\Scripts\python.exe -X utf8 -m pytest -q
.\.venv\Scripts\python.exe -X utf8 -m scripts.verify_live
.\.venv\Scripts\python.exe -X utf8 -m scripts.holdout
```

The last two commands make live requests and create timestamped folders under `runtime` with a separate evidence database and results JSON. The first live script rereads product records and checks fields and image access. The second selects new products from public catalogs, passes only names to FastAPI, then checks the returned URL and offer against each source. It disables general web engines within its own process. Partial checks require reading the JSON. A failed or fully blocked case returns a nonzero exit code. The test scripts are the only place with named test cases.

For a targeted recheck after a provider has recovered, append `--case food_gtin` or another case name to the `scripts.verify_live` command. Honor any provider cooldown before a new process is started.

## Code guide

- `backend/inputs.py` and `barcodes.py` handle classification, GS1 check digits, OCR and EAN scans.
- `net.py` implements the sole network boundary. `providers.py` contains the provider registry and Indian catalog directory.
- `extract.py` reads public markup and product-scoped JSON. `match.py` evaluates identity and conflicting variants.
- `research.py` coordinates the pipeline, `db.py` persists it and `main.py` exposes FastAPI.
- Keep the project at the backend milestone. Further work should start from the documented coverage gaps or a new user request.
