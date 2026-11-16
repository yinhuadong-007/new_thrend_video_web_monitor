"""Controlled local MCP tools; run with python -m sitemap_monitor.mcp_server."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from mcp.server.fastmcp import FastMCP, Image
from pydantic import StrictInt

from sitemap_monitor.service import SitemapMonitor
from sitemap_monitor import keyword_research, social_research, social_queue, capture_jobs, shared_filters


def create_mcp_server(database_path: Path | str = "data/monitor.db") -> FastMCP:
    """Build the controlled tool adapter without starting a transport."""
    monitor = SitemapMonitor(database_path)
    server = FastMCP("sitemap-template-monitor")

    @server.tool()
    def list_scored_keyword_research() -> list[dict]:
        """List keyword research history, active status and per-platform social scoring status. Reuse active records; old five-part scores are not social scores."""
        results = keyword_research.list_results(monitor.database_path)
        for item in results:
            item['social'] = social_research.get_results(monitor.database_path, item['id'])
        return results

    @server.tool()
    def save_scored_keyword_research(result: dict) -> dict:
        """Legacy five-part 100-point scoring interface, retained for historical compatibility. For current social scoring use the social research job and claimed platform score tools. Active duplicates are rejected."""
        return {"id": keyword_research.save_result(monitor.database_path, result)}

    @server.tool()
    def create_keyword_social_research(keyword_name: str) -> dict:
        """Create an active pending keyword for the new social screenshot scoring workflow. Existing active keywords must not be duplicated."""
        return {'id': keyword_research.create_social_pending(monitor.database_path, keyword_name)}

    @server.tool()
    def complete_keyword_opportunity_analysis(research_id: StrictInt, scores: dict, analysis: str, sources: list[str]) -> dict:
        """Fill an active pending opportunity analysis without changing social scores. Use null for dimensions lacking evidence; preserve existing analyses."""
        return {'id': keyword_research.complete_opportunity_analysis(monitor.database_path, research_id, scores, analysis, sources)}

    @server.tool()
    def save_keyword_social_scores(research_id: StrictInt, scores: dict) -> dict:
        """Save agent-verified screenshot evidence for both platforms. Count up to the first 10 identifiable covers in page order, scoring matching_count out of 10. An explicit No results page is 0/10. Only save after verifying the screenshot; loading, login, and error pages are not zero-result pages."""
        return social_research.save_scores(monitor.database_path, research_id, scores)

    @server.tool()
    def save_keyword_social_platform_score(research_id: StrictInt, platform: str, sample_count: StrictInt, matching_count: StrictInt, note: str) -> dict:
        """Save one verified platform score immediately after inspecting its screenshot. Count up to the first 10 identifiable covers in page order; the score denominator is 10 even with fewer results. An explicit No results page is 0/10. Total remains pending until both platform scores exist."""
        return social_research.save_platform_score(monitor.database_path, research_id, platform,
            {'sample_count': sample_count, 'matching_count': matching_count, 'note': note})

    @server.tool()
    def start_social_research_job(include_popliqo: bool = False) -> dict:
        """Freeze a batch of active, unscored research records from the past 72 hours. Popliqo matches are excluded by default. An existing unfinished batch must be resumed instead of duplicated."""
        rows = monitor.mark_popliqo_keywords(keyword_research.list_results(monitor.database_path, recent_days=3))
        ids = [row['id'] for row in rows if row['active'] and (include_popliqo or not row['in_popliqo'])
               and social_research.get_results(monitor.database_path, row['id'])['total'] is None]
        if not ids:
            return {'job_id': None, 'message': 'No matching unscored keywords'}
        job = social_queue.create_job(monitor.database_path, ids, include_popliqo=include_popliqo)
        return social_queue.get_job(monitor.database_path, job)

    @server.tool()
    def list_social_research_jobs() -> list[dict]:
        """List persisted batches and their item states. Resume a batch with pending or expired items rather than starting another."""
        return social_queue.list_jobs(monitor.database_path)

    @server.tool()
    def start_capture_job(ids: list[StrictInt] | None = None) -> dict:
        """Start capture using server-saved web filters, or explicit keyword IDs if supplied. Reject concurrent capture jobs."""
        if ids is None:
            filters = shared_filters.read(monitor.database_path)
            if filters is None:
                raise ValueError('No saved web filters; apply filters on the web page first')
            ids = shared_filters.selected_ids(monitor, filters)
            if not ids:
                return {'job_id': None, 'message': 'No active keywords match the saved filters'}
        job = capture_jobs.create(monitor.database_path, ids)
        capture_jobs.launch(monitor.database_path, job['id'])
        return capture_jobs.get(monitor.database_path, job['id'])

    @server.tool()
    def get_capture_batch_for_analysis() -> dict:
        """Return only the keywords frozen by the latest screenshot capture job, their platform screenshot status and batch ID. Use get_capture_batch_image for the image, then save_keyword_social_platform_score after visual review."""
        job = capture_jobs.reconcile(monitor.database_path)
        if not job:
            return {'job_id': None, 'items': []}
        items = [{'research_id': rid, 'keyword_name': keyword,
                  'social': social_research.get_results(monitor.database_path, rid)}
                 for rid, keyword in json.loads(job['items'])]
        return {'job_id': job['id'], 'status': job['status'], 'items': items}

    @server.tool()
    def get_capture_batch_image(job_id: str, research_id: StrictInt, platform: str) -> Image:
        """Inspect this image before scoring. Count all visible post cards, including partially visible cards. A blank or solid placeholder or play icon without a visible cover is unloaded even if text or counts appear. If over 90% of cards are unloaded, call delete_unloaded_social_screenshot and leave the platform unscored. An explicit No results page has no cards and is valid evidence for 0/10; do not delete it. This does not trigger capture."""
        job = capture_jobs.get(monitor.database_path, job_id)
        if not job or research_id not in [item[0] for item in json.loads(job['items'])]:
            raise ValueError('Keyword is not in the selected batch')
        if platform not in social_research.PLATFORMS:
            raise ValueError('Unsupported platform')
        item = social_research.get_results(monitor.database_path, research_id)['platforms'].get(platform, {})
        name = item.get('screenshot')
        if not name or Path(name).name != name:
            raise ValueError('No saved screenshot')
        image_path = Path(monitor.database_path).resolve().parent / 'social-screenshots' / name
        if not image_path.is_file(): raise ValueError('Screenshot file is missing')
        return Image(path=image_path, format='png')

    @server.tool()
    def delete_unloaded_social_screenshot(research_id: StrictInt, platform: str, screenshot: str, total_cards: StrictInt, unloaded_cards: StrictInt) -> dict:
        """After visual inspection, delete the exact screenshot when more than 90% of its visible post cards have no cover or video image. Supply the screenshot filename from the research record and the counts of all visible cards. Do not call for a No results page, zero cards, login, errors, or uncertain cases. Deletion also clears that platform's score; mark the item needs_review for recapture instead of scoring it zero."""
        if total_cards <= 0 or unloaded_cards < 0 or unloaded_cards > total_cards or unloaded_cards * 10 <= total_cards * 9:
            raise ValueError('Deletion requires more than 90% unloaded visible cards')
        return social_research.delete_screenshot(monitor.database_path, research_id, platform, screenshot)

    @server.tool()
    def claim_social_research_item(job_id: str) -> dict | None:
        """Claim the next keyword for 30 minutes. Visually inspect existing captures before scoring. If over 90% of visible post cards lack images, call delete_unloaded_social_screenshot and finish as needs_review for recapture. Explicit No results pages are valid 0/10, not unloaded screenshots. Start captures separately using start_capture_job or the web page. Expired claims are recovered on the next claim."""
        return social_queue.claim_next(monitor.database_path, job_id)

    @server.tool()
    def renew_social_research_item(job_id: str, research_id: StrictInt, token: str) -> dict:
        """Renew an unexpired claim for another 30 minutes."""
        return {'lease_until': social_queue.renew_item(monitor.database_path, job_id, research_id, token)}

    @server.tool()
    def save_claimed_social_platform_score(job_id: str, research_id: StrictInt, token: str, platform: str, sample_count: StrictInt, matching_count: StrictInt, note: str) -> dict:
        """Save a verified platform score under an active batch claim. Requires the claim token; count up to the first 10 identifiable covers in page order and score out of 10. An explicit No results page is 0/10. Loading, login, and error pages remain unscored."""
        return social_queue.save_claimed_platform_score(monitor.database_path, job_id, research_id, token, platform,
            {'sample_count': sample_count, 'matching_count': matching_count, 'note': note})

    @server.tool()
    def finish_social_research_item(job_id: str, research_id: StrictInt, token: str, status: str, detail: str = '') -> dict:
        """Finish a claim as complete, needs_review, or failed. Complete requires saved scores on both platforms. Supply a concrete reason for needs_review or failed; continue with the next item."""
        return social_queue.finish_item(monitor.database_path, job_id, research_id, token, status, detail)

    @server.tool()
    def retry_social_research_items(job_id: str) -> dict:
        """Requeue failed items with fewer than three attempts after a batch sweep. Needs-review items stay unchanged and existing screenshots and scores are preserved."""
        return {'requeued': social_queue.retry_items(monitor.database_path, job_id)}

    @server.tool()
    def requeue_social_review_items(job_id: str, research_ids: list[StrictInt]) -> dict:
        """Explicitly requeue selected needs-review items after a scoring rule change. Saved screenshots and platform scores remain available for inspection and reuse."""
        return {'requeued': social_queue.requeue_review_items(monitor.database_path, job_id, research_ids)}

    @server.tool()
    def get_keyword_first_appearance_groups(days: StrictInt = 3) -> dict:
        """Return inventory keyword groups whose earliest fixed first appearance falls within the rolling window. Groups with any unknown first appearance are listed separately; use them for verification, not as confirmed recent trends."""
        if isinstance(days, bool) or not 1 <= days <= 30:
            raise ValueError("days must be from 1 through 30.")
        from datetime import datetime, timedelta, timezone
        end = datetime.now(timezone.utc)
        return monitor.get_template_inventory(start=end - timedelta(days=days), end=end, include_popliqo=True)

    @server.tool()
    def refresh_sites_if_needed() -> list[dict]:
        """Refresh configured enabled sites lacking a successful crawl today in Shanghai."""
        return monitor.refresh_sites_if_needed()

    @server.tool()
    def get_recent_template_candidates(days: StrictInt = 3) -> dict:
        """Get raw recent candidates and an opaque batch valid for 15 minutes.

        days must be 1 through 30. Only routes first discovered after a site's
        baseline and discovered within the rolling window are returned. Baseline
        routes remain excluded even after subsequent crawls; sitemap lastmod does
        not determine whether a route is new.
        The Agent classifies and groups returned candidates;
        this tool returns source records, reusable confirmed labels, and saved
        keyword hints from provisional inventory without selecting templates.
        """
        if isinstance(days, bool) or not 1 <= days <= 30:
            raise ValueError("days must be an integer from 1 through 30.")
        popliqo_refresh = monitor.refresh_popliqo_reference()
        batch = monitor.get_recent_template_candidates(days=days)
        batch["popliqo_refresh"] = popliqo_refresh
        batch["pending_popliqo_count"] = monitor.count_pending_popliqo_analyses()
        return batch

    @server.tool()
    def get_pending_popliqo_analyses(limit: StrictInt = 100) -> list[dict]:
        """Get newly discovered Popliqo template routes awaiting Agent analysis.

        Inspect each page, then save its label and canonical keyword name using
        save_popliqo_analyses before finishing the template report.
        """
        return monitor.get_pending_popliqo_analyses(limit=limit)

    @server.tool()
    def save_popliqo_analyses(results: list[dict]) -> list[dict]:
        """Persist Agent conclusions for Popliqo routes, including analysis time.

        Each result needs exact kind and slug from the pending list, label
        (template/generic_tool/ignored), and analysis_note. Template results
        additionally need a concise keyword_name shared with matching sites.
        Preserve internal prepositions in the scene name, such as of in End of Watch.
        """
        return monitor.save_popliqo_analyses(results)

    @server.tool()
    def get_pending_new_url_analyses(limit: StrictInt = 100) -> list[dict]:
        """Get new links awaiting analysis, including sitemap and discovery times."""
        return monitor.get_pending_new_url_analyses(limit=limit)

    @server.tool()
    def save_new_url_analyses(results: list[dict]) -> list[dict]:
        """Save analysis for new links. Each result needs exact site_id, crawl_id,
        url, label (template/generic_tool/ignored), and analysis_note. Templates
        additionally need a concise keyword_name. Preserve internal prepositions
        in names, such as of in End of Watch. Times are saved by the server.
        """
        return monitor.save_new_url_analyses(results)

    @server.tool()
    def review_template_inventory(results: list[dict]) -> dict:
        """Confirm imported inventory pages. Each result needs site_id, exact url,
        label (template/generic_tool/ignored), and analysis_note. Templates also
        need keyword_name. Non-template pages leave the visible inventory.
        """
        return monitor.review_template_inventory(results)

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
        Give every template item a keyword_name: a concise canonical trend or scene
        name shared by equivalent templates across sites and language variants.
        Remove descriptive tails such as Meme and AI Video and, for a confirmed matching
        base scene, Extended. Preserve internal prepositions in the core name,
        such as of in End of Watch, plus meaningful scene and model differences.
        """
        if monitor.count_pending_popliqo_analyses():
            raise ValueError("Analyze pending Popliqo links with get_pending_popliqo_analyses and save_popliqo_analyses before saving this report.")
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

    @server.tool()
    def set_report_keyword_names(report_id: StrictInt, labels: list[dict]) -> dict:
        """Name every template in an existing report and persist reusable URL labels.

        Provide exactly one {normalized_url, keyword_name} for each report item.
        Use the same concise name for the same trend or scene across websites and
        language variants. Remove descriptive tails such as Meme and AI Video and confirmed
        same-scene Extended variants. Distinct scenes should keep distinct names.
        """
        return monitor.set_report_keyword_names(report_id, labels)

    return server


def main() -> None:
    """Run only the local standard-input/output transport."""
    parser = argparse.ArgumentParser(description="Local sitemap template monitor MCP server")
    parser.add_argument("--database", default="data/monitor.db", help="SQLite database path")
    args = parser.parse_args()
    create_mcp_server(args.database).run(transport="stdio")


if __name__ == "__main__":
    main()
