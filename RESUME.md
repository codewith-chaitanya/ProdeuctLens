# Resume ProductLens

Backend and a capture-only browser extension. Start with AGENTS.md, PROGRESS.md and TEST_REPORT.md. Source files and tests are checkpointed in local Git. There is no main frontend or public deployment.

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

## Consumer analysis

Analysis defaults to local data. No external search, scraping, model download or API key is required to analyse existing evidence. For a first offline run, paste the text from a real package or product page when prompted.

```powershell
$base = 'http://127.0.0.1:8000'
$label = Read-Host 'Paste one line from the label, for example the product name'
$capture = Invoke-RestMethod "$base/capture/label" -Method Post -ContentType 'application/json' -Body (@{text=$label} | ConvertTo-Json)
$body = @{run_ids=@($capture.id)} | ConvertTo-Json -Depth 6
$result = Invoke-RestMethod "$base/analysis" -Method Post -ContentType 'application/json' -Body $body
$result.recommendation
$result.report | Format-List
Invoke-RestMethod "$base/analysis/$($result.id)"
```

One line of text will usually yield Insufficient Evidence. For a live lookup use a public product URL, barcode or product name. A barcode can supply ingredients even when there is no price.

```powershell
$product = Read-Host 'Public product URL, name or GTIN'
$request = @{text=$product; live=$true; preferences=@{budget_inr=2000}}
$decision = Invoke-RestMethod "$base/analysis" -Method Post -ContentType 'application/json' -Body ($request | ConvertTo-Json -Depth 6)
$decision.recommendation
$decision.candidates | ConvertTo-Json -Depth 5
```

The sample budget is optional. Replace it with a personal limit or omit the preferences object. To combine evidence use `run_ids` instead of `text`. Put the primary run first. Use the zero-based `observation_index` of the intended variant from that run. The remaining IDs supply possible corroboration and alternatives. Setting `include_local` to false excludes automatic expansion beyond the requested evidence. The original records are retained.

| Route | Usage |
| --- | --- |
| `POST /analysis` | Provide either `text` or up to ten `run_ids`. Only `text` with explicit `live=true` starts online research. Ambiguous selections return candidates and Insufficient Evidence. |
| `GET /analysis/{id}` | Read a report snapshot with the supporting observations and rule versions. Run analysis again to reflect newer information. |
| `GET /products?q=...` | Search the local FTS5 catalog for names, identifiers and product families. Returns run IDs, observation indices and source URLs. |
| `GET /knowledge?q=...` | Look up local regulations and ingredient background. Omit the query to see all reviewed references. |
| `POST /capture/label` | JSON with `text`. Use one field per line, for example `Name:`, `Brand:`, `GTIN:`, `Model:`, `Net quantity:`, `Ingredients:`, `Claim:`, `Price: ₹…`, `MRP: ₹…`, `Total sugars per 100g:` with grams, or `Spec Warranty:`. Keep the wording faithful to the source. |
| `POST /capture/photo` | Multipart field `file` runs local barcode recognition and OCR. No online search. It retains extracted text and a digest, discarding the image. Use `/research/photo` only for online discovery. |
| `POST /capture/browser` | Import public product JSON-LD, selected metadata and scoped visible declarations. No HTML or script execution. Captures are user-supplied evidence. |

The optional preferences object accepts `budget_inr`, `avoid` (a list of ingredient terms) and `required_specs` (an object of exact field names to required strings). No diagnosis, allergen clearance or certification is inferred. Values in `required_specs` are exact text after trimming and case folding. Use comparable units. Local reports and preferences are stored in the selected SQLite database. This checkout can be synced by OneDrive.

Read `recommendation.label` and `reason` first. Each report line has citation IDs. Resolve them in `citations` for source, field, original value, timestamp and extraction locator, versioned reference, inventory or profile details. Inspect `identity`, `excluded`, `missing`, `offers` and `alternatives` before relying on the result. Offers older than seven days, expired or unavailable offers and user captures cannot establish a verified current deal. MRP arithmetic does not prove a historical discount.

## Install the optional capture extension

1. In Edge or Chromium, open the extensions manager, enable developer mode and load the project's `extension` folder unpacked. Copy the displayed extension ID. The test used a temporary profile and did not install anything in your own browser.
2. In the API terminal set `$env:PRODUCTLENS_EXTENSION_ID = 'your-32-letter-extension-id'`. Replace the entire placeholder, then start or restart the loopback server using the command above. The worker uses port 8000.
3. Click the extension action on a public product page. An OK badge and tooltip give the saved run ID. A ! badge indicates an unsupported page or failed import. Inspect the tooltip and check `/health`, the exact extension ID and the presence of product markup. Never use a capture to circumvent an access restriction.
4. Search `/products` or pass the run ID to `/analysis`. Captures and repeated reads from one merchant do not create independent sellers. Use the publicly displayed variant when selecting an offer. The capture removes page query strings and limits captured fields, so do not use it on personal or restricted pages.

## Research API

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

For the consumer API, run the following from the project root. The first command installs the optional extension test driver. Normal analysis uses only requirements.txt. The extension test requires installed Edge and a free loopback port 8000. It does not use the normal browser profile.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-test.txt
.\.venv\Scripts\python.exe -X utf8 -m pytest -q
.\.venv\Scripts\python.exe -X utf8 -m scripts.check_extension
.\.venv\Scripts\python.exe -X utf8 -m scripts.check_sources
.\.venv\Scripts\python.exe -X utf8 -m scripts.check_analysis
```

The last three use live public evidence. Keep the default rate limits. `check_analysis` can wait a minute when its request budget is exhausted. To repeat a sample, append `--retest runtime/consumer-20261219T112117Z`, or use `--replay runtime/consumer-20261219T112117Z` to reanalyse the saved database offline. These directories are local and ignored by Git. Substitute a newly generated directory on a fresh checkout. For two overlapping runs, pass the older and newer directories to `python -m scripts.check_history` to compare real time-separated observations.

### Original research checks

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
- `capture.py` and `extension/worker.js` handle user-directed imports. `knowledge.py` holds reviewed sources, categories and FTS5 indexes. `analysis.py`, `findings.py` and `decision.py` handle identity, evidence, claim checks, price comparisons and purchase decisions.
- Keep the project at the consumer API milestone. Further work should start from the documented coverage gaps or a new user request.
