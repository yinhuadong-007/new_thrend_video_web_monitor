from __future__ import annotations

import sqlite3
import secrets
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable
from urllib.request import Request, urlopen
from urllib.parse import urlparse, urlsplit, urlunsplit, unquote_plus
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo


SITEMAP_URL = "https://genematic.ai/sitemap.xml"
POPLIQO_SITEMAP_URL = "https://popliqo.com/sitemap.xml"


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
            connection.execute("DELETE FROM template_inventory_links WHERE site_id = ?", (site_id,))
            connection.execute("DELETE FROM new_url_analyses WHERE site_id = ?", (site_id,))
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

    @staticmethod
    def _popliqo_identity(url: str) -> tuple[str, str] | None:
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.hostname not in {"popliqo.com", "www.popliqo.com"}:
            return None
        segments = [segment.lower() for segment in parts.path.strip("/").split("/") if segment]
        if len(segments) == 3 and segments[0] in {"es", "br", "ko", "fr", "de", "ja", "sa", "tr", "zh"}:
            segments = segments[1:]
        if len(segments) != 2 or segments[0] not in {"template", "templates"}:
            return None
        return segments[0], segments[1]

    def refresh_popliqo_reference(self) -> dict:
        """Fetch Popliqo on every analysis run and queue only newly seen routes."""
        started_at = self._now()
        try:
            kind, entries = self._parse_sitemap(self.fetch(POPLIQO_SITEMAP_URL))
            if kind == "index":
                urls = []
                for child_url in entries:
                    child_kind, child_entries = self._parse_sitemap(self.fetch(child_url))
                    if child_kind != "urls":
                        raise ValueError(f"Sitemap index child is not a urlset: {child_url}")
                    urls.extend(child_entries)
            else:
                urls = entries
            unique = {}
            for item in urls:
                identity = self._popliqo_identity(item["url"])
                if identity is None:
                    continue
                # Prefer the canonical non-localized URL for Agent review.
                if identity not in unique or len(urlsplit(item["url"]).path.strip("/").split("/")) == 2:
                    unique[identity] = item
            if not unique:
                raise ValueError("Popliqo Sitemap contains no template routes.")
        except Exception as error:
            with self._connection() as connection:
                cursor = connection.execute(
                    """INSERT INTO popliqo_reference_crawls
                       (started_at, finished_at, status, error_message, total_links, new_links)
                       VALUES (?, ?, 'failed', ?, 0, 0)""",
                    (started_at, self._now(), str(error)),
                )
            return {"crawl_id": cursor.lastrowid, "status": "failed", "error_message": str(error),
                    "total_links": 0, "new_links": 0}

        finished_at = self._now()
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                """INSERT INTO popliqo_reference_crawls
                   (started_at, finished_at, status, total_links, new_links)
                   VALUES (?, ?, 'success', ?, 0)""",
                (started_at, finished_at, len(unique)),
            )
            crawl_id = cursor.lastrowid
            new_links = 0
            for (kind, slug), item in unique.items():
                existing = connection.execute(
                    "SELECT 1 FROM popliqo_reference_templates WHERE kind = ? AND slug = ?",
                    (kind, slug),
                ).fetchone()
                if existing is None:
                    connection.execute(
                        """INSERT INTO popliqo_reference_templates
                           (kind, slug, url, sitemap_lastmod, first_seen_crawl_id,
                            discovered_at, last_seen_crawl_id, status, first_appeared_at)
                           VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?)""",
                        (kind, slug, item["url"], item["lastmod"], crawl_id,
                         finished_at, crawl_id, item["lastmod"] if self._parse_lastmod(item["lastmod"]) else finished_at),
                    )
                    new_links += 1
                else:
                    connection.execute(
                        """UPDATE popliqo_reference_templates
                           SET url = ?, sitemap_lastmod = ?, last_seen_crawl_id = ?
                           WHERE kind = ? AND slug = ?""",
                        (item["url"], item["lastmod"], crawl_id, kind, slug),
                    )
            connection.execute(
                "UPDATE popliqo_reference_crawls SET new_links = ? WHERE id = ?",
                (new_links, crawl_id),
            )
        return {"crawl_id": crawl_id, "status": "success", "total_links": len(unique),
                "new_links": new_links}

    def get_pending_popliqo_analyses(self, limit: int = 100) -> list[dict]:
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("limit must be an integer between 1 and 500.")
        with self._connection() as connection:
            rows = connection.execute(
                """SELECT * FROM popliqo_reference_templates WHERE status = 'pending'
                   ORDER BY discovered_at, kind, slug LIMIT ?""", (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def save_popliqo_analyses(self, results: list[dict]) -> list[dict]:
        if not isinstance(results, list) or not results or not all(isinstance(x, dict) for x in results):
            raise ValueError("results must be a non-empty list of objects.")
        saved = []
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            seen = set()
            for result in results:
                kind, slug = result.get("kind"), result.get("slug")
                if not isinstance(kind, str) or not isinstance(slug, str) or (kind, slug) in seen:
                    raise ValueError("Each result requires a unique kind and slug.")
                seen.add((kind, slug))
                row = connection.execute(
                    "SELECT * FROM popliqo_reference_templates WHERE kind = ? AND slug = ?",
                    (kind, slug),
                ).fetchone()
                if row is None:
                    raise ValueError("Popliqo analysis must match a discovered route.")
                label, note = result.get("label"), result.get("analysis_note", "")
                if label not in {"template", "generic_tool", "ignored"} or not isinstance(note, str):
                    raise ValueError("Invalid Popliqo analysis label or note.")
                supplied_name = result.get("keyword_name", "")
                if label == "template":
                    name = self._clean_keyword_name(supplied_name)
                elif supplied_name not in ("", None):
                    raise ValueError("Only templates may have a keyword name.")
                else:
                    name = ""
                if (row["status"] != "analyzed" or row["label"] != label
                        or row["keyword_name"] != name or row["analysis_note"] != note):
                    connection.execute(
                        """UPDATE popliqo_reference_templates SET status = 'analyzed',
                           label = ?, keyword_name = ?, analysis_note = ?, analyzed_at = ?
                           WHERE kind = ? AND slug = ?""",
                        (label, name, note, self._now(), kind, slug),
                    )
                saved.append(dict(connection.execute(
                    "SELECT * FROM popliqo_reference_templates WHERE kind = ? AND slug = ?",
                    (kind, slug),
                ).fetchone()))
        return saved

    def count_pending_popliqo_analyses(self) -> int:
        with self._connection() as connection:
            return connection.execute(
                "SELECT COUNT(*) FROM popliqo_reference_templates WHERE status = 'pending'"
            ).fetchone()[0]

    def get_pending_new_url_analyses(self, limit: int = 100) -> list[dict]:
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("limit must be an integer between 1 and 500.")
        with self._connection() as connection:
            rows = connection.execute(
                """SELECT analysis.*, analysis.first_seen_crawl_id AS crawl_id,
                          sites.name AS site_name
                   FROM new_url_analyses AS analysis
                   JOIN sites ON sites.id = analysis.site_id
                   WHERE analysis.status = 'pending'
                   ORDER BY analysis.discovered_at, analysis.site_id, analysis.url
                   LIMIT ?""", (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def save_new_url_analyses(self, results: list[dict]) -> list[dict]:
        """Persist each new URL's classification, name, and analysis time atomically."""
        if not isinstance(results, list) or not results or not all(isinstance(x, dict) for x in results):
            raise ValueError("results must be a non-empty list of objects.")
        saved = []
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            seen = set()
            for result in results:
                site_id, crawl_id, url = (result.get(k) for k in ("site_id", "crawl_id", "url"))
                if type(site_id) is not int or type(crawl_id) is not int or not isinstance(url, str):
                    raise ValueError("Each result requires site_id, crawl_id, and url.")
                key = (site_id, url)
                if key in seen:
                    raise ValueError("Duplicate URL in analysis results.")
                seen.add(key)
                row = connection.execute(
                    "SELECT * FROM new_url_analyses WHERE site_id = ? AND url = ?", key,
                ).fetchone()
                if row is None or row["first_seen_crawl_id"] != crawl_id:
                    raise ValueError("Analysis URL must match a newly discovered link and crawl.")
                label = result.get("label")
                note = result.get("analysis_note", "")
                if label not in ("template", "generic_tool", "ignored") or not isinstance(note, str):
                    raise ValueError("Invalid analysis label or note.")
                supplied_name = result.get("keyword_name", "")
                if label == "template":
                    name = self._clean_keyword_name(supplied_name)
                elif supplied_name not in ("", None):
                    raise ValueError("Only templates may have a keyword name.")
                else:
                    name = ""
                if (row["status"] != "analyzed" or row["label"] != label
                        or row["keyword_name"] != name or row["analysis_note"] != note):
                    analyzed_at = self._now()
                    connection.execute(
                        """UPDATE new_url_analyses SET status = 'analyzed', label = ?,
                           keyword_name = ?, analysis_note = ?, analyzed_at = ?
                           WHERE site_id = ? AND url = ?""",
                        (label, name, note, analyzed_at, site_id, url),
                    )
                    connection.execute(
                        """INSERT INTO url_analysis_tags
                           (normalized_url, label, analysis_note, first_analyzed_at,
                            last_analyzed_at, source, keyword_name)
                           VALUES (?, ?, ?, ?, ?, 'agent', ?)
                           ON CONFLICT(normalized_url) DO UPDATE SET
                             label = excluded.label, analysis_note = excluded.analysis_note,
                             last_analyzed_at = excluded.last_analyzed_at,
                             source = excluded.source, keyword_name = excluded.keyword_name""",
                        (row["normalized_url"], label, note, analyzed_at, analyzed_at, name),
                    )
                    if label == "template":
                        source = connection.execute(
                            """SELECT crawl_id, lastmod FROM crawl_url_snapshots
                               WHERE site_id = ? AND normalized_url = ?
                               ORDER BY crawl_id DESC LIMIT 1""",
                            (site_id, row["normalized_url"]),
                        ).fetchone()
                        kind, slug = self._inventory_identity(url)
                        connection.execute(
                            """INSERT INTO template_inventory_links
                               (site_id, template_key, kind, slug, keyword_name, confidence,
                                url, normalized_url, crawl_id, sitemap_lastmod, imported_at)
                               VALUES (?, ?, ?, ?, ?, 'direct', ?, ?, ?, ?, ?)
                               ON CONFLICT(site_id, url) DO UPDATE SET
                                 keyword_name = excluded.keyword_name, confidence = 'direct',
                                 crawl_id = excluded.crawl_id,
                                 sitemap_lastmod = excluded.sitemap_lastmod""",
                            (site_id, f"{kind}:{slug}", kind, slug, name, url,
                             row["normalized_url"],
                             source["crawl_id"] if source is not None else crawl_id,
                             source["lastmod"] if source is not None else row["sitemap_lastmod"],
                             analyzed_at),
                        )
                    else:
                        connection.execute(
                            "DELETE FROM template_inventory_links WHERE site_id = ? AND url = ?",
                            (site_id, url),
                        )
                saved.append(dict(connection.execute(
                    "SELECT * FROM new_url_analyses WHERE site_id = ? AND url = ?", key,
                ).fetchone()))
        return saved

    def import_template_inventory(self, items: list[dict]) -> dict:
        """Save a reviewed or provisional inventory against the latest crawl snapshots."""
        if not isinstance(items, list) or not all(isinstance(x, dict) for x in items):
            raise ValueError("items must be a list of objects.")
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            snapshots = {(row["site_id"], row["url"]): row for row in connection.execute(
                """SELECT snap.site_id, snap.url, snap.normalized_url,
                          snap.crawl_id, snap.lastmod
                   FROM crawl_url_snapshots AS snap
                   JOIN (SELECT site_id, MAX(id) AS crawl_id FROM crawls
                         WHERE status = 'success' GROUP BY site_id) AS latest
                     ON latest.site_id = snap.site_id AND latest.crawl_id = snap.crawl_id"""
            )}
            seen = set()
            rows = []
            imported_at = self._now()
            for item in items:
                site_id, kind, slug = (item.get(key) for key in ("site_id", "kind", "slug"))
                if type(site_id) is not int or not all(isinstance(x, str) and x.strip() for x in (kind, slug)):
                    raise ValueError("Inventory item needs site_id, kind, and slug.")
                name = self._clean_keyword_name(item.get("keyword_name"))
                confidence = item.get("confidence")
                if confidence not in ("direct", "review"):
                    raise ValueError("Inventory confidence must be direct or review.")
                urls = item.get("urls")
                if not isinstance(urls, list) or not urls or not all(isinstance(x, str) for x in urls):
                    raise ValueError("Inventory item needs source URLs.")
                template_key = f"{kind}:{slug}"
                for url in urls:
                    key = (site_id, url)
                    if key in seen or key not in snapshots:
                        raise ValueError("Inventory URL is duplicated or absent from latest snapshot.")
                    seen.add(key)
                    source = snapshots[key]
                    rows.append((site_id, template_key, kind, slug, name, confidence,
                                 url, source["normalized_url"], source["crawl_id"],
                                 source["lastmod"], imported_at))
            connection.executemany(
                """INSERT INTO template_inventory_links
                   (site_id, template_key, kind, slug, keyword_name, confidence,
                    url, normalized_url, crawl_id, sitemap_lastmod, imported_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(site_id, url) DO UPDATE SET
                     template_key = excluded.template_key, kind = excluded.kind,
                     slug = excluded.slug, keyword_name = excluded.keyword_name,
                     confidence = excluded.confidence, normalized_url = excluded.normalized_url,
                     crawl_id = excluded.crawl_id, sitemap_lastmod = excluded.sitemap_lastmod""",
                rows,
            )
        return {"templates": len(items), "links": len(rows)}

    def review_template_inventory(self, results: list[dict]) -> dict:
        """Replace provisional inventory labels with checked page conclusions."""
        if not isinstance(results, list) or not results or not all(isinstance(x, dict) for x in results):
            raise ValueError("results must be a non-empty list of objects.")
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            seen = set()
            analyzed_at = self._now()
            for result in results:
                site_id, url = result.get("site_id"), result.get("url")
                if type(site_id) is not int or not isinstance(url, str) or (site_id, url) in seen:
                    raise ValueError("Each inventory result needs a unique site_id and url.")
                seen.add((site_id, url))
                row = connection.execute(
                    "SELECT normalized_url, template_key FROM template_inventory_links WHERE site_id = ? AND url = ?",
                    (site_id, url),
                ).fetchone()
                if row is None:
                    raise ValueError("Inventory URL does not exist.")
                label, note = result.get("label"), result.get("analysis_note", "")
                if label not in ("template", "generic_tool", "ignored") or not isinstance(note, str):
                    raise ValueError("Invalid inventory analysis label or note.")
                name = self._clean_keyword_name(result.get("keyword_name")) if label == "template" else ""
                variants = connection.execute(
                    """SELECT DISTINCT normalized_url FROM template_inventory_links
                       WHERE site_id = ? AND template_key = ?""",
                    (site_id, row["template_key"]),
                ).fetchall()
                connection.executemany(
                    """INSERT INTO url_analysis_tags
                       (normalized_url, label, analysis_note, first_analyzed_at,
                        last_analyzed_at, source, keyword_name)
                       VALUES (?, ?, ?, ?, ?, 'agent', ?)
                       ON CONFLICT(normalized_url) DO UPDATE SET
                         label = excluded.label, analysis_note = excluded.analysis_note,
                         last_analyzed_at = excluded.last_analyzed_at,
                         source = excluded.source, keyword_name = excluded.keyword_name""",
                    [(variant["normalized_url"], label, note, analyzed_at, analyzed_at, name)
                     for variant in variants],
                )
                if label == "template":
                    connection.execute(
                        """UPDATE template_inventory_links SET keyword_name = ?, confidence = 'direct'
                           WHERE site_id = ? AND template_key = ?""",
                        (name, site_id, row["template_key"]),
                    )
                else:
                    connection.execute(
                        "DELETE FROM template_inventory_links WHERE site_id = ? AND template_key = ?",
                        (site_id, row["template_key"]),
                    )
        return {"reviewed": len(results)}

    def mark_popliqo_keywords(self, items: list[dict]) -> list[dict]:
        """Mark keyword records against the same reference set used by inventory."""
        with self._connection() as connection:
            references = connection.execute("""SELECT slug, keyword_name FROM popliqo_reference_templates
                WHERE label = 'template' OR (status = 'pending' AND kind = 'template')""").fetchall()
            known_names = self._known_keyword_names(connection)
            merges = self._keyword_merge_map(connection)
        keys = {self._keyword_match_key(self._resolve_keyword_name(
            row['keyword_name'] or row['slug'], known_names, merges, slug=row['slug'])) for row in references}
        for item in items:
            name = self._resolve_keyword_name(item['keyword_name'], known_names, merges)
            key = self._keyword_match_key(name)
            item['in_popliqo'] = bool(key) and key in keys
        return items

    def get_template_inventory(self, start: datetime | None = None,
                               end: datetime | None = None,
                               include_popliqo: bool = False,
                               time_basis: str = "earliest",
                               inventory_date_fallback: bool = False) -> dict:
        if time_basis not in {"earliest", "latest"}:
            raise ValueError("time_basis must be earliest or latest.")
        end = end or datetime.now(timezone.utc)
        start = start or (end - timedelta(hours=72))
        if start.tzinfo is None or end.tzinfo is None or start > end:
            raise ValueError("Provide timezone-aware start and end in order.")
        start, end = start.astimezone(timezone.utc), end.astimezone(timezone.utc)
        with self._connection() as connection:
            rows = connection.execute(
                """SELECT links.*, sites.name AS site_name, seen.first_appeared_at
                   FROM template_inventory_links AS links
                   LEFT JOIN seen_urls AS seen ON seen.site_id = links.site_id AND seen.url = links.url
                   JOIN sites ON sites.id = links.site_id
                   WHERE sites.enabled = 1 ORDER BY links.site_id, links.template_key, links.url"""
            ).fetchall()
            history_rows = connection.execute(
                """SELECT links.site_id, links.url, snapshots.lastmod
                   FROM template_inventory_links AS links
                   JOIN sites ON sites.id = links.site_id
                   JOIN crawl_url_snapshots AS snapshots
                     ON snapshots.site_id = links.site_id
                    AND snapshots.normalized_url = links.normalized_url
                   WHERE sites.enabled = 1"""
            ).fetchall()
            reference_rows = connection.execute(
                """SELECT kind, slug, status, label, keyword_name
                   FROM popliqo_reference_templates
                   WHERE label = 'template' OR (status = 'pending' AND kind = 'template')"""
            ).fetchall()
            known_names = self._known_keyword_names(connection)
            manual_merges = self._keyword_merge_map(connection)
            user_priorities = {row["keyword_key"]: row["priority"] for row in connection.execute(
                "SELECT keyword_key, priority FROM template_user_priorities")}
        bounds = {}
        def record_time(site_id, url, value):
            instant = self._parse_lastmod(value)
            if instant is None:
                return
            key = (site_id, url)
            pair = bounds.setdefault(key, {"earliest": (instant, value), "latest": (instant, value)})
            if instant < pair["earliest"][0]:
                pair["earliest"] = (instant, value)
            if instant > pair["latest"][0]:
                pair["latest"] = (instant, value)

        for row in history_rows:
            record_time(row["site_id"], row["url"], row["lastmod"])
        for row in rows:
            record_time(row["site_id"], row["url"], row["sitemap_lastmod"])
        # Earliest uses the value captured at first ingestion, not later snapshots.
        inventory_fallbacks = set()
        for row in rows:
            key = (row["site_id"], row["url"])
            first = row["first_appeared_at"]
            parsed = self._parse_lastmod(first)
            if parsed is None:
                if inventory_date_fallback and key not in bounds and self._parse_lastmod(row["imported_at"]):
                    value = row["imported_at"]
                    instant = self._parse_lastmod(value)
                    bounds[key] = {"earliest": (instant, value), "latest": (instant, value)}
                    inventory_fallbacks.add(key)
                else:
                    bounds.pop(key, None)
            elif key in bounds:
                bounds[key]["earliest"] = (parsed, first)
            else:
                bounds[key] = {"earliest": (parsed, first), "latest": (parsed, first)}
                if inventory_date_fallback:
                    inventory_fallbacks.add(key)

        groups = {}
        missing_time_sites = set()
        missing_time_count = 0
        unknown_first_time_keywords = {}
        for row in rows:
            pair = bounds.get((row["site_id"], row["url"]))
            if pair is None:
                missing_time_count += 1
                missing_time_sites.add(row["site_name"])
                unknown_name = self._resolve_keyword_name(row["keyword_name"], known_names, manual_merges, slug=row["slug"])
                unknown_first_time_keywords[unknown_name.casefold()] = unknown_name
                continue
            canonical_name = self._resolve_keyword_name(row["keyword_name"], known_names, manual_merges,
                                                        slug=row["slug"])
            key = canonical_name.casefold()
            group = groups.setdefault(key, {"keyword_name": canonical_name,
                                            "user_priority": user_priorities.get(key),
                                            "site_count": 0, "template_count": 0,
                                            "earliest_lastmod": "", "latest_lastmod": "", "links": []})
            group["links"].append({"site_id": row["site_id"], "site_name": row["site_name"],
                                   "template_key": row["template_key"], "url": row["url"],
                                   "earliest_lastmod": pair["earliest"][1],
                                   "lastmod": pair["latest"][1],
                                   "source_keyword_name": row["keyword_name"],
                                   "time_is_inventory_fallback": (row["site_id"], row["url"]) in inventory_fallbacks,
                                   "confidence": row["confidence"]})
        for group in groups.values():
            group["site_count"] = len({x["site_id"] for x in group["links"]})
            group["template_count"] = len({(x["site_id"], x["template_key"]) for x in group["links"]})
            group["earliest_lastmod"] = min(group["links"],
                                            key=lambda x: self._parse_lastmod(x["earliest_lastmod"]))["earliest_lastmod"]
            group["latest_lastmod"] = max(group["links"],
                                          key=lambda x: self._parse_lastmod(x["lastmod"]))["lastmod"]
        filtered = [group for group in groups.values()
                    if (time_basis != "earliest" or group["keyword_name"].casefold() not in unknown_first_time_keywords)
                    and start <= self._parse_lastmod(group[f"{time_basis}_lastmod"]) <= end]
        ordered = sorted(filtered, key=lambda x: (-x["site_count"], -x["template_count"],
                                                          x["keyword_name"].casefold()))
        reference_keys = {self._keyword_match_key(self._resolve_keyword_name(
                              row["keyword_name"] or row["slug"], known_names, manual_merges,
                              slug=row["slug"]))
                          for row in reference_rows}
        excluded = [] if include_popliqo else [group for group in ordered
                    if self._keyword_match_key(group["keyword_name"]) in reference_keys]
        if excluded:
            ordered = [group for group in ordered if group not in excluded]
        return {"window_start": start.isoformat(), "window_end": end.isoformat(),
                "time_basis": time_basis,
                "template_count": len({(link["site_id"], link["template_key"])
                                       for group in ordered for link in group["links"]}),
                "link_count": sum(len(x["links"]) for x in ordered),
                "excluded_group_count": len(excluded),
                "excluded_template_count": sum(group["template_count"] for group in excluded),
                "excluded_link_count": sum(len(group["links"]) for group in excluded),
                "missing_time_link_count": missing_time_count,
                "missing_time_sites": sorted(missing_time_sites),
                "unknown_first_time_keywords": sorted(unknown_first_time_keywords.values(), key=str.casefold),
                "groups": ordered}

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
            known_names = self._known_keyword_names(connection)
            manual_merges = self._keyword_merge_map(connection)
            rows = connection.execute(
                """SELECT snapshot.*, sites.name AS site_name, tags.label AS label,
                          first_crawl.is_baseline AS first_is_baseline,
                          first_crawl.finished_at AS discovered_at,
                          seen.first_appeared_at AS first_appeared_at,
                          COALESCE(NULLIF(tags.keyword_name, ''),
                            (SELECT inventory.keyword_name FROM template_inventory_links AS inventory
                             WHERE inventory.site_id = snapshot.site_id
                               AND inventory.normalized_url = snapshot.normalized_url
                             ORDER BY CASE inventory.confidence WHEN 'direct' THEN 0 ELSE 1 END,
                                      inventory.url LIMIT 1)) AS keyword_name,
                          (SELECT inventory.confidence FROM template_inventory_links AS inventory
                           WHERE inventory.site_id = snapshot.site_id
                             AND inventory.normalized_url = snapshot.normalized_url
                           ORDER BY CASE inventory.confidence WHEN 'direct' THEN 0 ELSE 1 END,
                                    inventory.url LIMIT 1) AS inventory_confidence
                   FROM crawl_url_snapshots AS snapshot
                   JOIN sites ON sites.id = snapshot.site_id
                   JOIN crawls AS selected_crawl ON selected_crawl.id = snapshot.crawl_id
                   JOIN seen_urls AS seen ON seen.site_id = snapshot.site_id AND seen.url = snapshot.url
                   JOIN crawls AS first_crawl ON first_crawl.id = seen.first_seen_crawl_id AND first_crawl.site_id = snapshot.site_id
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
                effective_lastmod = row["effective_lastmod"]
                if row["first_is_baseline"]:
                    continue
                discovered = self._parse_lastmod(row["discovered_at"])
                if discovered is None or not window_start <= discovered <= window_end:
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
                    "normalized_url": normalized_url, "lastmod": effective_lastmod,
                    "first_appeared_at": row["first_appeared_at"],
                    "path_group": row["path_group"], "label": row["label"],
                    "keyword_name": self._resolve_keyword_name(
                        row["keyword_name"], known_names, manual_merges,
                        slug=self._inventory_identity(row["url"])[1],
                    ) if row["keyword_name"] else None,
                    "inventory_confidence": row["inventory_confidence"],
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
            existing_tag_rows = {row["normalized_url"]: dict(row) for row in connection.execute(
                "SELECT normalized_url, label, keyword_name FROM url_analysis_tags"
            )}
            existing_tags = {url: row["label"] for url, row in existing_tag_rows.items()}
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
                if label != "template":
                    connection.execute(
                        "DELETE FROM template_inventory_links WHERE normalized_url = ?", (url,),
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
                        """SELECT snapshot.url, snapshot.effective_lastmod FROM crawl_url_snapshots AS snapshot
                           JOIN sites ON sites.id = snapshot.site_id
                           WHERE snapshot.crawl_id = ? AND snapshot.site_id = ? AND snapshot.normalized_url = ?""",
                        (source["crawl_id"], site_id, url),
                    ).fetchone()
                    if (snapshot is None or snapshot["url"] != source["url"] or
                            snapshot["effective_lastmod"] != source["lastmod"]):
                        raise ValueError("Source no longer exists in the candidate batch snapshot.")
                    source_time = self._parse_lastmod(source["lastmod"])
                    if source_time is None:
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
                supplied_keyword = item.get("keyword_name")
                inventory_names = {row["keyword_name"] for row in connection.execute(
                    """SELECT site_id, keyword_name FROM template_inventory_links
                       WHERE normalized_url = ?""", (url,),
                ) if row["site_id"] in source_sites and row["keyword_name"]}
                inventory_keyword = next(iter(inventory_names)) if len(inventory_names) == 1 else None
                keyword_name = self._clean_keyword_name(supplied_keyword) if supplied_keyword is not None else (
                    existing_tag_rows.get(url, {}).get("keyword_name") or
                    inventory_keyword or self._keyword_from_url(url)
                )
                validated.append((item, display_url, note, reused, keyword_name))
            cursor = connection.execute(
                """INSERT INTO template_reports
                   (candidate_batch_id, created_at, window_start, window_end, rules_version, summary, refresh_summary)
                   VALUES (?, ?, ?, ?, '1', ?, ?)""",
                (candidate_batch_id, instant.isoformat(), batch["window_start"], batch["window_end"], summary, refresh_json),
            )
            report_id = cursor.lastrowid
            for item, display_url, note, reused, keyword_name in validated:
                cursor = connection.execute(
                    """INSERT INTO template_report_items
                       (report_id, position, normalized_url, display_url, duplicate_site_count,
                        latest_lastmod, label_reused, analysis_note, keyword_name) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (report_id, item["position"], item["normalized_url"], display_url, item["duplicate_site_count"],
                     item["latest_lastmod"], int(reused), note, keyword_name),
                )
                connection.execute(
                    "UPDATE url_analysis_tags SET keyword_name = ? WHERE normalized_url = ?",
                    (keyword_name, item["normalized_url"]),
                )
                connection.executemany(
                    """INSERT INTO template_report_sources
                       (item_id, site_id, normalized_url, crawl_id, url, lastmod) VALUES (?, ?, ?, ?, ?, ?)""",
                    [(cursor.lastrowid, source["site_id"], source["normalized_url"], source["crawl_id"],
                      source["url"], source["lastmod"]) for source in item["sources"]],
                )
                for source in item["sources"]:
                    kind, slug = self._inventory_identity(source["url"])
                    connection.execute(
                        """INSERT INTO template_inventory_links
                           (site_id, template_key, kind, slug, keyword_name, confidence,
                            url, normalized_url, crawl_id, sitemap_lastmod, imported_at)
                           VALUES (?, ?, ?, ?, ?, 'direct', ?, ?, ?, ?, ?)
                           ON CONFLICT(site_id, url) DO UPDATE SET
                             keyword_name = excluded.keyword_name, confidence = 'direct',
                             crawl_id = excluded.crawl_id,
                             sitemap_lastmod = excluded.sitemap_lastmod""",
                        (source["site_id"], f"{kind}:{slug}", kind, slug, keyword_name,
                         source["url"], source["normalized_url"], source["crawl_id"],
                         source["lastmod"], instant.isoformat()),
                    )
            report = self._get_template_report(connection, report_id)
        return report

    def set_report_keyword_names(self, report_id: int, labels: list[dict]) -> dict:
        """Atomically name every template in one existing report and reuse those names later."""
        if not isinstance(labels, list) or not all(isinstance(label, dict) for label in labels):
            raise ValueError("Keyword labels must be a list of objects.")
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            rows = connection.execute(
                "SELECT normalized_url FROM template_report_items WHERE report_id = ?", (report_id,),
            ).fetchall()
            if not rows and connection.execute(
                "SELECT 1 FROM template_reports WHERE id = ?", (report_id,),
            ).fetchone() is None:
                raise ValueError("Template report does not exist.")
            expected = {row["normalized_url"] for row in rows}
            supplied = {}
            for label in labels:
                url = label.get("normalized_url")
                if not isinstance(url, str) or url in supplied:
                    raise ValueError("Keyword labels must have unique normalized URLs.")
                supplied[url] = self._clean_keyword_name(label.get("keyword_name"))
            if set(supplied) != expected:
                raise ValueError("Keyword labels must cover every template in the report.")
            for url, keyword_name in supplied.items():
                connection.execute(
                    "UPDATE template_report_items SET keyword_name = ? WHERE report_id = ? AND normalized_url = ?",
                    (keyword_name, report_id, url),
                )
                connection.execute(
                    "UPDATE url_analysis_tags SET keyword_name = ? WHERE normalized_url = ?",
                    (keyword_name, url),
                )
                connection.execute(
                    "UPDATE template_inventory_links SET keyword_name = ? WHERE normalized_url = ?",
                    (keyword_name, url),
                )
            return self._get_template_report(connection, report_id)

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
        known_names = self._known_keyword_names(connection)
        manual_merges = self._keyword_merge_map(connection)
        groups = {}
        for item in report["items"]:
            source_name = item["keyword_name"] or self._keyword_from_url(item["normalized_url"])
            keyword_name = self._resolve_keyword_name(source_name, known_names, manual_merges,
                slug=self._inventory_identity(item["normalized_url"])[1])
            key = keyword_name.casefold()
            if key not in groups:
                groups[key] = {
                    "keyword_name": keyword_name, "template_count": 0, "site_count": 0,
                    "latest_lastmod": item["latest_lastmod"], "positions": [], "_sites": set(),
                }
            group = groups[key]
            group["template_count"] += 1
            group["positions"].append(item["position"])
            group["_sites"].update(source["site_id"] for source in item["sources"])
            if self._parse_lastmod(item["latest_lastmod"]) > self._parse_lastmod(group["latest_lastmod"]):
                group["latest_lastmod"] = item["latest_lastmod"]
        for group in groups.values():
            group["site_count"] = len(group.pop("_sites"))
        report["keyword_groups"] = sorted(
            groups.values(), key=lambda group: (
                -group["site_count"], -self._parse_lastmod(group["latest_lastmod"]).timestamp(),
                group["keyword_name"].casefold(),
            ),
        )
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
    def _clean_keyword_name(value: str) -> str:
        if not isinstance(value, str):
            raise ValueError("Invalid keyword name.")
        cleaned = " ".join(value.split())
        if not cleaned or len(cleaned) > 120:
            raise ValueError("Invalid keyword name.")
        return cleaned

    @staticmethod
    def _known_keyword_names(connection: sqlite3.Connection) -> dict[str, str]:
        names = {}
        for table in ("template_inventory_links", "template_report_items", "popliqo_reference_templates"):
            for row in connection.execute(f"SELECT DISTINCT keyword_name FROM {table} WHERE keyword_name <> ''"):
                names.setdefault(row["keyword_name"].casefold(), row["keyword_name"])
        return names

    @staticmethod
    def _keyword_merge_map(connection: sqlite3.Connection) -> dict[str, str]:
        return {row["source_key"]: row["target_name"] for row in connection.execute(
            "SELECT source_key, target_name FROM keyword_name_merges")}

    @classmethod
    def _resolve_keyword_name(cls, value: str, known_names: dict[str, str],
                              manual_merges: dict[str, str], slug: str | None = None) -> str:
        name = cls._canonical_keyword_name(value, known_names)
        if slug:
            name = cls._restore_internal_prepositions(name, slug)
        visited = set()
        while name.casefold() in manual_merges:
            key = name.casefold()
            if key in visited:
                raise ValueError("Keyword merge cycle detected.")
            visited.add(key)
            name = cls._canonical_keyword_name(manual_merges[key], known_names)
        return known_names.get(name.casefold(), name)

    @staticmethod
    def _restore_internal_prepositions(name: str, slug: str) -> str:
        """Recover an omitted internal preposition only for an otherwise exact slug match."""
        prepositions = {"of", "in", "on", "to", "with", "from", "for", "by", "at",
                        "into", "over", "under", "through", "between", "against", "without"}
        descriptive_tail = {"ai", "video", "generator", "trend", "template", "templates", "meme"}
        slug_words = re.findall(r"[a-z0-9]+", slug.casefold())
        name_words = name.split()
        if len(slug_words) <= len(name_words) or not name_words:
            return name
        result = []
        name_index = 0
        inserted = 0
        for slug_index, word in enumerate(slug_words):
            if name_index < len(name_words) and word == name_words[name_index].casefold():
                result.append(name_words[name_index])
                name_index += 1
            elif word in prepositions and 0 < slug_index < len(slug_words) - 1 and name_index < len(name_words):
                result.append(word)
                inserted += 1
            elif name_index == len(name_words) and word in descriptive_tail:
                continue
            else:
                return name
        return " ".join(result) if inserted and name_index == len(name_words) else name

    @classmethod
    def _keyword_name_choices(cls, connection: sqlite3.Connection,
                              known_names: dict[str, str]) -> dict[str, str]:
        """Accept both stored names and names shown after automatic normalization."""
        choices = {}
        for name in known_names.values():
            canonical = cls._canonical_keyword_name(name, known_names)
            choices[name.casefold()] = canonical
            choices[canonical.casefold()] = canonical
        for table in ("template_inventory_links", "popliqo_reference_templates"):
            for row in connection.execute(
                f"SELECT DISTINCT keyword_name, slug FROM {table} WHERE keyword_name <> ''"
            ):
                canonical = cls._canonical_keyword_name(row["keyword_name"], known_names)
                displayed = cls._restore_internal_prepositions(canonical, row["slug"])
                displayed = known_names.get(displayed.casefold(), displayed)
                choices[displayed.casefold()] = displayed
        for row in connection.execute(
            "SELECT DISTINCT keyword_name, normalized_url FROM template_report_items WHERE keyword_name <> ''"
        ):
            canonical = cls._canonical_keyword_name(row["keyword_name"], known_names)
            slug = cls._inventory_identity(row["normalized_url"])[1]
            displayed = cls._restore_internal_prepositions(canonical, slug)
            displayed = known_names.get(displayed.casefold(), displayed)
            choices[displayed.casefold()] = displayed
        return choices

    def list_keyword_names(self) -> list[str]:
        with self._connection() as connection:
            known = self._known_keyword_names(connection)
            merges = self._keyword_merge_map(connection)
            choices = self._keyword_name_choices(connection, known)
        return sorted({*known.values(), *choices.values(),
                       *(self._resolve_keyword_name(name, known, merges)
                         for name in choices.values())}, key=str.casefold)

    def list_keyword_merges(self) -> list[dict]:
        with self._connection() as connection:
            return [dict(row) for row in connection.execute(
                "SELECT source_name, target_name, created_at, updated_at FROM keyword_name_merges ORDER BY source_name COLLATE NOCASE")]

    def set_template_priority(self, keyword_name: str, priority: int | None) -> dict:
        name = self._clean_keyword_name(keyword_name)
        if priority is not None and (type(priority) is not int or not 1 <= priority <= 9):
            raise ValueError("Priority must be an integer from 1 to 9, or null to clear it.")
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            known = self._known_keyword_names(connection)
            merges = self._keyword_merge_map(connection)
            choices = {}
            for row in connection.execute("SELECT keyword_name, slug FROM template_inventory_links"):
                displayed = self._resolve_keyword_name(row["keyword_name"], known, merges,
                                                       slug=row["slug"])
                choices[displayed.casefold()] = displayed
            canonical = choices.get(name.casefold())
            if canonical is None:
                raise ValueError("Keyword name is not in the displayed template records.")
            if priority is None:
                connection.execute("DELETE FROM template_user_priorities WHERE keyword_key = ?",
                                   (canonical.casefold(),))
            else:
                connection.execute(
                    """INSERT INTO template_user_priorities (keyword_key, keyword_name, priority, updated_at)
                       VALUES (?, ?, ?, ?)
                       ON CONFLICT(keyword_key) DO UPDATE SET keyword_name = excluded.keyword_name,
                         priority = excluded.priority, updated_at = excluded.updated_at""",
                    (canonical.casefold(), canonical, priority, self._now()))
        return {"keyword_name": canonical, "user_priority": priority}

    def merge_keyword_names(self, target_name: str, source_names: list[str]) -> list[dict]:
        target_name = self._clean_keyword_name(target_name)
        if (not isinstance(source_names, list) or not 1 <= len(source_names) <= 100
                or not all(isinstance(name, str) for name in source_names)):
            raise ValueError("Provide 1 to 100 source keyword names.")
        sources = [self._clean_keyword_name(name) for name in source_names]
        if len({name.casefold() for name in sources}) != len(sources):
            raise ValueError("Source keyword names must be unique.")
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            known = self._known_keyword_names(connection)
            merges = self._keyword_merge_map(connection)
            choices = self._keyword_name_choices(connection, known)
            if target_name.casefold() not in choices:
                raise ValueError("Target keyword name is not in the template records.")
            if any(name.casefold() not in choices for name in sources):
                raise ValueError("A source keyword name is not in the template records.")
            target = self._resolve_keyword_name(choices[target_name.casefold()], known, merges)
            proposed = dict(merges)
            updates = []
            for source in sources:
                source_canonical = choices[source.casefold()]
                source_key = source_canonical.casefold()
                if source_key == target.casefold():
                    raise ValueError("A keyword cannot be merged into itself.")
                proposed[source_key] = target
                updates.append((source_key, source_canonical, target))
            for key in proposed:
                self._resolve_keyword_name(key, known, proposed)
            instant = self._now()
            connection.executemany(
                """INSERT INTO keyword_name_merges
                   (source_key, source_name, target_name, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(source_key) DO UPDATE SET source_name = excluded.source_name,
                     target_name = excluded.target_name, updated_at = excluded.updated_at""",
                [(key, source, target, instant, instant) for key, source, target in updates],
            )
            return [dict(row) for row in connection.execute(
                "SELECT source_name, target_name, created_at, updated_at FROM keyword_name_merges ORDER BY source_name COLLATE NOCASE")]

    def delete_keyword_merge(self, source_name: str) -> bool:
        source_name = self._clean_keyword_name(source_name)
        with self._connection() as connection:
            known = self._known_keyword_names(connection)
            choices = self._keyword_name_choices(connection, known)
            key = choices.get(source_name.casefold(), source_name).casefold()
            return connection.execute(
                "DELETE FROM keyword_name_merges WHERE source_key = ?", (key,)
            ).rowcount > 0

    @classmethod
    def _canonical_keyword_name(cls, value: str, known_names: dict[str, str]) -> str:
        """Remove descriptive tails; keep scene-changing and product/model names."""
        name = cls._clean_keyword_name(value)
        for _ in range(5):
            candidate = re.sub(r"\s+meme$", "", name, flags=re.IGNORECASE).strip()
            next_name = candidate if candidate else name
            for pattern in (
                r"\s+(?:AI\s+)?Video(?:\s+Generator)?$",
                r"\s+AI\s+Generator$",
                r"\s+AI$",
                r"\s+Templates?$",
            ):
                if next_name != name:
                    break
                candidate = re.sub(pattern, "", name, flags=re.IGNORECASE).strip()
                if (candidate != name and len(candidate.split()) >= 2
                        and not candidate.casefold().startswith("ai ")
                        and not candidate.casefold().endswith((" to", " into"))):
                    next_name = candidate
                    break
            if next_name == name:
                for pattern in (r"\s+Extended$", r"\s+Most\s+Popular$",
                                r"\s+(?:Viral|Trend|Free|Online)$"):
                    candidate = re.sub(pattern, "", name, flags=re.IGNORECASE).strip()
                    if (candidate != name and len(candidate.split()) >= 2
                            and candidate.casefold() in known_names):
                        next_name = candidate
                        break
            if next_name == name:
                break
            name = known_names.get(next_name.casefold(), next_name)
        return name

    @staticmethod
    def _keyword_match_key(value: str) -> str:
        tokens = re.findall(r"[a-z0-9]+", value.casefold())
        while tokens and (tokens[-1] in {"ai", "video", "trend", "template", "effect", "generator"}
                          or (len(tokens) > 1 and tokens[-1] == "meme")):
            tokens.pop()
        return " ".join(tokens)

    @classmethod
    def _keyword_from_url(cls, url: str) -> str:
        slug = urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1]
        slug = re.sub(r"[-_]meme$", "", slug, flags=re.IGNORECASE)
        slug = re.sub(r"(?:-ai-video-generator|-ai-video|-ai-trend)$", "", slug)
        slug = re.sub(r"[-_]meme$", "", slug, flags=re.IGNORECASE)
        slug = re.sub(r"[-_]+", " ", slug).strip()
        return cls._clean_keyword_name(slug.title() if slug else "Untitled Template")

    @staticmethod
    def _inventory_identity(url: str) -> tuple[str, str]:
        path = [segment.lower() for segment in urlsplit(url).path.strip("/").split("/") if segment]
        locales = {"ar", "da", "de", "en", "es", "fr", "hi", "hu", "id", "it",
                   "ja", "ko", "nb", "nl", "pl", "pt", "ru", "th", "tr", "tw",
                   "vi", "zh", "zh-tw", "zh-cn", "pt-br", "es-mx", "fr-fr",
                   "it-it", "ja-jp", "ko-kr", "ru-ru", "hi-in", "bn-in"}
        if path and path[0] in locales:
            path = path[1:]
        return (path[0] if len(path) > 1 else "root",
                path[-1].removesuffix(".html") if path else "home")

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
            if not self._has_column(connection, "crawl_url_snapshots", "effective_lastmod"):
                connection.execute("ALTER TABLE crawl_url_snapshots ADD COLUMN effective_lastmod TEXT")
                connection.execute("ALTER TABLE crawl_url_snapshots ADD COLUMN lastmod_source TEXT")
                records = connection.execute("""SELECT snapshot.rowid, snapshot.lastmod, crawls.finished_at AS first_ingested_at
                    FROM crawl_url_snapshots snapshot
                    LEFT JOIN seen_urls seen ON seen.site_id = snapshot.site_id AND seen.url = snapshot.url
                    LEFT JOIN crawls ON crawls.id = seen.first_seen_crawl_id""").fetchall()
                for record in records:
                    actual = record["lastmod"] if self._parse_lastmod(record["lastmod"]) else None
                    effective = actual or record["first_ingested_at"]
                    connection.execute("UPDATE crawl_url_snapshots SET effective_lastmod = ?, lastmod_source = ? WHERE rowid = ?",
                                       (effective, "sitemap" if actual else ("first_seen" if effective else "unknown"), record["rowid"]))
            if not self._has_column(connection, "seen_urls", "first_appeared_at"):
                connection.execute("ALTER TABLE seen_urls ADD COLUMN first_appeared_at TEXT")
                # Backfill only from the actual first crawl, never from a later lastmod.
                first_rows = connection.execute("""SELECT seen.site_id, seen.url, snapshot.lastmod,
                    snapshot.captured_at FROM seen_urls AS seen JOIN crawl_url_snapshots AS snapshot
                    ON snapshot.site_id = seen.site_id AND snapshot.crawl_id = seen.first_seen_crawl_id
                    AND snapshot.url = seen.url""").fetchall()
                for first in first_rows:
                    value = first["lastmod"] if self._parse_lastmod(first["lastmod"]) else first["captured_at"]
                    connection.execute("UPDATE seen_urls SET first_appeared_at = ? WHERE site_id = ? AND url = ?",
                                       (value, first["site_id"], first["url"]))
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
                source TEXT NOT NULL DEFAULT 'agent',
                keyword_name TEXT NOT NULL DEFAULT ''
            )""")
            if not self._has_column(connection, "url_analysis_tags", "keyword_name"):
                connection.execute("ALTER TABLE url_analysis_tags ADD COLUMN keyword_name TEXT NOT NULL DEFAULT ''")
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
                keyword_name TEXT NOT NULL DEFAULT '',
                UNIQUE(report_id, position),
                UNIQUE(report_id, normalized_url)
            )""")
            if not self._has_column(connection, "template_report_items", "keyword_name"):
                connection.execute("ALTER TABLE template_report_items ADD COLUMN keyword_name TEXT NOT NULL DEFAULT ''")
            for row in connection.execute(
                "SELECT id, normalized_url FROM template_report_items WHERE keyword_name = ''"
            ).fetchall():
                connection.execute(
                    "UPDATE template_report_items SET keyword_name = ? WHERE id = ?",
                    (self._keyword_from_url(row["normalized_url"]), row["id"]),
                )
            connection.execute(
                """UPDATE url_analysis_tags SET keyword_name = (
                    SELECT item.keyword_name FROM template_report_items AS item
                    WHERE item.normalized_url = url_analysis_tags.normalized_url
                    ORDER BY item.report_id DESC LIMIT 1
                ) WHERE keyword_name = '' AND EXISTS (
                    SELECT 1 FROM template_report_items AS item
                    WHERE item.normalized_url = url_analysis_tags.normalized_url
                )"""
            )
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
            connection.execute("""CREATE TABLE IF NOT EXISTS new_url_analyses (
                site_id INTEGER NOT NULL REFERENCES sites(id) ON DELETE CASCADE,
                url TEXT NOT NULL,
                normalized_url TEXT NOT NULL,
                first_seen_crawl_id INTEGER NOT NULL REFERENCES crawls(id) ON DELETE CASCADE,
                sitemap_lastmod TEXT NOT NULL DEFAULT '',
                discovered_at TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('pending', 'analyzed')),
                label TEXT CHECK(label IN ('template', 'generic_tool', 'ignored')),
                keyword_name TEXT NOT NULL DEFAULT '',
                analysis_note TEXT NOT NULL DEFAULT '',
                analyzed_at TEXT,
                PRIMARY KEY (site_id, url)
            )""")
            connection.execute("CREATE INDEX IF NOT EXISTS new_url_analyses_pending ON new_url_analyses(status, discovered_at)")
            connection.execute("""CREATE TABLE IF NOT EXISTS template_inventory_links (
                site_id INTEGER NOT NULL REFERENCES sites(id) ON DELETE CASCADE,
                template_key TEXT NOT NULL,
                kind TEXT NOT NULL,
                slug TEXT NOT NULL,
                keyword_name TEXT NOT NULL,
                confidence TEXT NOT NULL CHECK(confidence IN ('direct', 'review')),
                url TEXT NOT NULL,
                normalized_url TEXT NOT NULL,
                crawl_id INTEGER NOT NULL,
                sitemap_lastmod TEXT NOT NULL DEFAULT '',
                imported_at TEXT NOT NULL,
                PRIMARY KEY (site_id, url)
            )""")
            connection.execute("CREATE INDEX IF NOT EXISTS template_inventory_keyword ON template_inventory_links(keyword_name)")
            connection.execute("CREATE INDEX IF NOT EXISTS template_inventory_normalized ON template_inventory_links(site_id, normalized_url)")
            connection.execute("""CREATE TABLE IF NOT EXISTS keyword_name_merges (
                source_key TEXT PRIMARY KEY,
                source_name TEXT NOT NULL,
                target_name TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )""")
            connection.execute("""CREATE TABLE IF NOT EXISTS template_user_priorities (
                keyword_key TEXT PRIMARY KEY,
                keyword_name TEXT NOT NULL,
                priority INTEGER NOT NULL CHECK(priority BETWEEN 1 AND 9),
                updated_at TEXT NOT NULL
            )""")
            connection.execute("""CREATE TABLE IF NOT EXISTS popliqo_reference_crawls (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                started_at TEXT NOT NULL,
                finished_at TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('success', 'failed')),
                error_message TEXT,
                total_links INTEGER NOT NULL DEFAULT 0,
                new_links INTEGER NOT NULL DEFAULT 0
            )""")
            connection.execute("""CREATE TABLE IF NOT EXISTS popliqo_reference_templates (
                kind TEXT NOT NULL CHECK(kind IN ('template', 'templates')),
                slug TEXT NOT NULL,
                url TEXT NOT NULL,
                sitemap_lastmod TEXT NOT NULL DEFAULT '',
                first_seen_crawl_id INTEGER NOT NULL REFERENCES popliqo_reference_crawls(id),
                discovered_at TEXT NOT NULL,
                last_seen_crawl_id INTEGER NOT NULL REFERENCES popliqo_reference_crawls(id),
                status TEXT NOT NULL CHECK(status IN ('pending', 'analyzed')),
                label TEXT CHECK(label IN ('template', 'generic_tool', 'ignored')),
                keyword_name TEXT NOT NULL DEFAULT '',
                analysis_note TEXT NOT NULL DEFAULT '',
                analyzed_at TEXT,
                PRIMARY KEY (kind, slug)
            )""")
            if not self._has_column(connection, "popliqo_reference_templates", "first_appeared_at"):
                # The original lastmod was overwritten for old rows; keep it unknown.
                connection.execute("ALTER TABLE popliqo_reference_templates ADD COLUMN first_appeared_at TEXT")
            connection.execute("CREATE INDEX IF NOT EXISTS popliqo_reference_pending ON popliqo_reference_templates(status, discovered_at)")
            # Preserve historical discoveries when upgrading an existing database.
            historical = connection.execute("""SELECT details.site_id, details.url,
                       details.crawl_id, details.lastmod, crawls.finished_at
                   FROM new_url_details AS details
                   JOIN crawls ON crawls.id = details.crawl_id
                   LEFT JOIN new_url_analyses AS analysis
                     ON analysis.site_id = details.site_id AND analysis.url = details.url
                   WHERE analysis.url IS NULL AND crawls.finished_at IS NOT NULL""").fetchall()
            if historical:
                tags = {row["normalized_url"]: row for row in connection.execute(
                    "SELECT * FROM url_analysis_tags"
                )}
                connection.executemany("""INSERT INTO new_url_analyses
                    (site_id, url, normalized_url, first_seen_crawl_id, sitemap_lastmod,
                     discovered_at, status, label, keyword_name, analysis_note, analyzed_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", [
                    (row["site_id"], row["url"], normalized, row["crawl_id"],
                     row["lastmod"] or "", row["finished_at"],
                     "analyzed" if tag is not None else "pending",
                     tag["label"] if tag is not None else None,
                     tag["keyword_name"] if tag is not None else "",
                     tag["analysis_note"] if tag is not None else "",
                     tag["last_analyzed_at"] if tag is not None else None)
                    for row in historical
                    for normalized in [self.normalize_url(row["url"])]
                    for tag in [tags.get(normalized)]
                ])
            for action in ("INSERT", "UPDATE"):
                connection.execute(f"""CREATE TRIGGER IF NOT EXISTS sync_new_url_analyses_tag_{action.lower()}
                    AFTER {action} ON url_analysis_tags
                    BEGIN
                      UPDATE new_url_analyses SET status = 'analyzed', label = NEW.label,
                        keyword_name = NEW.keyword_name, analysis_note = NEW.analysis_note,
                        analyzed_at = NEW.last_analyzed_at
                      WHERE normalized_url = NEW.normalized_url;
                    END""")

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
            finished_at = self._now()
            for item in urls:
                exists = connection.execute(
                    "SELECT 1 FROM seen_urls WHERE site_id = ? AND url = ?", (site_id, item["url"]),
                ).fetchone()
                if exists is None and has_baseline:
                    new_urls.append(item)
                connection.execute(
                    "INSERT OR IGNORE INTO seen_urls (site_id, url, first_seen_crawl_id, first_appeared_at) VALUES (?, ?, ?, ?)",
                    (site_id, item["url"], crawl_id, item["lastmod"] if self._parse_lastmod(item["lastmod"]) else finished_at),
                )
            for item in new_urls:
                connection.execute(
                    """INSERT INTO new_url_details
                       (crawl_id, site_id, url, path_group, lastmod, changefreq, priority)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (crawl_id, site_id, item["url"], item["path_group"], item["lastmod"], item["changefreq"], item["priority"]),
                )
            for item in new_urls:
                normalized = self.normalize_url(item["url"])
                tag = connection.execute(
                    "SELECT * FROM url_analysis_tags WHERE normalized_url = ?", (normalized,),
                ).fetchone()
                connection.execute(
                    """INSERT OR IGNORE INTO new_url_analyses
                       (site_id, url, normalized_url, first_seen_crawl_id,
                        sitemap_lastmod, discovered_at, status, label,
                        keyword_name, analysis_note, analyzed_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (site_id, item["url"], normalized, crawl_id, item["lastmod"], finished_at,
                     "analyzed" if tag is not None else "pending",
                     tag["label"] if tag is not None else None,
                     tag["keyword_name"] if tag is not None else "",
                     tag["analysis_note"] if tag is not None else "",
                     tag["last_analyzed_at"] if tag is not None else None),
                )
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
                actual = item["lastmod"] if self._parse_lastmod(item["lastmod"]) else None
                first_ingested = connection.execute("""SELECT crawls.finished_at FROM seen_urls seen
                    JOIN crawls ON crawls.id = seen.first_seen_crawl_id
                    WHERE seen.site_id = ? AND seen.url = ?""", (site_id, item["url"])).fetchone()
                fallback = (first_ingested[0] if first_ingested and first_ingested[0] else finished_at)
                effective = actual or fallback
                connection.execute(
                    """INSERT INTO crawl_url_snapshots
                       (crawl_id, site_id, normalized_url, url, path_group,
                        lastmod, changefreq, priority, captured_at, effective_lastmod, lastmod_source)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (crawl_id, site_id, normalized_url, item["url"],
                     item["path_group"], item["lastmod"], item["changefreq"],
                     item["priority"], finished_at, effective, "sitemap" if actual else "first_seen"),
                )
                connection.execute(
                    """UPDATE template_inventory_links
                       SET crawl_id = ?, sitemap_lastmod = ?
                       WHERE site_id = ? AND normalized_url = ?""",
                    (crawl_id, item["lastmod"], site_id, normalized_url),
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
