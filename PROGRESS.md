# ProductLens progress

## Checkpoint 1 — environment

Started in an empty repository. Created a Python 3.14 virtual environment and pinned the installed packages in requirements.txt. Installed FastAPI, Uvicorn, Beautiful Soup, Pillow, RapidFuzz, pytest and HTTPX with their dependencies. pip check passed. Found Tesseract 5.4 with eng and osd on Windows. Outbound HTTP requires approved network access in this sandbox.

Windows Application Control blocked the optional ZXing native module. Removed that dependency and implemented local EAN/UPC scanline decoding with Pillow and Python. GTIN validation and OCR also run locally.

## Checkpoint 2 — retrieval, extraction and API

Implemented the pinned transport, robots checks and request limits. Added discovery through DuckDuckGo, optional SearXNG, Open Food Facts, Open Beauty Facts and public Indian retailer and brand indexes. Product pages are fetched live. SQLite caches sitemap responses for six hours and stores each run, retrieval, observation and field locator separately.

Initial live runs found a blender by model, boAt earbuds by model and a food offer by name and pack size. Both Open Facts services returned product detail records for real Indian barcodes. The first OCR pass included noise. Shortened the label search and added numeric and edition checks after observing ambiguous discovery results. Several sites denied access. See TEST_REPORT.md for the final verification and limitations.

## Checkpoint 3 — verification and fixes

Added independent live source comparisons and a blind catalog sampler. Fixed the sampler after a category page was drawn. The next three randomly selected product names found the expected URL and matched its INR offer. On a real lotion photo, comparing the OCR candidates' public images locally moved the correct variant from third to first. The match is marked visual because the submitted photo was identical to its catalog reference. Photos and comparison thumbnails are excluded from saved input.

All 44 offline tests passed. The local Uvicorn process passed health, SSRF rejection and saved-run retrieval checks. SQLite integrity and foreign-key checks passed. Access controls were respected, including a 503 cooldown, and local diagnostic downloads were removed. The backend milestone is complete with partial external coverage. No frontend, public service or recurring task was created. Follow RESUME.md for setup and TEST_REPORT.md for the observed results.

The targeted food GTIN retest passed after the five-minute cooldown. The source digest matched the earlier successful run. The latest six live case outcomes are five PASS and one PARTIAL. Three additional blind checks passed. DuckDuckGo, SearXNG and individual restricted hosts remain documented limitations.
