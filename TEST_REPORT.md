# ProductLens backend test report

**19 December 2026 · India · Overall PARTIAL.** The backend completed real discovery, extraction, storage and rereads. The limits are provider access, catalog coverage and identification when a label lacks unique evidence. No frontend was built.

## How verification worked

- On Windows, Python 3.14.6 ran FastAPI against local SQLite. Tesseract 5.4 used English. Package installation, imports, compilation and `pip check` passed. Windows blocked the optional ZXing DLL. It was removed and replaced with Python scanline decoding.
- `python -m pytest -q` passed **44 tests**. They cover input routing, GTIN check digits, EAN and UPC symbols, bad images, blocked destinations, mixed DNS answers, redirect controls, robots rules, rate limits, model and pack conflicts, API errors, upload privacy and SQLite round trips. Starlette emitted one HTTPX TestClient deprecation warning. Unit symbols and reduced markup are separate from the live checks.
- **PASS** for an actual loopback Uvicorn process. HTTP health returned 200 with OCR available. A request to research a loopback URL was blocked and the saved response matched the subsequent GET. The server shut down cleanly.
- `python -m scripts.verify_live` sent inputs through FastAPI in-process with a fresh database. Each run was read back by ID and compared in full. A second network read checked the source JSON or HTML without invoking the application extractor. Where access allowed, image bytes were fetched and decoded. A second read of the same source checks extraction accuracy. It does not independently substantiate advertised claims.
- Each live script writes an ignored local database and results JSON under `runtime/`. Source entries include requested and final URLs, redirects, UTC times, HTTP outcomes and SHA-256 digests for successful bodies. Each observed value is stored with its extraction locator. Cached sitemaps retain the original time and a cache flag. Prices below apply only to these retrievals.

## Five input modes

| Input | Result | What the source confirmed |
| --- | --- | --- |
| Name | PASS | [Reliance Digital](https://www.reliancedigital.in/product/ninja-blast-portable-cordless-blender-denim-blue-bc151innv-mpclop-10069960) returned the Ninja Blast blender, model BC151INNV, denim blue, ₹3,999. The description, model specification, a feature statement and a 1000 × 1000 product image were checked. This was a model match. |
| URL | PASS | [Decathlon India](https://www.decathlon.in/p/8502149/hiking-backpack-10-l-arpenaz-50-blue) returned the blue Quechua Arpenaz 50 backpack, 10 L, SKU 8502149, ₹299. The page description and a 2500 × 2500 image were checked. |
| Pasted description | PARTIAL | [The Whole Truth](https://thewholetruthfoods.com/products/crunchy-peanut-butter-with-dates-925-single) supplied the 925 g offer at ₹596, SKU F1910009. The 325 g offer at ₹219, SKU F1910010, was retained as a conflict. The ingredient entries were peanut and date powder with source values 85 and 15. The no-added-sugar statement was present in the description. Fields and image URL passed. The image host returned 403 for robots.txt, so the image was not fetched. |
| Food barcode | PASS after cooldown | [Open Food Facts](https://world.openfoodfacts.org/api/v3.6/product/8901058900194) matched 8901058900194 to Maggi 2 minute noodle. The first live check verified name, brand, ingredients, image URL and exact GTIN. The input came from an [independent product listing](https://shelfpedia.com/en-in/product/8901058900194-2-minute-noodle/). During the repeat run a 503 on text search triggered a host cooldown. A targeted recheck passed at 16:35 IST with the same response digest as the original. |
| Beauty barcode | PASS | [Open Beauty Facts](https://world.openbeautyfacts.org/api/v3.6/product/8901030913006) matched 8901030913006 to Vaseline Intensive Care Advanced Repair Lightly Scented Body Lotion. A second read agreed on GTIN, name, brand, ingredients and the image URL. |
| Photo | PASS for reference photo, PARTIAL for generalization | A [real bottle photo](https://images.openbeautyfacts.org/images/products/890/103/091/3006/front_en.6.400.jpg) was sent as a multipart file without a product name. Local OCR yielded the search words “INTENSIVE Care advanced”. Open Beauty Facts returned four candidates. Text alone put the correct one third. Comparing local thumbnails to the four permitted source images moved it to first. The reference image was identical, so this is a visual match and does not validate arbitrary angles or establish a scanned GTIN. |

The original proof is in `runtime/proof-20261219T105427Z/` from 16:24 IST. The updated proof is in `runtime/proof-20261219T105951Z/` from 16:29–16:30 IST. The updated six-case run had four PASS, one PARTIAL and one BLOCKED. It returned a nonzero exit code for the blocked lookup. SQLite integrity and foreign-key checks passed on both databases.

After the cooldown, `python -m scripts.verify_live --case food_gtin` completed successfully. The evidence and independent reread are in `runtime/proof-20261219T110515Z/`. The latest outcome for each of the six cases totals **five PASS and one PARTIAL**. This includes the identical-reference photo check and spans separate runs. The food image host remains blocked.

## Blind catalog checks

`python -m scripts.holdout` selected entries randomly from public Indian sitemaps after implementation. The backend received only names derived from the product slugs. The verifier retained the expected URLs outside the search code. It compared the top result and INR offer with a new read of each exact URL. This tests discovery within indexed catalogs. It does not measure general-web recall or performance on arbitrary consumer phrasing.

| Newly selected listing | Result | Verified offer |
| --- | --- | --- |
| [Decathlon Arpenaz Fresh camping shelter](https://www.decathlon.in/p/8648483/camping-shelter-arpenaz-fresh-instant-canopy-8-person) | PASS | ₹9,999, eight-person model, likely title match |
| [Reliance Digital pTron Solero M241](https://www.reliancedigital.in/product/ptron-1m-solero-m241-24a-micro-usb-charging-cable-white-l5mmh7) | PASS | ₹99, white cable, model match |
| [The Whole Truth nuts, fruit and seeds muesli](https://thewholetruthfoods.com/products/nuts-fruits-seeds-muesli-350g-2) | PASS | ₹279, 350 g offer, likely title match |

The initial sampler had a **FAIL** when it selected a category URL instead of a product. Its [cycle pump](https://www.decathlon.in/p/8543432/cycling-mountain-bike-hand-pump) and [DJI camera](https://www.reliancedigital.in/product/dji-osmo-pocket-4-standard-combo-action-camera-black-mrahib-10261891) checks passed at ₹849 and ₹63,990. The product-path filter was fixed before drawing the three new cases above. Original and corrected evidence are under `runtime/holdout-20261219T105741Z/` and `runtime/holdout-20261219T105825Z/`. The corrected run completed at 16:28 IST. Both databases passed integrity and foreign-key checks.

## Access and remaining limits

| Capability | Result | Scope |
| --- | --- | --- |
| Indian listing and brand discovery | PARTIAL | Live public sitemaps located retailer and brand-store pages. The adapter examines a small directory and at most one product child sitemap per host. No exhaustive coverage or universal manufacturer authentication. |
| DuckDuckGo HTML | BLOCKED | HTTP 202. No results counted. No challenge solving or alternate access attempted. |
| SearXNG | BLOCKED | Adapter implemented. No authorized JSON endpoint was configured and no local SearXNG installation or Docker executable was found. Live SearXNG results remain unverified. |
| Open Facts | PARTIAL | Both product APIs returned exact records. Beauty text search worked. Food text search returned either no named results or HTTP 503. Cross-catalog 404 responses are retained separately. |
| Restricted hosts | BLOCKED | Observed BigBasket 403, and 429 on several store pages including the boAt brand site. A TLS verification error on Croma was respected. Robots and access denials stop retrieval. |
| Safety and input limits | PASS for tested cases | Public address checks, pinned connections, TLS checks, redirects, limits and evidence round trips passed the checks described above. This was not an independent security audit. |
| Camera barcodes and OCR | PARTIAL | Check digits passed GTIN-8, UPC-A, EAN-13 and GTIN-14 tests. Clear, axis-aligned EAN-8, EAN-13 and UPC-A symbols passed generated-symbol tests. Real skewed or damaged barcodes, indigenous-language OCR and general image recognition remain unverified. |

Static HTML, public structured data and documented APIs are supported. JavaScript-only or restricted pages can yield no usable evidence. Results remain source-specific, and the system does not assert that a marketing claim is true. See RESUME.md for commands and configuration.
