"""Import a one-time template statistics report into the local database."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from sitemap_monitor.service import SitemapMonitor


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("report", type=Path, help="Path to report.json")
    parser.add_argument("--database", type=Path, default=Path("data/monitor.db"))
    args = parser.parse_args()
    payload = json.loads(args.report.read_text(encoding="utf-8"))
    items = []
    for source in payload["items"]:
        items.append({
            "site_id": source["site_id"],
            "kind": source["kind"],
            "slug": source["slug"],
            "keyword_name": source["keyword_name"],
            "confidence": "direct" if source["confidence"] == "明确入口" else "review",
            "urls": source["all_urls"].split(" | "),
        })
    result = SitemapMonitor(args.database).import_template_inventory(items)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
