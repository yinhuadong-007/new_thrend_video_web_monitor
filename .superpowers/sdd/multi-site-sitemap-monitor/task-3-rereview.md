# Task 3 re-review — fix round 1

**Important — Renaming the legacy site creates a duplicate website on restart.** `web.py:20-36` persists the original ID, so the old crawl aliases correctly remain attached to it. However, every `create_app()` constructs `SitemapMonitor` first (`web.py:17`), and its database initialization inserts a new row named `Genematic` whenever the original row has been renamed (`service.py:155-163`). After renaming site 1 and restarting, `GET /api/sites` shows both the renamed original and a newly enabled Genematic site. `POST /api/crawls/all` then crawls both (`service.py:106-115`), producing an unrequested duplicate report. The added regression checks the alias ID but does not check the site list or crawl-all behavior (`tests/test_web.py:127-146`). The persisted identity fix needs to prevent reseeding an additional default site on existing multi-site databases.

The malformed numeric/out-of-range port findings are fixed: `web.py:51-59` reads `parsed.port` and catches `ValueError`, and creation and update both pass through that validation (`web.py:61-74`). The compatibility aliases remain bound to the original ID after rename and restart (`web.py:162-194`).

Verification: `py -m pytest tests/test_web.py -q` → 17 passed; `py -m pytest -q` → 35 passed.
