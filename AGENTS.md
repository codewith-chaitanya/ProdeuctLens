# ProductLens project rules

- Keep the research backend free and local-first. Use Python, FastAPI, SQLite and free open-source dependencies. Bind to loopback by default. Do not add a frontend without a separate request.
- Never hardcode example products into the backend, simulate live searches or invent missing values. Keep test cases separate. Distinguish source claims, observations, candidate matches and confirmed identities.
- Preserve original URLs, redirect trails, timestamps, provider outcomes and field evidence. Report unavailable, blocked, conflicting and unverified data explicitly. Never present a price as current beyond its retrieval time.
- Route every remote fetch through the same guarded transport. Check DNS answers and pin public addresses, revalidate redirects, verify TLS, bound time and bytes, and rate-limit requests. Respect robots rules, service policies and access denials. Never evade a challenge, CAPTCHA, authentication, throttling or other restriction.
- Process images locally. Do not persist originals, log secrets or send full photographs to search providers. Keep runtime databases, credentials, caches and private evidence out of version control.
- Reject invalid check digits. Prefer explicit identifiers to fuzzy text. Never treat an unverified variant, brand-looking hostname or search snippet as proof.
- Run offline tests after changes. For live validation use genuine public sources, compare extracted fields with the raw responses, and distinguish PASS, PARTIAL, FAIL and BLOCKED. Record regressions and limitations in TEST_REPORT.md.
- Keep PROGRESS.md and RESUME.md current at checkpoints. Preserve existing user work. Do not commit or publish data from private runs.
