# Task 5 brief — Documentation and end-to-end verification

Implement Task 5 from `docs/superpowers/plans/2026-09-23-multi-site-sitemap-monitor.md` in this non-Git workspace.

## Scope

- Modify `README.md` and `tests/test_web.py` only.
- Apply TDD: first add the specified end-to-end test for two site-isolated histories and URL details, run it and record the initial result. If it already passes because Tasks 1–4 completed required behavior, record that as confirmation rather than introducing a contrived failure.
- Expand Chinese README documentation explaining:
  - how to start and open the local tool;
  - how to add/configure a site (name + full sitemap URL);
  - that each site's first successful crawl is its own baseline and reports zero new URLs;
  - how one-site and crawl-all actions work;
  - disabled sites are skipped and one failed site does not block others;
  - how to select site history/filter/export;
  - deletion confirmation and that deletion permanently removes only that site's configuration/data;
  - input supports urlset and sitemap-index files.
- Keep instructions aligned with existing CMD launcher and no automatic schedule.

## Verification

- Run the exact end-to-end test and full `py -m pytest -q`.
- Write `task-5-report.md` with docs summary and outcomes.
- No commits: the project is not a Git repository.
