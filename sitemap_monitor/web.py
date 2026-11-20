from __future__ import annotations

import csv
import io
import sqlite3
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

from flask import Flask, Response, jsonify, render_template, request, send_from_directory

from .service import SitemapMonitor
from . import keyword_research, social_research, social_queue, capture_jobs, shared_filters, traffic_image, discovery_scores


def create_app(database_path: Path | str = "data/monitor.db", fetch: Callable[[str], str] | None = None) -> Flask:
    app = Flask(__name__)
    monitor = SitemapMonitor(database_path, fetch=fetch)
    app.config["MONITOR"] = monitor
    traffic_image.initialize(monitor.database_path)
    traffic_capture_lock = threading.Lock()
    traffic_job_lock = threading.Lock()
    traffic_job = None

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

    @app.get("/page-history")
    def page_history():
        sites = monitor.list_sites()
        raw_id = request.args.get("site_id", "")
        selected = None
        pages = []
        if raw_id:
            if not raw_id.isdigit():
                return "Invalid site", 400
            selected = next((site for site in sites if site["id"] == int(raw_id)), None)
            if selected is None:
                return "Site not found", 404
            with monitor._connection() as connection:
                rows = connection.execute("""SELECT s.normalized_url, s.url, s.lastmod, s.captured_at,
                    (SELECT c1.finished_at FROM seen_urls seen JOIN crawls c1 ON c1.id = seen.first_seen_crawl_id
                     WHERE seen.site_id = s.site_id AND seen.url = s.url LIMIT 1) AS first_seen_at
                    FROM crawl_url_snapshots s JOIN crawls c ON c.id = s.crawl_id AND c.site_id = s.site_id
                    WHERE s.site_id = ? AND c.status = 'success'
                    ORDER BY s.crawl_id DESC, s.url""", (selected["id"],)).fetchall()
            grouped = {}
            for row in rows:
                key = row["normalized_url"]
                if key not in grouped:
                    grouped[key] = {"url": row["url"], "history": []}
                grouped[key]["history"].append(dict(row))
            pages = sorted(grouped.values(), key=lambda page: page["url"].lower())
        return render_template("page_history.html", sites=sites, selected=selected, pages=pages)

    @app.get("/template-updates")
    def template_updates_page():
        return render_template("template_updates.html")

    @app.get("/site-score-comparison")
    def site_score_comparison_page():
        return render_template("site_score_comparison.html")

    @app.get("/template-reports")
    def template_reports_page():
        return render_template("template_reports.html")

    @app.get("/keyword-research")
    def keyword_research_page():
        return render_template("keyword_research.html")

    @app.get("/api/keyword-research")
    def keyword_research_list():
        recent = request.args.get("recent_days")
        if recent is not None and recent != "3":
            return jsonify({"error": "recent_days must be 3."}), 400
        results = keyword_research.list_results(monitor.database_path, recent_days=3 if recent else None)
        if any(key in request.args for key in ('start', 'end', 'time_basis', 'include_popliqo')):
            start_text, end_text = request.args.get('start'), request.args.get('end')
            basis = request.args.get('time_basis', 'earliest')
            include = request.args.get('include_popliqo', '0')
            if bool(start_text) != bool(end_text) or basis not in {'earliest', 'latest'} or include not in {'0', '1'}:
                return jsonify({'error': 'Invalid inventory filters.'}), 400
            try:
                start = datetime.fromisoformat(start_text.replace('Z', '+00:00')) if start_text else None
                end = datetime.fromisoformat(end_text.replace('Z', '+00:00')) if end_text else None
                inventory = monitor.get_template_inventory(start=start, end=end, time_basis=basis,
                    include_popliqo=include == '1', inventory_date_fallback=True)
            except ValueError as exc:
                return jsonify({'error': str(exc)}), 400
            with monitor._connection() as connection:
                names = monitor._known_keyword_names(connection)
                merges = monitor._keyword_merge_map(connection)
            allowed = {monitor._keyword_match_key(group['keyword_name']): group['keyword_name'] for group in inventory['groups']}
            matched = []
            for item in results:
                key = monitor._keyword_match_key(monitor._resolve_keyword_name(item['keyword_name'], names, merges))
                if key in allowed:
                    item['keyword_name'] = allowed[key]
                    matched.append(item)
            results = matched
        monitor.mark_popliqo_keywords(results)
        for item in results:
            item['social'] = social_research.get_results(monitor.database_path, item['id'])
        return jsonify(results)

    @app.route('/api/shared-filters', methods=['GET', 'PUT'])
    def shared_filter_settings():
        if request.method == 'GET':
            return jsonify(shared_filters.read(monitor.database_path))
        try:
            return jsonify(shared_filters.save(monitor.database_path, request.get_json(silent=True)))
        except ValueError as exc:
            return jsonify({'error': str(exc)}), 400

    @app.get('/api/social-jobs')
    def social_jobs():
        return jsonify(social_queue.list_jobs(monitor.database_path))

    @app.get('/api/capture-jobs/latest')
    def capture_job_latest():
        return jsonify(capture_jobs.reconcile(monitor.database_path))

    @app.post('/api/capture-jobs')
    def capture_job_start():
        try:
            payload = request.get_json(silent=True) or {}
            if payload.get('use_saved_filters') is True:
                filters = shared_filters.read(monitor.database_path)
                if filters is None:
                    raise ValueError('请先应用筛选条件')
                ids = shared_filters.selected_ids(monitor, filters)
            else:
                ids = payload.get('ids')
            job = capture_jobs.create(monitor.database_path, ids)
            capture_jobs.launch(monitor.database_path, job['id'])
            return jsonify(capture_jobs.get(monitor.database_path, job['id'])), 202
        except ValueError as exc:
            return jsonify({'error': str(exc)}), 409
        except Exception as exc:
            return jsonify({'error': str(exc)}), 500

    @app.post('/api/capture-jobs/<job_id>/stop')
    def capture_job_stop(job_id):
        try:
            return jsonify(capture_jobs.stop(monitor.database_path, job_id))
        except ValueError as exc:
            return jsonify({'error': str(exc)}), 409
        except Exception as exc:
            return jsonify({'error': str(exc)}), 500

    @app.put('/api/keyword-research/<int:research_id>/social/scores')
    def set_manual_social_scores(research_id):
        try:
            payload = request.get_json(silent=True)
            if not isinstance(payload, dict) or set(payload) != {'scores'}:
                raise ValueError('请提供平台分数')
            return jsonify(social_research.save_manual_scores(monitor.database_path, research_id, payload['scores']))
        except LookupError as exc:
            return jsonify({'error': str(exc)}), 404
        except ValueError as exc:
            return jsonify({'error': str(exc)}), 400

    @app.put('/api/keyword-research/<int:research_id>/social/<platform>/score')
    def set_manual_social_score(research_id, platform):
        try:
            payload = request.get_json(silent=True)
            if not isinstance(payload, dict) or set(payload) != {'score'}:
                raise ValueError('请提供平台分数')
            return jsonify(social_research.save_manual_score(monitor.database_path, research_id, platform, payload['score']))
        except LookupError as exc:
            return jsonify({'error': str(exc)}), 404
        except ValueError as exc:
            return jsonify({'error': str(exc)}), 400

    @app.post('/api/keyword-research/<int:research_id>/social/<platform>/screenshot')
    def paste_social_screenshot(research_id, platform):
        try:
            upload = request.files.get('image')
            if upload is None:
                raise ValueError('请选择图片')
            return jsonify(social_research.save_pasted_screenshot(monitor.database_path, research_id, platform,
                upload.stream.read(traffic_image.MAX_BYTES + 1)))
        except LookupError as exc:
            return jsonify({'error': str(exc)}), 404
        except ValueError as exc:
            return jsonify({'error': str(exc)}), 400

    @app.delete('/api/keyword-research/<int:research_id>/social/<platform>')
    def delete_social_screenshot(research_id, platform):
        try:
            payload = request.get_json(silent=True) or {}
            return jsonify(social_research.delete_screenshot(monitor.database_path, research_id, platform, payload.get('screenshot')))
        except FileExistsError as exc:
            return jsonify({'error': str(exc)}), 409
        except ValueError as exc:
            return jsonify({'error': str(exc)}), 400
        except OSError:
            return jsonify({'error': '无法删除截图，请重试'}), 500

    @app.get('/social-screenshots/<path:filename>')
    def social_screenshot(filename):
        return send_from_directory(Path(monitor.database_path).resolve().parent / 'social-screenshots', filename)

    @app.post("/api/keyword-research")
    def keyword_research_save():
        try:
            item_id = keyword_research.save_result(monitor.database_path, request.get_json(silent=True))
            return jsonify({"id": item_id}), 201
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        except FileExistsError as exc:
            return jsonify({"error": str(exc)}), 409

    @app.put('/api/keyword-research/<int:item_id>/opportunity')
    def keyword_opportunity_update(item_id):
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({'error': 'A JSON object is required.'}), 400
        try:
            keyword_research.complete_opportunity_analysis(monitor.database_path, item_id, data.get('scores'), data.get('analysis'), data.get('sources'))
            return jsonify({'id': item_id})
        except ValueError as exc:
            return jsonify({'error': str(exc)}), 400

    @app.delete("/api/keyword-research/<int:item_id>")
    def keyword_research_remove(item_id):
        if not keyword_research.unarchive(monitor.database_path, item_id):
            return jsonify({"error": "Record not found or already removed."}), 404
        return jsonify({"success": True})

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

    @app.get('/api/popliqo-card')
    def popliqo_card():
        with monitor._connection() as connection:
            row = connection.execute('SELECT status,finished_at,total_links,new_links,error_message FROM popliqo_reference_crawls ORDER BY id DESC LIMIT 1').fetchone()
        info = dict(row) if row else {'status': None, 'finished_at': None, 'total_links': None, 'new_links': None, 'error_message': None}
        info['has_traffic_image'] = traffic_image.get_reference(monitor.database_path, 'popliqo') is not None
        return jsonify(info)

    @app.post('/api/popliqo-card/refresh')
    def popliqo_card_refresh():
        result = monitor.refresh_popliqo_reference()
        return jsonify(result), 200 if result['status'] == 'success' else 502

    @app.get('/api/popliqo-card/templates')
    def popliqo_card_templates():
        with monitor._connection() as connection:
            crawl = connection.execute("SELECT id,finished_at,total_links FROM popliqo_reference_crawls WHERE status='success' ORDER BY id DESC LIMIT 1").fetchone()
            if crawl is None:
                return jsonify({'crawl_id': None, 'finished_at': None, 'items': []})
            rows = connection.execute("""SELECT kind,slug,url,keyword_name,status,label,analysis_note,
                    first_appeared_at,discovered_at,sitemap_lastmod
                FROM popliqo_reference_templates WHERE last_seen_crawl_id=?
                ORDER BY discovered_at DESC,kind,slug""", (crawl['id'],)).fetchall()
        return jsonify({'crawl_id': crawl['id'], 'finished_at': crawl['finished_at'], 'items': [dict(row) for row in rows]})

    @app.route('/api/popliqo-card/traffic-image', methods=['GET', 'POST'])
    def popliqo_card_image():
        if request.method == 'GET':
            image = traffic_image.get_reference(monitor.database_path, 'popliqo')
            if image is None:
                return error('尚无图片。', 404)
            return Response(image, mimetype='image/png', headers={'Cache-Control': 'no-store'})
        upload = request.files.get('image')
        if upload is None:
            return error('请选择图片。', 400)
        try:
            traffic_image.save_reference(monitor.database_path, 'popliqo', upload.stream.read(traffic_image.MAX_BYTES + 1))
            return jsonify({'success': True})
        except ValueError as exc:
            return error(str(exc), 400)

    @app.post('/api/popliqo-card/traffic-image/capture')
    def popliqo_card_capture():
        if not traffic_capture_lock.acquire(blocking=False):
            return error('流量截图正在获取中，请稍后重试。', 409)
        try:
            image = traffic_image.capture_chart('popliqo.com')
            traffic_image.save_reference(monitor.database_path, 'popliqo', image)
            return jsonify({'success': True})
        except (ValueError, OSError) as exc:
            return error(str(exc), 502)
        finally:
            traffic_capture_lock.release()

    @app.route("/api/sites/<int:site_id>/traffic-image", methods=["GET", "POST"])
    def site_traffic_image(site_id):
        if site_for_id(site_id) is None:
            return error("站点不存在。", 404)
        if request.method == "GET":
            image = traffic_image.get(monitor.database_path, site_id)
            if image is None:
                return error("尚无图片。", 404)
            return Response(image, mimetype="image/png", headers={"Cache-Control": "no-store"})
        upload = request.files.get("image")
        if upload is None:
            return error("请选择图片。", 400)
        try:
            traffic_image.save(monitor.database_path, site_id, upload.stream.read(traffic_image.MAX_BYTES + 1))
            return jsonify({"success": True})
        except ValueError as exc:
            return error(str(exc), 400)

    @app.post("/api/sites/<int:site_id>/traffic-image/capture")
    def capture_site_traffic_image(site_id):
        site = site_for_id(site_id)
        if site is None:
            return error("站点不存在。", 404)
        if not traffic_capture_lock.acquire(blocking=False):
            return error("流量截图正在获取中，请稍后重试。", 409)
        try:
            domain = urlsplit(site["sitemap_url"]).hostname
            image = traffic_image.capture_chart(domain)
            current = site_for_id(site_id)
            if current is None or urlsplit(current["sitemap_url"]).hostname != domain:
                return error("站点已变更，请重新获取流量图。", 409)
            traffic_image.save(monitor.database_path, site_id, image)
            return jsonify({"success": True})
        except (ValueError, OSError) as exc:
            return error(str(exc), 502)
        finally:
            traffic_capture_lock.release()

    @app.route('/api/sites/traffic-images/capture-all', methods=['GET', 'POST'])
    def capture_all_traffic_images():
        nonlocal traffic_job
        if request.method == 'GET':
            with traffic_job_lock:
                return jsonify(traffic_job)
        missing_text = request.args.get('missing', '0')
        if missing_text not in {'0', '1'}:
            return error('Invalid missing filter.', 400)
        missing_only = missing_text == '1'
        if not traffic_capture_lock.acquire(blocking=False):
            return error('流量截图正在获取中，请稍后重试。', 409)
        try:
            sites = monitor.list_sites()
            if missing_only:
                sites = [site for site in sites if traffic_image.get(monitor.database_path, site['id']) is None]
        except Exception:
            traffic_capture_lock.release()
            raise
        job = {'id': uuid.uuid4().hex, 'status': 'running', 'mode': 'missing' if missing_only else 'all', 'total': len(sites), 'current': None, 'results': []}
        with traffic_job_lock:
            traffic_job = job
        def worker():
            try:
                try:
                    if not sites:
                        with traffic_job_lock:
                            job['status'] = 'completed'
                        return
                    with traffic_image.TrafficSession() as session:
                        for site in sites:
                            with traffic_job_lock:
                                job['current'] = site['name']
                            try:
                                if missing_only and traffic_image.get(monitor.database_path, site['id']) is not None:
                                    with traffic_job_lock:
                                        job['results'].append({'site_id': site['id'], 'name': site['name'], 'status': 'skipped'})
                                    continue
                                domain = urlsplit(site['sitemap_url']).hostname
                                image = session.capture(domain)
                                current = site_for_id(site['id'])
                                if current is None or urlsplit(current['sitemap_url']).hostname != domain:
                                    raise ValueError('站点已变更，请重新获取。')
                                if missing_only:
                                    saved = traffic_image.save_if_missing(monitor.database_path, site['id'], image)
                                else:
                                    traffic_image.save(monitor.database_path, site['id'], image)
                                    saved = True
                                item = {'site_id': site['id'], 'name': site['name'], 'status': 'success' if saved else 'skipped'}
                            except Exception as exc:
                                item = {'site_id': site['id'], 'name': site['name'], 'status': 'failed', 'error': str(exc)}
                            with traffic_job_lock:
                                job['results'].append(item)
                    with traffic_job_lock:
                        job['status'] = 'completed'
                except Exception as exc:
                    with traffic_job_lock:
                        job['status'] = 'failed'
                        job['error'] = str(exc)
            finally:
                with traffic_job_lock:
                    job['current'] = None
                traffic_capture_lock.release()
        try:
            threading.Thread(target=worker, daemon=True).start()
        except Exception:
            traffic_capture_lock.release()
            with traffic_job_lock:
                job['status'] = 'failed'
                job['error'] = '无法启动截图任务。'
            raise
        with traffic_job_lock:
            return jsonify(job), 202

    @app.get("/api/sites")
    def list_sites():
        sites = monitor.list_sites()
        for site in sites:
            site["has_traffic_image"] = traffic_image.get(monitor.database_path, site["id"]) is not None
        return jsonify(sites)

    @app.route('/api/discovery-scores', methods=['GET', 'POST'])
    def discovery_score_endpoint():
        if request.method == 'GET':
            return jsonify(discovery_scores.snapshot(monitor))
        try:
            payload = request.get_json(silent=True) or {}
            previous = discovery_scores.snapshot(monitor)
            parameters = payload.get('parameters', previous['parameters'] if previous else {})
            return jsonify(discovery_scores.refresh(monitor, parameters))
        except ValueError as exc:
            return jsonify(error=str(exc)), 400

    @app.get("/api/template-reports")
    def list_template_reports():
        return jsonify(monitor.list_template_reports())

    @app.get("/api/template-inventory")
    def get_template_inventory():
        start_text, end_text = request.args.get("start"), request.args.get("end")
        time_basis = request.args.get("time_basis", "earliest")
        if time_basis not in {"earliest", "latest"}:
            return error("time_basis must be earliest or latest.", 400)
        include_popliqo_text = request.args.get("include_popliqo", "0")
        if include_popliqo_text not in {"0", "1"}:
            return error("include_popliqo must be 0 or 1.", 400)
        if bool(start_text) != bool(end_text):
            return error("Provide both start and end times.", 400)
        try:
            start = datetime.fromisoformat(start_text.replace("Z", "+00:00")) if start_text else None
            end = datetime.fromisoformat(end_text.replace("Z", "+00:00")) if end_text else None
            return jsonify(monitor.get_template_inventory(start=start, end=end,
                include_popliqo=include_popliqo_text == "1", time_basis=time_basis, inventory_date_fallback=True))
        except ValueError as exc:
            return error(str(exc), 400)

    @app.get("/api/keyword-names")
    def list_keyword_names():
        return jsonify(monitor.list_keyword_names())

    @app.put("/api/template-priorities")
    def set_template_priority():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or "priority" not in payload:
            return error("A JSON object with priority is required.", 400)
        try:
            return jsonify(monitor.set_template_priority(payload.get("keyword_name"), payload["priority"]))
        except ValueError as exc:
            return error(str(exc), 400)

    @app.get("/api/keyword-merges")
    def list_keyword_merges():
        return jsonify(monitor.list_keyword_merges())

    @app.post("/api/keyword-merges")
    def merge_keyword_names():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return error("A JSON object is required.", 400)
        try:
            result = monitor.merge_keyword_names(payload.get("target_name"), payload.get("source_names"))
            return jsonify(result), 201
        except ValueError as exc:
            return error(str(exc), 400)

    @app.delete("/api/keyword-merges")
    def delete_keyword_merge():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return error("A JSON object is required.", 400)
        try:
            deleted = monitor.delete_keyword_merge(payload.get("source_name"))
        except ValueError as exc:
            return error(str(exc), 400)
        if not deleted:
            return error("Keyword merge not found.", 404)
        return jsonify({"deleted": True})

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
        traffic_image.delete(monitor.database_path, site_id)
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
