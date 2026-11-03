from __future__ import annotations

import csv
import io
import sqlite3
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

from flask import Flask, Response, jsonify, render_template, request

from .service import SitemapMonitor


def create_app(database_path: Path | str = "data/monitor.db", fetch: Callable[[str], str] | None = None) -> Flask:
    app = Flask(__name__)
    monitor = SitemapMonitor(database_path, fetch=fetch)
    app.config["MONITOR"] = monitor

    # Keep the legacy route bound to the seeded site's ID, even if its name changes.
    with sqlite3.connect(monitor.database_path) as connection:
        connection.execute("""CREATE TABLE IF NOT EXISTS legacy_site_identity (
            id INTEGER PRIMARY KEY CHECK (id = 1), site_id INTEGER NOT NULL
        )""")
        saved = connection.execute("SELECT site_id FROM legacy_site_identity WHERE id = 1").fetchone()
        if saved is None:
            sites = monitor.list_sites()
            original = next((site for site in sites if site["id"] == 1), None)
            if original is None:
                original = next((site for site in sites if site["name"] == "Genematic"), None)
            legacy_site_id = original["id"] if original is not None else None
            if legacy_site_id is not None:
                connection.execute(
                    "INSERT INTO legacy_site_identity (id, site_id) VALUES (1, ?)", (legacy_site_id,)
                )
        else:
            legacy_site_id = saved[0]

    @app.get("/")
    def index():
        return render_template("index.html")

    def error(message: str, status: int):
        return jsonify({"error": message}), status

    def site_for_id(site_id: int) -> dict | None:
        return next((site for site in monitor.list_sites() if site["id"] == site_id), None)

    def genematic_id() -> int | None:
        return legacy_site_id if site_for_id(legacy_site_id) is not None else None

    def valid_sitemap_url(value: object) -> bool:
        if not isinstance(value, str) or not value or value != value.strip():
            return False
        try:
            parsed = urlsplit(value)
            parsed.port  # Access validates numeric range and rejects malformed ports.
            return parsed.scheme in {"http", "https"} and bool(parsed.hostname) and not any(char.isspace() for char in value)
        except ValueError:
            return False

    def site_payload(existing: dict | None = None):
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return None, "A JSON object is required."
        name = payload.get("name", existing["name"] if existing else None)
        sitemap_url = payload.get("sitemap_url", existing["sitemap_url"] if existing else None)
        enabled = payload.get("enabled", existing["enabled"] if existing else True)
        if not isinstance(name, str) or not name.strip():
            return None, "Website name must be non-empty."
        if not valid_sitemap_url(sitemap_url):
            return None, "Sitemap URL must be an absolute HTTP or HTTPS URL."
        if not isinstance(enabled, bool):
            return None, "Enabled must be a boolean."
        return {"name": name.strip(), "sitemap_url": sitemap_url, "enabled": enabled}, None

    @app.get("/api/sites")
    def list_sites():
        return jsonify(monitor.list_sites())

    @app.get("/api/template-reports")
    def list_template_reports():
        return jsonify(monitor.list_template_reports())

    @app.get("/api/template-reports/<int:report_id>")
    def get_template_report(report_id: int):
        report = monitor.get_template_report(report_id)
        if report is None:
            return error("Template report not found.", 404)
        return jsonify(report)

    @app.post("/api/sites")
    def create_site():
        fields, message = site_payload()
        if message:
            return error(message, 400)
        try:
            site = monitor.create_site(fields["name"], fields["sitemap_url"])
            if not fields["enabled"]:
                site = monitor.update_site(site["id"], **fields)
        except sqlite3.IntegrityError:
            return error("Website name already exists.", 400)
        return jsonify(site), 201

    @app.patch("/api/sites/order")
    def reorder_sites():
        payload = request.get_json(silent=True)
        site_ids = payload.get("site_ids") if isinstance(payload, dict) else None
        if not isinstance(site_ids, list) or any(not isinstance(site_id, int) or isinstance(site_id, bool) for site_id in site_ids):
            return error("site_ids must be a list of website IDs.", 400)
        try:
            monitor.reorder_sites(site_ids)
        except ValueError as error_message:
            return error(str(error_message), 400)
        return jsonify(monitor.list_sites())

    @app.patch("/api/sites/<int:site_id>")
    def update_site(site_id: int):
        site = site_for_id(site_id)
        if site is None:
            return error("Site not found.", 404)
        fields, message = site_payload(site)
        if message:
            return error(message, 400)
        try:
            return jsonify(monitor.update_site(site_id, **fields))
        except sqlite3.IntegrityError:
            return error("Website name already exists.", 400)

    @app.delete("/api/sites/<int:site_id>")
    def delete_site(site_id: int):
        if not monitor.delete_site(site_id):
            return error("Site not found.", 404)
        return "", 204

    @app.post("/api/sites/<int:site_id>/crawls")
    def create_site_crawl(site_id: int):
        if site_for_id(site_id) is None:
            return error("Site not found.", 404)
        try:
            return jsonify(monitor.crawl_site(site_id)), 201
        except ValueError:
            return error("Site not found.", 404)

    @app.post("/api/crawls/all")
    def create_all_crawls():
        return jsonify(monitor.crawl_all()), 201

    @app.get("/api/sites/<int:site_id>/crawls")
    def list_site_crawls(site_id: int):
        if site_for_id(site_id) is None:
            return error("Site not found.", 404)
        return jsonify([crawl for crawl in monitor.list_crawls() if crawl["site_id"] == site_id])

    def crawl_for_site(site_id: int, crawl_id: int) -> dict | None:
        crawl = monitor.get_crawl(crawl_id)
        return crawl if crawl is not None and crawl["site_id"] == site_id else None

    @app.get("/api/sites/<int:site_id>/crawls/<int:crawl_id>")
    def get_site_crawl(site_id: int, crawl_id: int):
        if site_for_id(site_id) is None:
            return error("Site not found.", 404)
        crawl = crawl_for_site(site_id, crawl_id)
        if crawl is None:
            return error("Crawl not found.", 404)
        return jsonify(crawl)

    def csv_response(crawl: dict, crawl_id: int):
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(["URL", "Path group", "Last modified", "Change frequency", "Priority"])
        for item in crawl["new_url_details"]:
            writer.writerow([item["url"], item["path_group"], item["lastmod"], item["changefreq"], item["priority"]])
        return Response(
            output.getvalue(),
            mimetype="text/csv",
            headers={"Content-Disposition": f"attachment; filename=crawl-{crawl_id}-new-urls.csv"},
        )

    @app.get("/api/sites/<int:site_id>/crawls/<int:crawl_id>/export.csv")
    def export_site_crawl(site_id: int, crawl_id: int):
        if site_for_id(site_id) is None:
            return error("Site not found.", 404)
        crawl = crawl_for_site(site_id, crawl_id)
        if crawl is None:
            return error("Crawl not found.", 404)
        return csv_response(crawl, crawl_id)

    @app.post("/api/crawls")
    def create_crawl():
        nonlocal legacy_site_id
        site_id = genematic_id()
        if site_id is None:
            result = monitor.crawl()
            legacy_site_id = result["site_id"]
            with sqlite3.connect(monitor.database_path) as connection:
                connection.execute(
                    """INSERT INTO legacy_site_identity (id, site_id) VALUES (1, ?)
                       ON CONFLICT(id) DO UPDATE SET site_id = excluded.site_id""",
                    (legacy_site_id,),
                )
        else:
            result = monitor.crawl_site(site_id)
        return jsonify(result), 201

    @app.get("/api/crawls")
    def list_crawls():
        site_id = genematic_id()
        return jsonify([crawl for crawl in monitor.list_crawls() if crawl["site_id"] == site_id])

    @app.get("/api/crawls/<int:crawl_id>")
    def get_crawl(crawl_id: int):
        crawl = crawl_for_site(genematic_id(), crawl_id)
        if crawl is None:
            return jsonify({"error": "Crawl not found."}), 404
        return jsonify(crawl)

    @app.get("/api/crawls/<int:crawl_id>/export.csv")
    def export_crawl(crawl_id: int):
        crawl = crawl_for_site(genematic_id(), crawl_id)
        if crawl is None:
            return jsonify({"error": "Crawl not found."}), 404
        return csv_response(crawl, crawl_id)

    return app
