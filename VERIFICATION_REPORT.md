# ProductLens functional audit

**Prompt 3 readiness — NOT READY.** Fix and retest missed claims, conflicting variants and photo recognition first. Household coverage also needs review. No application or frontend changes.

**19 December 2026, 17:05 IST · commit `4a13803`** · Uvicorn started on loopback port 51363, health returned HTTP 200 and the server shut down cleanly. **64 tests passed, 0 failed** in 4.95 seconds. One Starlette HTTPX TestClient deprecation warning. `pip check` passed.

## Five unseen products

No matching name, SKU or GTIN was found in 14 earlier local evidence databases. Four of five inputs yielded product records. Prices are snapshots.

| Input and real source | Result | Observed output |
|---|---|---|
| Food barcode [8901063162532](https://world.openfoodfacts.org/api/v3.6/product/8901063162532) | PASS | Exact Britannia Marie Gold 33 g. Wheat and milk listed. No INR offer, so **Insufficient Evidence**. |
| Cosmetics [Dove bottle photo](https://images.openbeautyfacts.org/images/products/890/910/603/5751/front_en.3.400.jpg), uploaded without a name | FAIL | OCR reported success but searched for `aily hire`. Zero candidates, **Insufficient Evidence**. [Open Beauty Facts](https://world.openbeautyfacts.org/api/v3.6/product/8909106035751) confirmed Daily Shine shampoo and the identical photo. |
| Electronics name [Noise Buds VS201 V3 Truly Wireless Bluetooth Earbuds Ivory White](https://www.reliancedigital.in/product/noise-buds-vs201-v3-truly-wireless-bluetooth-earbuds-ivory-white-lkgz4x) | PARTIAL | Likely match, ₹1,099 against ₹2,999 MRP, 63.35% off. **Not Recommended** for the ₹750 test budget. Rejected Marine Grey, but missed “Matte Black” in the same listing’s description. Title and specifications say Ivory White. |
| Household URL [Shark Steam Scrub Mop S8201](https://www.reliancedigital.in/product/shark-steam-scrub-mop-s8201-mowt71-10060566) | PARTIAL | S8201IN, 1120 W, two-year warranty. ₹17,999 against ₹20,990 MRP, 14.25% off. Category fell back to general, yielding **Insufficient Evidence**. |
| Food description [The Whole Truth No Added Sugar 5 Grain Muesli 350g](https://thewholetruthfoods.com/products/no-added-sugar-5-grain-muesli-350g-2) followed by a newline and `Breakfast cereal` | PARTIAL | Selected observation 0. ₹279 for 350 g, ₹79.71 per 100 g. Excluded 750 g at ₹550. **Worth Considering**, despite reporting no extracted claim. |

## Feature checks

| Feature | Status | Evidence |
|---|---|---|
| Live retrieval | PARTIAL | Four successful source rereads. DuckDuckGo returned 202, food text search 503, SearXNG unconfigured. |
| Input routing and GTIN lookup | PASS | Five input types detected correctly. The barcode matched the food record. Beauty lookup returned 404 for that code. |
| OCR | FAIL | Visible Dove and Daily Shine wording was lost. |
| Identity and variants | PARTIAL | Correct pack exclusions, missed internal colour conflict. |
| Marketing claims and contradictions | FAIL | Missed the muesli title claim and “Zero Artificial Sweeteners” in its description. Neither claim was disproved. Nine electronics and mop claims remained unverified. |
| Missing information | PASS | Missing declarations prompted package checks without asserting violations. |
| Prices and discount arithmetic | PASS | All three INR offers matched fresh page data. Both displayed discounts agreed after rounding. |
| Same-variant seller comparison | NOT TESTED | No qualifying second seller in this sample. |
| Recommendations | PARTIAL | Budget and abstention decisions were defensible. Muesli advice omitted an important claim check. |
| Citation traceability | PASS | All 50 report lines resolved to citations. All 42 field references matched stored values, locators and URLs. Five saved reports round-tripped. Same-source rereads verify extraction only. |
| Inaccessible site | PASS | [BigBasket control](https://www.bigbasket.com/pd/266165/maggi-masala-2-minute-instant-noodles-140-g-pouch/) returned 403. API returned HTTP 200 with `blocked` and zero observations. |
| Invalid input and insufficient evidence | PASS | `8901063162533` returned HTTP 422, “Invalid GTIN length or check digit”. No invented price or photo identity. |
| Fabrication and mandatory AI check | PASS | No simulated search, preset product verdicts or mandatory external AI found in inspected backend, extension or dependency files. Static reference rules and provider directories are present. |

Local audit evidence is in `runtime/audit-20261219T113506Z/`. SQLite integrity and foreign-key checks passed.
