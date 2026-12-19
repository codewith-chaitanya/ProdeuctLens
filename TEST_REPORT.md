# ProductLens backend test report

## Consumer decision API · 19 December 2026

**PARTIAL overall.** The consumer API, offline evidence lookup and four new products passed their checks. A second independently accessible seller of an identical verified variant was unavailable. No strongest live endorsement was issued.

| Check | Result | Evidence and limitations |
| --- | --- | --- |
| Original backend and regression suite | PASS | 44 baseline tests passed before changes. The final 64 tests passed, including 20 consumer tests. Python compilation, JavaScript syntax and `pip check` passed. HTTPX TestClient still emits a deprecation warning. |
| Offline API and citations | PASS | Tests denied all calls to the guarded transport while exercising imports, FTS5, lookup, missing data and report retrieval. Saved report JSON matched the response. Source citations were checked against stored field values and locators. |
| Browser extension | PASS for collector and submission | A fresh headless Edge profile loaded the unpacked extension. The test rendered the actual guarded [Decathlon pump page](https://www.decathlon.in/p/8543432/cycling-mountain-bike-hand-pump) with third-party requests and scripts blocked. It ran the extension's collector and submitted the result through its actual service worker. The API saved SKU 8543432 at ₹849. Loopback HTTP analysis properly returned Insufficient Evidence for the capture alone. A GET returned the identical report. The toolbar click itself was not automated. |
| OCR and open product databases | PASS | A [public bottle photo](https://images.openbeautyfacts.org/images/products/890/103/091/3006/front_en.6.400.jpg) was read locally and yielded Insufficient Evidence by itself. The [food record](https://world.openfoodfacts.org/api/v3.6/product/8901058900194) and [beauty record](https://world.openbeautyfacts.org/api/v3.6/product/8901030913006) matched exact GTINs. Second reads confirmed the ingredients. Wheat and fragrance exclusion profiles each produced Not Recommended. Without those preferences the cached records yielded Insufficient Evidence because prices were unavailable. |
| Claim, safety and reliability handling | PASS for scoped rules | Tested supported, contradictory and unverified numeric claims, the sugar-free boundary, non-addition wording, fragrance, negative language, explicit exclusions and missing specifications. Boundary tests exercise rule inputs only. No product safety determination, laboratory result, independent reliability measurement or recall clearance was inferred. |
| Prices and alternatives | PARTIAL | Real prices, MRP arithmetic, a displayed discount, separate pack identities, alternative products and same-merchant history were checked. Two third-party stores failed TLS validation and the power-bank manufacturer's page returned 429. No alternative price was attributed to the exact model without proof. |
| Five recommendation labels | PARTIAL live coverage | Four labels occurred in live or saved-data checks. The Recommended eligibility gate passed a truth-table test, including rejection when each prerequisite is removed. No two qualifying same-GTIN merchants were available to demonstrate that label end to end. |

### Newly selected Indian listings

The sampler selected product URLs randomly within category filters before field inspection. Each price and product name was compared with a second read of the listing. A capture of the same public product JSON was ingested as a separate observation and never counted as another seller. Results reflect the latest offline replay with final safety rules. Prices are observations from 16:51 IST.

| Source | Result | Decision and checks |
| --- | --- | --- |
| [Decathlon Escape 100 17 L backpack](https://www.decathlon.in/p/8649041/hiking-backpack-escape-100-17l-deep-blue) | PASS | Worth Considering. ₹399 and ₹799 MRP. The 27 L bag is a different alternative. |
| [Decathlon Arpenaz 100 27 L backpack](https://www.decathlon.in/p/8999006/hiking-backpack-27-l-arpenaz-100-grey) | PASS | Worth Considering. ₹1,599 and ₹3,999 MRP. The price comparison does not imply equal capacity or durability. |
| [Reliance Digital URBN Nano Camo power bank](https://www.reliancedigital.in/product/urbn-20000-mah-225w-nano-power-bank-camo-m5ow45-8831587) | PASS | Buy with Caution. ₹1,699 is 66.01% below ₹4,999, consistent with the displayed 66%. Model UPR208_CO had a one-year warranty and a seller statement about BIS. The register was not independently verified. |
| [The Whole Truth Choco Fruit Crunch Muesli](https://thewholetruthfoods.com/products/choco-fruit-crunch-muesli-350g-3) | PASS | Worth Considering. The selected 350 g pack was ₹405. Ingredient names were checked against the embedded product data. Milk powder and almonds were flagged for review. Other offers were kept separate. |

An intentionally restrictive ₹1 budget produced Not Recommended for each observed offer. These are test profiles, not personal recommendations. The reports cite the supplied preference as well as the product evidence. All four comparisons remained grounded after replay with live retrieval off.

### Reproducing failures and fixes

- The initial test harness failed on trailing whitespace in the muesli's JSON-LD name, then hit the local 12-request limit. The comparison now normalizes whitespace and waits for Retry-After. The exact four URLs passed on retest. A same-store product ID check linked the retailer capture when GTIN and SKU were absent.
- The first browser binary returned a spawn error. Installed Edge worked with an isolated test profile and its sandbox enabled. No user profile was changed.
- Windows Application Control blocked scikit-learn's compiled `_cyutility` import. The optional installation was removed. RapidFuzz, Python regular expressions, FTS5 and explicit rules handle the required matching and comparisons. Sentence Transformers and DeBERTa were not installed. Similarity does not decide truth or safety. There is no Ollama, generative model or paid API.
- To verify a second merchant, add a permitted, accessible product URL through `POST /research` with discovery disabled. Use the resulting IDs together in `POST /analysis`. Verify GTIN, pack, edition, currency, availability and seller identity. For a site with failed TLS or a rate limit, wait for valid TLS or service recovery. Keep verification enabled. Captures may inform comparisons but cannot satisfy the independent-retrieval requirement.
- Original and corrected evidence are in `runtime/consumer-20261219T112001Z` and `runtime/consumer-20261219T112117Z`. Use the latter's `latest` IDs and `latest_verdict` values for the final replay. Open database and photo checks are in `runtime/inputs-20261219T112402Z`. The extension run is in `runtime/extension-test.db`. The two timed observations for each backpack and the power bank matched in `runtime/history-20261219T112733Z`. All three comparisons distinguished historical reads from competing sellers. Local evidence is excluded from Git.

### Sources and licence review

The FTS5 reference snapshot includes [Indian packaged commodity declarations](https://consumeraffairs.gov.in/public/upload/admin/cmsfiles/whatsnews/Declaration_of_mandatory_information_on_the_outer_retail_package_-_reg._whatsnews.pdf), [FSSAI food labels and allergens](https://fssai.gov.in/docs/food-law/regulations/Comp_Labelling_Display_Version_IX_04_12_2026.pdf), [FSSAI advertising and nutrient claims](https://www.fssai.gov.in/docs/food-law/regulations/Compendium_Advertising_Claims_Regulations_14_12_2022.pdf), [CDSCO cosmetics labelling](https://cdsco.gov.in/opencms/resources/UploadCDSCOWeb/2022/cos_rules/Cosmetics%20Rules%202020.pdf), [the BIS electronics registration order](https://www.bis.gov.in/wp-content/uploads/2021/11/Electronics-and-Information-Technology-Goods-Requirement-of-Compulsory-Registration-Order-2021-1.pdf) and [fragrance background from the US FDA](https://www.fda.gov/cosmetics/cosmetic-ingredients/fragrances-cosmetics). Each record gives a source, scope and review date. Applicability, changes, exceptions and registration validity need case-specific review. A missing field in captured material is not proof of a legal violation.

[Validra](https://github.com/dhruvpatel16120/Validra) identifies Apache-2.0. Its evidence preservation and routing of uncertainty to human review informed the design. [CompliAI](https://github.com/Ujjwal212004/CompliAI) describes field-level checks and staged analysis. Its README licence section describes the hackathon and does not clearly grant reuse rights. Both were consulted for approaches only. No code, models, data or assets were copied from either project.

## Original research backend · Prompt 1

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
