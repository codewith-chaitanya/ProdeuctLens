# ProductLens progress

## Checkpoint 1 — environment

Started in an empty repository. Created a Python 3.14 virtual environment and pinned the installed packages in requirements.txt. Installed FastAPI, Uvicorn, Beautiful Soup, Pillow, RapidFuzz, pytest and HTTPX with their dependencies. pip check passed. Found Tesseract 5.4 with eng and osd on Windows. Outbound HTTP requires approved network access in this sandbox.

Windows Application Control blocked the optional ZXing native module. Removed that dependency and implemented local EAN/UPC scanline decoding with Pillow and Python. GTIN validation and OCR also run locally.

## Checkpoint 2 — retrieval, extraction and API

Implemented the pinned transport, robots checks and request limits. Added discovery through DuckDuckGo, optional SearXNG, Open Food Facts, Open Beauty Facts and public Indian retailer and brand indexes. Product pages are fetched live. SQLite caches sitemap responses for six hours and stores each run, retrieval, observation and field locator separately.

Initial live runs found a blender by model, boAt earbuds by model and a food offer by name and pack size. Both Open Facts services returned product detail records for real Indian barcodes. The first OCR pass included noise. Shortened the label search and added numeric and edition checks after observing ambiguous discovery results. Several sites denied access. See TEST_REPORT.md for the final verification and limitations.
