from __future__ import annotations

import sqlite3
import secrets
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable
from urllib.request import Request, urlopen
from urllib.parse import urlparse, urlsplit, urlunsplit, unquote_plus
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo


SITEMAP_URL = "https://genematic.ai/sitemap.xml"


class SitemapMonitor:
    def __init__(self, database_path: Path | str, fetch: Callable[[str], str] | None = None):
        self.database_path = str(database_path)
        Path(self.database_path).parent.mkdir(parents=True, exist_ok=True)
        self.fetch = fetch or self._fetch_sitemap
        self._initialize_database()

    def crawl(self) -> dict:
        with self._connection() as connection:
            site = connection.execute(
                "SELECT id FROM sites WHERE name = 'Genematic'"
            ).fetchone()
        site_id = site["id"] if site is not None else self.create_site("Genematic", SITEMAP_URL)["id"]
        return self.crawl_site(site_id)

    def list_sites(self) -> list[dict]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT id, name, sitemap_url, enabled, created_at, updated_at FROM sites ORDER BY sort_order, id"
            ).fetchall()
        return [self._site_dict(row) for row in rows]

    def create_site(self, name: str, sitemap_url: str) -> dict:
        now = self._now()
        with self._connection() as connection:
            cursor = connection.execute(
                """INSERT INTO sites (name, sitemap_url, enabled, sort_order, created_at, updated_at)
                   VALUES (?, ?, 1, COALESCE((SELECT MAX(sort_order) + 1 FROM sites), 1), ?, ?)""",
                (name, sitemap_url, now, now),
            )
            row = connection.execute(
                "SELECT id, name, sitemap_url, enabled, created_at, updated_at FROM sites WHERE id = ?",
                (cursor.lastrowid,),
            ).fetchone()
        return self._site_dict(row)

    def reorder_sites(self, site_ids: list[int]) -> None:
        with self._connection() as connection:
            current_ids = [row["id"] for row in connection.execute(
                "SELECT id FROM sites ORDER BY sort_order, id"
            ).fetchall()]
            if len(site_ids) != len(current_ids) or set(site_ids) != set(current_ids):
                raise ValueError("The requested site order must include every configured site exactly once.")
            for sort_order, site_id in enumerate(site_ids, start=1):
                connection.execute(
                    "UPDATE sites SET sort_order = ?, updated_at = ? WHERE id = ?",
                    (sort_order, self._now(), site_id),
                )

    def update_site(self, site_id: int, name: str, sitemap_url: str, enabled: bool) -> dict:
        with self._connection() as connection:
            cursor = connection.execute(
                "UPDATE sites SET name = ?, sitemap_url = ?, enabled = ?, updated_at = ? WHERE id = ?",
                (name, sitemap_url, int(enabled), self._now(), site_id),
            )
            if not cursor.rowcount:
                raise ValueError(f"Site {site_id} does not exist.")
            row = connection.execute(
                "SELECT id, name, sitemap_url, enabled, created_at, updated_at FROM sites WHERE id = ?",
                (site_id,),
            ).fetchone()
        return self._site_dict(row)

    def delete_site(self, site_id: int) -> bool:
        with self._connection() as connection:
            connection.execute("DELETE FROM crawl_url_snapshots WHERE site_id = ?", (site_id,))
            connection.execute("DELETE FROM new_url_details WHERE site_id = ?", (site_id,))
            connection.execute("DELETE FROM seen_urls WHERE site_id = ?", (site_id,))
            connection.execute("DELETE FROM crawls WHERE site_id = ?", (site_id,))
            cursor = connection.execute("DELETE FROM sites WHERE id = ?", (site_id,))
        return bool(cursor.rowcount)

    def crawl_site(self, site_id: int) -> dict:
        with self._connection() as connection:
            site = connection.execute(
                "SELECT sitemap_url FROM sites WHERE id = ?", (site_id,)
            ).fetchone()
        if site is None:
            raise ValueError(f"Site {site_id} does not exist.")
        crawl_id = self._create_crawl(site_id)
        try:
            kind, entries = self._parse_sitemap(self.fetch(site["sitemap_url"]))
            if kind == "index":
                urls = []
                for child_url in entries:
                    child_kind, child_urls = self._parse_sitemap(self.fetch(child_url))
                    if child_kind != "urls":
                        raise ValueError(f"Sitemap index child is not a urlset: {child_url}")
                    if not child_urls:
                        raise ValueError(f"Sitemap index child does not contain any valid URLs: {child_url}")
                    urls.extend(child_urls)
            else:
                urls = entries
            unique_urls = []
            seen = set()
            for item in urls:
                if item["url"] not in seen:
                    unique_urls.append(item)
                    seen.add(item["url"])
            urls = unique_urls
            if not urls:
                raise ValueError("Sitemap does not contain any valid URLs.")
            return self._record_success(crawl_id, site_id, urls)
        except Exception as error:
            return self._record_failure(crawl_id, site_id, str(error))

    def crawl_all(self) -> list[dict]:
        results = []
        for site in self.list_sites():
            if not site["enabled"]:
                continue
            try:
                results.append(self.crawl_site(site["id"]))
            except ValueError:
                # A site can disappear between listing it and starting its crawl.
                continue
        return results

    def refresh_sites_if_needed(self, now: datetime | None = None) -> list[dict]:
        """Refresh enabled sites without a success finished on today's Shanghai date."""
        shanghai = ZoneInfo("Asia/Shanghai")
        current = now if now is not None else datetime.now(timezone.utc)
        if current.tzinfo is None:
            current = current.replace(tzinfo=shanghai)
        day_start = current.astimezone(shanghai).replace(hour=0, minute=0, second=0, microsecond=0)
        day_end = day_start + timedelta(days=1)
        results = []
        for site in self.list_sites():
            if not site["enabled"]:
                continue
            with self._connection() as connection:
                successes = connection.execute(
                    """SELECT finished_at FROM crawls
                       WHERE site_id = ? AND status = 'success' AND finished_at IS NOT NULL""",
                    (site["id"],),
                ).fetchall()
            if any(
                finished is not None and day_start <= finished < day_end
                for row in successes
                for finished in [self._parse_lastmod(row["finished_at"])]
            ):
                results.append({"site_id": site["id"], "status": "skipped"})
                continue
            try:
                crawl = self.crawl_site(site["id"])
            except ValueError as error:
                results.append({"site_id": site["id"], "status": "failed", "error_message": str(error)})
                continue
            result = {
                "site_id": site["id"], "status": "refreshed" if crawl["status"] == "success" else "failed",
                "crawl_id": crawl["id"], "crawl_status": crawl["status"],
            }
            if crawl["status"] != "success":
                result["error_message"] = crawl["error_message"]
            results.append(result)
        return results

    def list_crawls(self) -> list[dict]:
        with self._connection() as connection:
            rows = connection.execute(
                """SELECT id, site_id, started_at, finished_at, status, error_message, total_urls,
                          new_urls, is_baseline
                   FROM crawls ORDER BY id DESC"""
            ).fetchall()
        return [self._crawl_dict(row) for row in rows]

    def get_crawl(self, crawl_id: int) -> dict | None:
        with self._connection() as connection:
            row = connection.execute(
                """SELECT id, site_id, started_at, finished_at, status, error_message, total_urls,
                          new_urls, is_baseline
                   FROM crawls WHERE id = ?""",
                (crawl_id,),
            ).fetchone()
            if row is None:
                return None
            if row["is_baseline"]:
                urls = [
                    {
                        "url": item["url"],
                        "path_group": self._path_group(item["url"]),
                        "lastmod": "",
                        "changefreq": "",
                        "priority": "",
                    }
                    for item in connection.execute(
                        """SELECT url FROM seen_urls
                           WHERE site_id = ? AND first_seen_crawl_id = ? ORDER BY url""",
                        (row["site_id"], crawl_id),
                    ).fetchall()
                ]
            else:
                urls = connection.execute(
                    """SELECT url, path_group, lastmod, changefreq, priority
                       FROM new_url_details WHERE crawl_id = ? ORDER BY path_group, url""",
                    (crawl_id,),
                ).fetchall()
        result = self._crawl_dict(row)
        result["new_url_details"] = [dict(item) for item in urls]
        return result

    def get_snapshot_urls(self, crawl_id: int) -> list[dict]:
        with self._connection() as connection:
            rows = connection.execute(
                """SELECT crawl_id, site_id, normalized_url, url, path_group,
                          lastmod, changefreq, priority, captured_at
                   FROM crawl_url_snapshots WHERE crawl_id = ? ORDER BY url""",
                (crawl_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_recent_template_candidates(self, days: int = 3, now: datetime | None = None) -> dict:
        """Save raw candidates in an opaque batch valid for 15 minutes.

        All window arithmetic uses UTC. Date-only and timezone-less ISO lastmod
        values use Asia/Shanghai; explicit timestamp offsets are preserved.
        """
        if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 30:
            raise ValueError("days must be an integer between 1 and 30.")
        window_end = now if now is not None else datetime.now(timezone.utc)
        if window_end.tzinfo is None:
            window_end = window_end.replace(tzinfo=ZoneInfo("Asia/Shanghai"))
        window_end = window_end.astimezone(timezone.utc)
        window_start = window_end - timedelta(hours=days * 24)
        keywords = ("template", "templates", "scenario", "gallery", "examples", "trend", "trends")
        batch_id = secrets.token_urlsafe(32)
        candidates = []
        seen = set()
        with self._connection() as connection:
            # Keep selection and the saved batch consistent with concurrent crawls.
            connection.execute("BEGIN IMMEDIATE")
            rows = connection.execute(
                """SELECT snapshot.*, sites.name AS site_name, tags.label AS label
                   FROM crawl_url_snapshots AS snapshot
                   JOIN sites ON sites.id = snapshot.site_id
                   LEFT JOIN url_analysis_tags AS tags ON tags.normalized_url = snapshot.normalized_url
                   JOIN (
                       SELECT crawls.site_id, MAX(crawls.id) AS crawl_id
                       FROM crawls
                       WHERE crawls.status = 'success'
                         AND EXISTS (
                             SELECT 1 FROM crawl_url_snapshots AS complete
                             WHERE complete.crawl_id = crawls.id
                               AND complete.site_id = crawls.site_id
                         )
                       GROUP BY crawls.site_id
                   ) AS latest ON latest.site_id = snapshot.site_id
                              AND latest.crawl_id = snapshot.crawl_id
                   WHERE sites.enabled = 1
                   ORDER BY snapshot.site_id, snapshot.normalized_url"""
            ).fetchall()
            for row in rows:
                lastmod = self._parse_lastmod(row["lastmod"])
                if lastmod is None or not window_start <= lastmod <= window_end:
                    continue
                if not any(keyword in row["url"].lower() for keyword in keywords):
                    continue
                normalized_url = self.normalize_url(row["url"])
                identity = (row["site_id"], normalized_url)
                if identity in seen:
                    continue
                seen.add(identity)
                candidates.append({
                    "site_id": row["site_id"], "site_name": row["site_name"],
                    "crawl_id": row["crawl_id"], "url": row["url"],
                    "normalized_url": normalized_url, "lastmod": row["lastmod"],
                    "path_group": row["path_group"], "label": row["label"],
                })
            connection.execute(
                """INSERT INTO mcp_candidate_batches
                   (id, created_at, expires_at, window_start, window_end) VALUES (?, ?, ?, ?, ?)""",
                (batch_id, window_end.isoformat(), (window_end + timedelta(minutes=15)).isoformat(),
                 window_start.isoformat(), window_end.isoformat()),
            )
            connection.executemany(
                """INSERT INTO mcp_candidate_batch_items
                   (batch_id, site_id, normalized_url, crawl_id, url, lastmod)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                [(batch_id, item["site_id"], item["normalized_url"], item["crawl_id"],
                  item["url"], item["lastmod"]) for item in candidates],
            )
        return {
            "candidate_batch_id": batch_id, "window_start": window_start.isoformat(),
            "window_end": window_end.isoformat(), "candidates": candidates,
        }

    def save_template_report(
        self, candidate_batch_id: str, summary: str, refresh_summary: list[dict],
        labels: list[dict], items: list[dict], now: datetime | None = None,
    ) -> dict:
        """Validate Agent-authored results against one immutable candidate batch.

        Positions are consecutive and one-based. Sources must contain the exact
        batch fields (site_id, normalized_url, crawl_id, url, lastmod), and every
        candidate source for each submitted normalized URL must be represented.
        The service validates the supplied grouping and order without producing it.
        """
        instant = self._parse_lastmod((now or datetime.now(timezone.utc)).isoformat())
        if not isinstance(summary, str):
            raise ValueError("summary must be text.")
        for name, values in (("refresh_summary", refresh_summary), ("labels", labels), ("items", items)):
            if not isinstance(values, list) or not all(isinstance(value, dict) for value in values):
                raise ValueError(f"{name} must be a list of objects.")
        try:
            refresh_json = json.dumps(refresh_summary, ensure_ascii=False, allow_nan=False)
        except (TypeError, ValueError) as error:
            raise ValueError("refresh_summary must contain JSON-compatible values.") from error
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            batch = connection.execute(
                "SELECT * FROM mcp_candidate_batches WHERE id = ?", (candidate_batch_id,),
            ).fetchone()
            if batch is None:
                raise ValueError("Unknown candidate batch.")
            created = self._parse_lastmod(batch["created_at"])
            expiry = self._parse_lastmod(batch["expires_at"])
            start = self._parse_lastmod(batch["window_start"])
            end = self._parse_lastmod(batch["window_end"])
            if (None in (instant, created, expiry, start, end) or not created <= instant < expiry
                    or not timedelta(0) <= end - start <= timedelta(days=30)):
                raise ValueError("Expired or invalid candidate batch.")
            batch_sources = {}
            for row in connection.execute(
                "SELECT * FROM mcp_candidate_batch_items WHERE batch_id = ?", (candidate_batch_id,),
            ):
                batch_sources.setdefault(row["normalized_url"], {})[row["site_id"]] = dict(row)
            existing_tags = {row["normalized_url"]: row["label"] for row in connection.execute(
                "SELECT normalized_url, label FROM url_analysis_tags"
            )}
            submitted_labels = set()
            for tag in labels:
                url = tag.get("normalized_url")
                label = tag.get("label")
                note = tag.get("analysis_note", "")
                if not isinstance(url, str) or url not in batch_sources:
                    raise ValueError("Label URL is outside the candidate batch.")
                if url != self.normalize_url(url) or url in submitted_labels:
                    raise ValueError("Label URLs must be normalized and unique.")
                if label not in ("template", "generic_tool", "ignored") or not isinstance(note, str):
                    raise ValueError("Invalid analysis label or note.")
                submitted_labels.add(url)
                connection.execute(
                    """INSERT INTO url_analysis_tags
                       (normalized_url, label, analysis_note, first_analyzed_at, last_analyzed_at, source)
                       VALUES (?, ?, ?, ?, ?, 'agent')
                       ON CONFLICT(normalized_url) DO UPDATE SET label = excluded.label,
                           analysis_note = excluded.analysis_note, last_analyzed_at = excluded.last_analyzed_at,
                           source = excluded.source""",
                    (url, label, note, instant.isoformat(), instant.isoformat()),
                )
            final_labels = {**existing_tags, **{tag["normalized_url"]: tag["label"] for tag in labels}}
            validated = []
            seen_urls = set()
            previous_rank = None
            source_keys = ("site_id", "normalized_url", "crawl_id", "url", "lastmod")
            for position, item in enumerate(items, start=1):
                url = item.get("normalized_url")
                if not isinstance(url, str) or url not in batch_sources:
                    raise ValueError("Report URL is outside the candidate batch.")
                if url in seen_urls or type(item.get("position")) is not int or item["position"] != position:
                    raise ValueError("Report URLs must be unique with consecutive one-based positions.")
                seen_urls.add(url)
                if final_labels.get(url) != "template":
                    raise ValueError("Report items require a final template label.")
                sources = item.get("sources")
                if not isinstance(sources, list) or not sources:
                    raise ValueError("Report item requires candidate batch sources.")
                source_sites = set()
                source_times = []
                for source in sources:
                    if not isinstance(source, dict) or type(source.get("site_id")) is not int:
                        raise ValueError("Invalid candidate batch source.")
                    site_id = source["site_id"]
                    expected = batch_sources[url].get(site_id)
                    if expected is None or any(source.get(key) != expected[key] for key in source_keys):
                        raise ValueError("Source does not match the exact candidate batch.")
                    if site_id in source_sites:
                        raise ValueError("A source site may occur only once per report item.")
                    source_sites.add(site_id)
                    snapshot = connection.execute(
                        """SELECT snapshot.url, snapshot.lastmod FROM crawl_url_snapshots AS snapshot
                           JOIN sites ON sites.id = snapshot.site_id
                           WHERE snapshot.crawl_id = ? AND snapshot.site_id = ? AND snapshot.normalized_url = ?""",
                        (source["crawl_id"], site_id, url),
                    ).fetchone()
                    if snapshot is None or snapshot["url"] != source["url"] or snapshot["lastmod"] != source["lastmod"]:
                        raise ValueError("Source no longer exists in the candidate batch snapshot.")
                    source_time = self._parse_lastmod(source["lastmod"])
                    if source_time is None or not start <= source_time <= end:
                        raise ValueError("Invalid candidate batch source lastmod.")
                    source_times.append(source_time)
                if source_sites != set(batch_sources[url]):
                    raise ValueError("Report item must include every candidate batch source for its URL.")
                count = item.get("duplicate_site_count")
                if type(count) is not int or count != len(source_sites):
                    raise ValueError("duplicate_site_count must equal the number of unique source sites.")
                latest = self._parse_lastmod(item.get("latest_lastmod"))
                if latest is None or latest != max(source_times):
                    raise ValueError("latest_lastmod must match the latest source lastmod.")
                rank = (count, latest)
                if previous_rank is not None and rank > previous_rank:
                    raise ValueError("Report items must be ordered by descending count and latest_lastmod.")
                previous_rank = rank
                display_url = item.get("display_url", url)
                note = item.get("analysis_note", "")
                reused = existing_tags.get(url) == "template"
                if (not isinstance(display_url, str) or not display_url or not isinstance(note, str)
                        or ("label_reused" in item and
                            (type(item["label_reused"]) is not bool or item["label_reused"] != reused))):
                    raise ValueError("Invalid report display URL, analysis note, or label reuse state.")
                validated.append((item, display_url, note, reused))
            cursor = connection.execute(
                """INSERT INTO template_reports
                   (candidate_batch_id, created_at, window_start, window_end, rules_version, summary, refresh_summary)
                   VALUES (?, ?, ?, ?, '1', ?, ?)""",
                (candidate_batch_id, instant.isoformat(), batch["window_start"], batch["window_end"], summary, refresh_json),
            )
            report_id = cursor.lastrowid
            for item, display_url, note, reused in validated:
                cursor = connection.execute(
                    """INSERT INTO template_report_items
                       (report_id, position, normalized_url, display_url, duplicate_site_count,
                        latest_lastmod, label_reused, analysis_note) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (report_id, item["position"], item["normalized_url"], display_url, item["duplicate_site_count"],
                     item["latest_lastmod"], int(reused), note),
                )
                connection.executemany(
                    """INSERT INTO template_report_sources
                       (item_id, site_id, normalized_url, crawl_id, url, lastmod) VALUES (?, ?, ?, ?, ?, ?)""",
                    [(cursor.lastrowid, source["site_id"], source["normalized_url"], source["crawl_id"],
                      source["url"], source["lastmod"]) for source in item["sources"]],
                )
            report = self._get_template_report(connection, report_id)
        return report

    def list_template_reports(self) -> list[dict]:
        with self._connection() as connection:
            rows = connection.execute(
                """SELECT reports.*, COUNT(items.id) AS item_count FROM template_reports AS reports
                   LEFT JOIN template_report_items AS items ON items.report_id = reports.id
                   GROUP BY reports.id ORDER BY reports.created_at DESC, reports.id DESC""",
            ).fetchall()
        return [self._template_report_metadata(row) for row in rows]

    def get_template_report(self, report_id: int) -> dict | None:
        with self._connection() as connection:
            connection.execute("BEGIN")
            return self._get_template_report(connection, report_id)

    def _get_template_report(self, connection: sqlite3.Connection, report_id: int) -> dict | None:
        row = connection.execute(
            """SELECT reports.*, COUNT(items.id) AS item_count FROM template_reports AS reports
               LEFT JOIN template_report_items AS items ON items.report_id = reports.id
               WHERE reports.id = ? GROUP BY reports.id""", (report_id,),
        ).fetchone()
        if row is None:
            return None
        report = self._template_report_metadata(row)
        report["items"] = []
        for item_row in connection.execute(
            "SELECT * FROM template_report_items WHERE report_id = ? ORDER BY position", (report_id,),
        ):
            item = dict(item_row)
            item["label_reused"] = bool(item["label_reused"])
            item["sources"] = [dict(source) for source in connection.execute(
                """SELECT source.site_id, sites.name AS site_name, source.normalized_url,
                          source.crawl_id, source.url, source.lastmod, snapshot.captured_at
                   FROM template_report_sources AS source
                   JOIN sites ON sites.id = source.site_id
                   JOIN crawl_url_snapshots AS snapshot ON snapshot.crawl_id = source.crawl_id
                       AND snapshot.site_id = source.site_id AND snapshot.normalized_url = source.normalized_url
                   WHERE source.item_id = ? ORDER BY source.site_id""", (item["id"],),
            )]
            report["items"].append(item)
        return report

    @staticmethod
    def _template_report_metadata(row: sqlite3.Row) -> dict:
        report = dict(row)
        report["refresh_summary"] = json.loads(report["refresh_summary"])
        return report

    @staticmethod
    def _parse_lastmod(value: str | None) -> datetime | None:
        if not value:
            return None
        try:
            parsed = datetime.fromisoformat(value)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=ZoneInfo("Asia/Shanghai"))
            return parsed.astimezone(timezone.utc)
        except (TypeError, ValueError, OverflowError):
            return None

    @staticmethod
    def normalize_url(url: str) -> str:
        parts = urlsplit(url)
        userinfo, separator, host_port = parts.netloc.rpartition("@")
        netloc = (userinfo + separator if separator else "") + host_port.lower()
        tracking_keys = {
            "fbclid", "gclid", "dclid", "msclkid", "mc_cid", "mc_eid",
            "igshid", "yclid", "_ga", "_gl",
        }
        query_parts = []
        for parameter in parts.query.split("&"):
            key = unquote_plus(parameter.split("=", 1)[0]).lower()
            if key.startswith("utm_") or key in tracking_keys:
                continue
            query_parts.append(parameter)
        path = parts.path.rstrip("/") or "/"
        return urlunsplit((parts.scheme, netloc, path, "&".join(query_parts), ""))

    def _initialize_database(self) -> None:
        with self._connection() as connection:
            existing_tables = {
                row["name"] for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            needs_legacy_migration = any(
                table in existing_tables and not self._has_column(connection, table, "site_id")
                for table in ("crawls", "seen_urls", "new_url_details")
            )
            new_sites_table = "sites" not in existing_tables
            connection.execute("""CREATE TABLE IF NOT EXISTS sites (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                sitemap_url TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                sort_order INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )""")
            needs_sort_normalization = new_sites_table or not self._has_column(connection, "sites", "sort_order")
            if not self._has_column(connection, "sites", "sort_order"):
                connection.execute("ALTER TABLE sites ADD COLUMN sort_order INTEGER NOT NULL DEFAULT 0")
            default_site = connection.execute(
                "SELECT id FROM sites WHERE name = 'Genematic'"
            ).fetchone()
            if default_site is None and ("sites" not in existing_tables or needs_legacy_migration):
                now = self._now()
                cursor = connection.execute(
                    """INSERT INTO sites (name, sitemap_url, enabled, created_at, updated_at)
                       VALUES ('Genematic', ?, 1, ?, ?)""",
                    (SITEMAP_URL, now, now),
                )
                default_site_id = cursor.lastrowid
            else:
                default_site_id = default_site["id"] if default_site is not None else None
            if needs_sort_normalization:
                for sort_order, row in enumerate(connection.execute("SELECT id FROM sites ORDER BY id"), start=1):
                    connection.execute("UPDATE sites SET sort_order = ? WHERE id = ?", (sort_order, row["id"]))
            connection.execute("""CREATE TABLE IF NOT EXISTS crawls (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                site_id INTEGER NOT NULL,
                started_at TEXT NOT NULL,
                finished_at TEXT,
                status TEXT NOT NULL,
                error_message TEXT,
                total_urls INTEGER NOT NULL DEFAULT 0,
                new_urls INTEGER NOT NULL DEFAULT 0,
                is_baseline INTEGER NOT NULL DEFAULT 0
            )""")
            if not self._has_column(connection, "crawls", "site_id"):
                connection.execute("ALTER TABLE crawls ADD COLUMN site_id INTEGER")
                connection.execute("UPDATE crawls SET site_id = ?", (default_site_id,))
            connection.execute("""CREATE TABLE IF NOT EXISTS seen_urls (
                site_id INTEGER NOT NULL,
                url TEXT NOT NULL,
                first_seen_crawl_id INTEGER NOT NULL,
                PRIMARY KEY (site_id, url)
            )""")
            if not self._has_column(connection, "seen_urls", "site_id"):
                connection.execute("ALTER TABLE seen_urls RENAME TO legacy_seen_urls")
                connection.execute("""CREATE TABLE seen_urls (
                    site_id INTEGER NOT NULL,
                    url TEXT NOT NULL,
                    first_seen_crawl_id INTEGER NOT NULL,
                    PRIMARY KEY (site_id, url)
                )""")
                connection.execute(
                    """INSERT INTO seen_urls (site_id, url, first_seen_crawl_id)
                       SELECT ?, url, first_seen_crawl_id FROM legacy_seen_urls""",
                    (default_site_id,),
                )
                connection.execute("DROP TABLE legacy_seen_urls")
            connection.execute("""CREATE TABLE IF NOT EXISTS new_url_details (
                crawl_id INTEGER NOT NULL,
                site_id INTEGER NOT NULL,
                url TEXT NOT NULL,
                path_group TEXT NOT NULL,
                lastmod TEXT,
                changefreq TEXT,
                priority TEXT,
                PRIMARY KEY (crawl_id, url)
            )""")
            if not self._has_column(connection, "new_url_details", "site_id"):
                connection.execute("ALTER TABLE new_url_details ADD COLUMN site_id INTEGER")
                connection.execute("UPDATE new_url_details SET site_id = ?", (default_site_id,))
            connection.execute("""CREATE TABLE IF NOT EXISTS crawl_url_snapshots (
                crawl_id INTEGER NOT NULL,
                site_id INTEGER NOT NULL,
                normalized_url TEXT NOT NULL,
                url TEXT NOT NULL,
                path_group TEXT NOT NULL,
                lastmod TEXT,
                changefreq TEXT,
                priority TEXT,
                captured_at TEXT NOT NULL,
                PRIMARY KEY (crawl_id, site_id, normalized_url)
            )""")
            connection.execute("""CREATE TABLE IF NOT EXISTS mcp_candidate_batches (
                id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                window_start TEXT NOT NULL,
                window_end TEXT NOT NULL
            )""")
            connection.execute("""CREATE TABLE IF NOT EXISTS mcp_candidate_batch_items (
                batch_id TEXT NOT NULL,
                site_id INTEGER NOT NULL,
                normalized_url TEXT NOT NULL,
                crawl_id INTEGER NOT NULL,
                url TEXT NOT NULL,
                lastmod TEXT,
                PRIMARY KEY (batch_id, site_id, normalized_url)
            )""")
            connection.execute("""CREATE TABLE IF NOT EXISTS url_analysis_tags (
                normalized_url TEXT PRIMARY KEY,
                label TEXT NOT NULL CHECK(label IN ('template', 'generic_tool', 'ignored')),
                analysis_note TEXT NOT NULL DEFAULT '',
                first_analyzed_at TEXT NOT NULL,
                last_analyzed_at TEXT NOT NULL,
                source TEXT NOT NULL DEFAULT 'agent'
            )""")
            connection.execute("""CREATE TABLE IF NOT EXISTS template_reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                candidate_batch_id TEXT NOT NULL REFERENCES mcp_candidate_batches(id),
                created_at TEXT NOT NULL,
                window_start TEXT NOT NULL,
                window_end TEXT NOT NULL,
                rules_version TEXT NOT NULL,
                summary TEXT NOT NULL DEFAULT '',
                refresh_summary TEXT NOT NULL
            )""")
            connection.execute("""CREATE TABLE IF NOT EXISTS template_report_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                report_id INTEGER NOT NULL REFERENCES template_reports(id) ON DELETE CASCADE,
                position INTEGER NOT NULL CHECK(position > 0),
                normalized_url TEXT NOT NULL,
                display_url TEXT NOT NULL,
                duplicate_site_count INTEGER NOT NULL CHECK(duplicate_site_count > 0),
                latest_lastmod TEXT NOT NULL,
                label_reused INTEGER NOT NULL CHECK(label_reused IN (0, 1)),
                analysis_note TEXT NOT NULL DEFAULT '',
                UNIQUE(report_id, position),
                UNIQUE(report_id, normalized_url)
            )""")
            connection.execute("""CREATE TABLE IF NOT EXISTS template_report_sources (
                item_id INTEGER NOT NULL REFERENCES template_report_items(id) ON DELETE CASCADE,
                site_id INTEGER NOT NULL REFERENCES sites(id) ON DELETE CASCADE,
                normalized_url TEXT NOT NULL,
                crawl_id INTEGER NOT NULL,
                url TEXT NOT NULL,
                lastmod TEXT NOT NULL,
                PRIMARY KEY (item_id, site_id),
                FOREIGN KEY (crawl_id, site_id, normalized_url)
                    REFERENCES crawl_url_snapshots(crawl_id, site_id, normalized_url) ON DELETE CASCADE
            )""")
            connection.execute("CREATE INDEX IF NOT EXISTS template_report_sources_site ON template_report_sources(site_id)")
            connection.execute("CREATE INDEX IF NOT EXISTS template_report_sources_snapshot ON template_report_sources(crawl_id, site_id, normalized_url)")

    @staticmethod
    def _has_column(connection: sqlite3.Connection, table: str, column: str) -> bool:
        return any(row["name"] == column for row in connection.execute(f"PRAGMA table_info({table})"))

    def _create_crawl(self, site_id: int) -> int:
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if connection.execute("SELECT 1 FROM sites WHERE id = ?", (site_id,)).fetchone() is None:
                raise ValueError(f"Site {site_id} does not exist.")
            cursor = connection.execute(
                "INSERT INTO crawls (site_id, started_at, status) VALUES (?, ?, 'running')",
                (site_id, self._now()),
            )
            return cursor.lastrowid

    def _record_success(self, crawl_id: int, site_id: int, urls: list[dict]) -> dict:
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if connection.execute(
                "SELECT 1 FROM sites WHERE id = ?", (site_id,)
            ).fetchone() is None or connection.execute(
                "SELECT 1 FROM crawls WHERE id = ? AND site_id = ?", (crawl_id, site_id)
            ).fetchone() is None:
                return {
                    "id": crawl_id, "site_id": site_id, "status": "failed",
                    "is_baseline": False, "total_urls": 0, "new_urls": 0,
                    "error_message": "Site was deleted during crawl.",
                }
            has_baseline = connection.execute(
                "SELECT EXISTS(SELECT 1 FROM seen_urls WHERE site_id = ?)", (site_id,)
            ).fetchone()[0]
            new_urls = []
            for item in urls:
                exists = connection.execute(
                    "SELECT 1 FROM seen_urls WHERE site_id = ? AND url = ?", (site_id, item["url"]),
                ).fetchone()
                if exists is None and has_baseline:
                    new_urls.append(item)
                connection.execute(
                    "INSERT OR IGNORE INTO seen_urls (site_id, url, first_seen_crawl_id) VALUES (?, ?, ?)",
                    (site_id, item["url"], crawl_id),
                )
            for item in new_urls:
                connection.execute(
                    """INSERT INTO new_url_details
                       (crawl_id, site_id, url, path_group, lastmod, changefreq, priority)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (crawl_id, site_id, item["url"], item["path_group"], item["lastmod"], item["changefreq"], item["priority"]),
                )
            finished_at = self._now()
            snapshot_entries = {}
            for item in urls:
                normalized_url = self.normalize_url(item["url"])
                previous = snapshot_entries.get(normalized_url)
                lastmod = self._parse_lastmod(item["lastmod"])
                previous_lastmod = self._parse_lastmod(previous["lastmod"]) if previous else None
                # Keep URL and metadata together from the newest valid entry.
                # Equal or unavailable timestamps retain the first entry.
                if previous is None or (lastmod is not None and (
                    previous_lastmod is None or lastmod > previous_lastmod
                )):
                    snapshot_entries[normalized_url] = item
            for normalized_url, item in snapshot_entries.items():
                connection.execute(
                    """INSERT INTO crawl_url_snapshots
                       (crawl_id, site_id, normalized_url, url, path_group,
                        lastmod, changefreq, priority, captured_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (crawl_id, site_id, normalized_url, item["url"],
                     item["path_group"], item["lastmod"], item["changefreq"],
                     item["priority"], finished_at),
                )
            connection.execute(
                """UPDATE crawls SET finished_at = ?, status = 'success', total_urls = ?,
                          new_urls = ?, is_baseline = ? WHERE id = ?""",
                (finished_at, len(urls), len(new_urls), int(not has_baseline), crawl_id),
            )
            row = connection.execute(
                """SELECT id, site_id, started_at, finished_at, status, error_message,
                          total_urls, new_urls, is_baseline FROM crawls WHERE id = ?""",
                (crawl_id,),
            ).fetchone()
            details = connection.execute(
                """SELECT url, path_group, lastmod, changefreq, priority FROM new_url_details
                   WHERE crawl_id = ? ORDER BY path_group, url""",
                (crawl_id,),
            ).fetchall()
            result = self._crawl_dict(row)
            result["new_url_details"] = [dict(item) for item in details]
        return result

    def _record_failure(self, crawl_id: int, site_id: int, message: str) -> dict:
        with self._connection() as connection:
            connection.execute(
                "UPDATE crawls SET finished_at = ?, status = 'failed', error_message = ? WHERE id = ?",
                (self._now(), message, crawl_id),
            )
        return {"id": crawl_id, "site_id": site_id, "status": "failed", "is_baseline": False, "total_urls": 0, "new_urls": 0, "error_message": message}

    @staticmethod
    def _parse_sitemap(payload: str) -> tuple[str, list[dict] | list[str]]:
        try:
            root = ET.fromstring(payload)
        except ET.ParseError as error:
            raise ValueError("Sitemap XML could not be parsed.") from error
        namespace = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
        if root.tag == f"{namespace}sitemapindex":
            child_urls = []
            for entry in root.findall(f"{namespace}sitemap"):
                child_url = (entry.findtext(f"{namespace}loc") or "").strip()
                if not child_url:
                    raise ValueError("Sitemap index contains a child without a location.")
                child_urls.append(child_url)
            return "index", child_urls
        if root.tag != f"{namespace}urlset":
            raise ValueError("Sitemap root must be a Sitemap 0.9 urlset or sitemapindex.")
        items = []
        for entry in root.findall(f"{namespace}url"):
            url = (entry.findtext(f"{namespace}loc") or "").strip()
            if not url:
                continue
            items.append({
                "url": url,
                "path_group": SitemapMonitor._path_group(url),
                "lastmod": (entry.findtext(f"{namespace}lastmod") or "").strip(),
                "changefreq": (entry.findtext(f"{namespace}changefreq") or "").strip(),
                "priority": (entry.findtext(f"{namespace}priority") or "").strip(),
            })
        return "urls", items

    @staticmethod
    def _path_group(url: str) -> str:
        segments = [segment for segment in urlparse(url).path.split("/") if segment]
        return segments[0] if segments else "首页"

    @staticmethod
    def _fetch_sitemap(url: str) -> str:
        request = Request(url, headers={"User-Agent": "GenematicSitemapMonitor/1.0"})
        with urlopen(request, timeout=30) as response:
            if response.status != 200:
                raise ValueError(f"Sitemap request returned HTTP {response.status}.")
            content_type = response.headers.get_content_type()
            if content_type not in {"application/xml", "text/xml"}:
                raise ValueError(f"Expected XML response, received {content_type}.")
            return response.read().decode("utf-8")

    def _connection(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @staticmethod
    def _crawl_dict(row: sqlite3.Row) -> dict:
        return {
            "id": row["id"], "site_id": row["site_id"], "started_at": row["started_at"], "finished_at": row["finished_at"],
            "status": row["status"], "error_message": row["error_message"],
            "total_urls": row["total_urls"], "new_urls": row["new_urls"],
            "is_baseline": bool(row["is_baseline"]),
        }

    @staticmethod
    def _site_dict(row: sqlite3.Row) -> dict:
        return {
            "id": row["id"], "name": row["name"], "sitemap_url": row["sitemap_url"],
            "enabled": bool(row["enabled"]), "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()
