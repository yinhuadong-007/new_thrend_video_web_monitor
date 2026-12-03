# Task 2: Sitemap index parsing and resilient crawl-all

Modify only `sitemap_monitor/service.py` and `tests/test_sitemap_service.py`.

Add support for Sitemap 0.9 roots `<urlset>` and `<sitemapindex>`. A configured sitemap index must fetch every child `<loc>`, require each child to be a `urlset`, and merge its URLs into one site crawl. Any invalid/unavailable child must mark only that site's crawl as failed before persistence, leaving that site's baseline unchanged.

Implement `crawl_all()` to iterate enabled sites only and return one result per enabled site. A failed site must not prevent subsequent enabled sites from being crawled. Deduplicate repeated URLs from direct sitemaps and merged sitemap-index children before database persistence to avoid same-batch detail collisions.

Use test-driven development. Add tests for index merge, child failure, disabled-site exclusion, crawl-all partial failure, and duplicate URL input. Run `py -m pytest tests/test_sitemap_service.py -q` and the complete suite after implementation. Do not modify web/UI files, do not commit, and do not dispatch subagents. Save your report to `.superpowers/sdd/multi-site-sitemap-monitor/task-2-report.md`.
