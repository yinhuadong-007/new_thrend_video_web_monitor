"""Controlled local MCP tools; run with python -m sitemap_monitor.mcp_server."""

from __future__ import annotations

import argparse
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from pydantic import StrictInt

from sitemap_monitor.service import SitemapMonitor


def create_mcp_server(database_path: Path | str = "data/monitor.db") -> FastMCP:
    """Build the five-tool adapter without starting a transport."""
    monitor = SitemapMonitor(database_path)
    server = FastMCP("sitemap-template-monitor")

    @server.tool()
    def refresh_sites_if_needed() -> list[dict]:
        """Refresh configured enabled sites lacking a successful crawl today in Shanghai."""
        return monitor.refresh_sites_if_needed()

    @server.tool()
    def get_recent_template_candidates(days: StrictInt = 3) -> dict:
        """Get raw recent candidates and an opaque batch valid for 15 minutes.

        days must be 1 through 30. The Agent classifies and groups candidates;
        this tool returns source records and reusable labels without selecting templates.
        """
        return monitor.get_recent_template_candidates(days=days)

    @server.tool()
    def save_template_report(
        candidate_batch_id: str, summary: str, refresh_summary: list[dict],
        labels: list[dict], items: list[dict],
    ) -> dict:
        """Validate and atomically persist an Agent-authored report from a live batch.

        labels contain normalized_url, label (template/generic_tool/ignored), and
        optional analysis_note. Each item requires position (consecutive, one-based),
        normalized_url, duplicate_site_count, latest_lastmod, and sources, plus optional
        display_url and analysis_note. Include every batch source for that URL with
        exact site_id, normalized_url, crawl_id, url, and lastmod. Only template-labelled
        items are allowed; order by descending site count, then descending lastmod.
        """
        return monitor.save_template_report(
            candidate_batch_id, summary, refresh_summary, labels, items,
        )

    @server.tool()
    def list_template_reports() -> list[dict]:
        """List saved report metadata, newest first."""
        return monitor.list_template_reports()

    @server.tool()
    def get_template_report(report_id: StrictInt) -> dict | None:
        """Get a saved report with ordered items and audit sources, or null if missing."""
        return monitor.get_template_report(report_id)

    return server


def main() -> None:
    """Run only the local standard-input/output transport."""
    parser = argparse.ArgumentParser(description="Local sitemap template monitor MCP server")
    parser.add_argument("--database", default="data/monitor.db", help="SQLite database path")
    args = parser.parse_args()
    create_mcp_server(args.database).run(transport="stdio")


if __name__ == "__main__":
    main()
