# Task 7 implementation report

Status: complete.

## Changes

- `tests/test_mcp_server.py`: added a README contract test requiring `sitemap_monitor.mcp_server` and `Secure MCP Tunnel`.
- `README.md`: documented the Windows stdio launch command, absolute shared database path, Codex TOML configuration, ChatGPT Secure MCP Tunnel prerequisites and official configuration reference, the five-tool workflow, Agent classification/grouping/sorting, 15-minute candidate batches, default rolling 72-hour `lastmod` window and Shanghai parsing, URL-level generic exclusions, post-upgrade snapshot accumulation, and the read-only report viewer.

## Verification evidence

1. RED: `py -m pytest -q tests/test_mcp_server.py::test_readme_documents_local_mcp_and_secure_tunnel` exited 1, with 1 failed test because the original README lacked `sitemap_monitor.mcp_server`.
2. GREEN/full regression: `py -m pytest -q` exited 0: **125 passed in 6.89s**.
3. Isolated local smoke: launched the actual `python -m sitemap_monitor.mcp_server --database <temporary-directory>/smoke.db` subprocess using the MCP SDK stdio client. Initialization succeeded, exactly five tools were discovered, and `list_template_reports` succeeded.
4. Flask startup using `create_app` with the same temporary database and Flask's in-process test client: `GET /` returned 200; `GET /api/template-reports` returned `[]`; `POST /api/template-reports` returned 405. No network listener or external crawl was started.
5. Successful smoke exited 0 and removed its temporary database. SHA-256 of the real `data/monitor.db` matched before/after: `bdd2fa869474da53ae5981986fb6cf40d6bd720fb7b3f74991514b8432be8453`.

The first smoke attempt passed the MCP/Flask assertions but exited 1 during temporary-directory cleanup because Windows still held a SQLite connection. The repeated successful smoke explicitly discarded the Flask client/app and collected unreachable connections before cleanup. No production database was opened by either smoke.

The full test suite includes the MCP fixture round trip (refresh → candidates → Agent-authored labels/items → save → reconnect/list/get) with real service/database logic and mocked external fetching.

## Documentation sources checked on 2026-11-03

- [OpenAI MCP configuration](https://learn.chatgpt.com/docs/extend/mcp): stdio `command`, `args`, and `cwd`.
- [OpenAI Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels): local stdio forwarding, outbound connection, required tunnel/workspace association and permissions, and ChatGPT connection workflow.

No Git commands, subagents, production reset, or network listener were used. Source/document edits used `apply_patch`. Live ChatGPT/tunnel configuration remains an operator setup step; it was documented, not installed or claimed verified.
