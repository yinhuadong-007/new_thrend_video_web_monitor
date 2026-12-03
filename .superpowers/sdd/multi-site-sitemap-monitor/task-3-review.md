# Task 3 review

**Spec: FAIL. Quality: FAIL.** The requested routes and ordinary CRUD/crawl isolation work, but URL validation and Genematic alias preservation have reproducible gaps.

## Findings

### Important — malformed sitemap URLs pass validation

`sitemap_monitor/web.py:33-40` checks the parsed scheme and hostname but never validates the port or the rest of the authority. `POST /api/sites` returned **201** for both `https://example.com:bad/sitemap.xml` and `http://example.com:99999/sitemap.xml`; an invalid absolute HTTP/HTTPS URL should receive a JSON **400** under the brief. `tests/test_web.py` does not cover malformed authorities. Validate the complete URL authority, including `parsed.port`, before saving it.

### Important — renaming Genematic breaks compatibility history

`sitemap_monitor/web.py:30-31,149-165` resolves the legacy alias by the current site name. Renaming the seeded Genematic site through the permitted PATCH route makes `GET /api/crawls` return `[]` and `GET /api/crawls/<existing_id>` return **404**, despite the original crawl still existing. A subsequent `POST /api/crawls` creates a second Genematic site through `sitemap_monitor/service.py:22-28`; new legacy crawls then belong to that new site. This violates preservation of the existing Genematic aliases across a valid site-management operation. The alias identity needs a stable site reference or the API needs an explicit constraint that protects the default site's identity, with a regression test.

### Critical

None found.

### Minor

None beyond the missing regression coverage described above.

## Test evidence

- `py -m pytest tests/test_web.py -q`: **12 passed**.
- `py -m pytest -q`: **30 passed**.
- Targeted Flask test-client request: malformed-port URLs returned **201**.
- Targeted Flask test-client sequence: legacy crawl ID 1 → rename Genematic → legacy list `[]`, detail **404** → legacy POST created site ID 2 while the renamed original remained site ID 1.

The suite confirms the ordinary paths and cross-site detail/CSV isolation, but it does not establish the two edge cases above.
