"""EU Career Site Jobs: one Actor for the public job feeds of common European and US ATS platforms."""

from __future__ import annotations

import asyncio
import re
from datetime import datetime, timezone

import httpx
from apify import Actor

from . import platforms as P

USER_AGENT = "Mozilla/5.0 (compatible; eu-career-jobs/1.0; +https://apify.com)"
CONCURRENCY = 5
RETRIES = 3


async def fetch(client: httpx.AsyncClient, url: str) -> httpx.Response:
    """GET with retries on timeouts, 429 and 5xx."""
    last: Exception | None = None
    for attempt in range(RETRIES):
        try:
            resp = await client.get(url)
            if resp.status_code == 429 or resp.status_code >= 500:
                last = httpx.HTTPStatusError(f"HTTP {resp.status_code}", request=resp.request, response=resp)
                await asyncio.sleep(2 ** attempt * 2)
                continue
            return resp
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last = exc
            await asyncio.sleep(2 ** attempt * 2)
    raise RuntimeError(f"Request failed after {RETRIES} attempts: {last}")


def matches(job: dict, keywords: list[str], exclude: list[str], locations: list[str], remote_only: bool) -> bool:
    title = (job.get("title") or "").lower()
    if keywords and not any(k in title for k in keywords):
        return False
    if exclude and any(k in title for k in exclude):
        return False
    if remote_only and job.get("remote") is not True:
        return False
    if locations:
        haystack = " | ".join(
            str(x) for x in [job.get("location"), job.get("country"), *(job.get("locations") or [])] if x
        ).lower()
        if not any(loc in haystack for loc in locations):
            return False
    return True


async def collect_board(client: httpx.AsyncClient, board: P.Board, cfg: dict) -> list[dict]:
    """Download and parse every job of one board, then apply the filters."""
    include_description = cfg["includeDescription"]
    url = P.feed_url(board, include_description=include_description, language=cfg["personioLanguage"])

    if board.platform == "smartrecruiters":
        jobs: list[dict] = []
        offset = 0
        while True:
            resp = await fetch(client, url.format(offset=offset))
            if resp.status_code == 404:
                raise LookupError("company not found on SmartRecruiters")
            resp.raise_for_status()
            page, total = P.parse_smartrecruiters_page(board, resp.text)
            jobs.extend(page)
            offset += 100
            if not page or offset >= total or offset >= 5000:
                break
    else:
        resp = await fetch(client, url)
        if resp.status_code == 404:
            raise LookupError(f"no public job feed found ({board.platform}: {board.slug})")
        resp.raise_for_status()
        try:
            jobs = P.PARSERS[board.platform](board, resp.text)
        except Exception as exc:  # malformed or unexpected feed
            raise ValueError(f"could not read the {board.platform} feed: {exc}") from exc

    jobs = [j for j in jobs if matches(j, cfg["keywords"], cfg["excludeKeywords"], cfg["locations"], cfg["remoteOnly"])]
    if cfg["maxJobsPerCompany"]:
        jobs = jobs[: cfg["maxJobsPerCompany"]]

    if board.platform == "smartrecruiters" and include_description:
        sem = asyncio.Semaphore(CONCURRENCY)

        async def detail(job: dict) -> dict:
            async with sem:
                try:
                    r = await fetch(client, P.smartrecruiters_detail_url(board, job["jobId"]))
                    if r.status_code == 200:
                        return P.apply_smartrecruiters_detail(job, r.text)
                except Exception as exc:  # keep the job without its description
                    Actor.log.debug(f"SmartRecruiters detail failed for {job['jobId']}: {exc}")
                return job

        jobs = list(await asyncio.gather(*(detail(j) for j in jobs)))

    if not include_description:
        for j in jobs:
            j["descriptionText"] = None
    return jobs


def monitor_key(board: P.Board) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", board.key)[:250]


async def main() -> None:
    async with Actor:
        inp = await Actor.get_input() or {}
        entries = [str(e).strip() for e in inp.get("companies") or [] if str(e).strip()]
        if not entries:
            raise ValueError('Add at least one careers page URL or "platform:company" to "companies".')

        cfg = {
            "includeDescription": bool(inp.get("includeDescription", True)),
            "keywords": [k.lower().strip() for k in inp.get("keywords") or [] if k and k.strip()],
            "excludeKeywords": [k.lower().strip() for k in inp.get("excludeKeywords") or [] if k and k.strip()],
            "locations": [k.lower().strip() for k in inp.get("locations") or [] if k and k.strip()],
            "remoteOnly": bool(inp.get("remoteOnly", False)),
            "maxJobsPerCompany": int(inp.get("maxJobsPerCompany") or 0),
            "personioLanguage": inp.get("personioLanguage") or "en",
        }
        only_new = bool(inp.get("onlyNewJobs", False))
        monitor_name = re.sub(r"[^a-z0-9-]", "-", (inp.get("monitorName") or "default").lower())[:40] or "default"

        boards: list[P.Board] = []
        summary: list[dict] = []
        for e in entries:
            try:
                b = P.detect(e)
                if b.key not in {x.key for x in boards}:
                    boards.append(b)
            except P.DetectionError as exc:
                summary.append({"input": e, "status": "skipped", "reason": str(exc), "jobs": 0})
                Actor.log.warning(str(exc))

        store = await Actor.open_key_value_store(name=f"eu-career-jobs-monitor-{monitor_name}") if only_new else None
        scraped_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        sem = asyncio.Semaphore(CONCURRENCY)
        limit_reached = False
        total_pushed = 0
        lock = asyncio.Lock()

        async with httpx.AsyncClient(
            timeout=httpx.Timeout(30.0), follow_redirects=True, headers={"User-Agent": USER_AGENT}
        ) as client:

            async def run_board(board: P.Board) -> None:
                nonlocal limit_reached, total_pushed
                async with sem:
                    if limit_reached:
                        summary.append({"input": board.key, "status": "skipped", "reason": "spending limit reached", "jobs": 0})
                        return
                    try:
                        jobs = await collect_board(client, board, cfg)
                    except Exception as exc:
                        Actor.log.warning(f"{board.key}: {exc}")
                        summary.append({"input": board.key, "status": "failed", "reason": str(exc), "jobs": 0})
                        return

                    seen: set[str] = set()
                    if store is not None:
                        seen = set(await store.get_value(monitor_key(board)) or [])
                    new_jobs = [j for j in jobs if not (store is not None and j["jobId"] in seen)]

                    pushed = 0
                    async with lock:
                        for job in new_jobs:
                            if limit_reached:
                                break
                            job["scrapedAt"] = scraped_at
                            job["isNew"] = True if store is not None else None
                            result = await Actor.push_data(job, charged_event_name="job")
                            pushed += 1
                            if result is not None and result.event_charge_limit_reached:
                                limit_reached = True
                        total_pushed += pushed

                    if store is not None and not limit_reached:
                        await store.set_value(monitor_key(board), sorted({j["jobId"] for j in jobs if j["jobId"]}))
                    summary.append({"input": board.key, "status": "ok", "jobsFound": len(jobs), "jobs": pushed})
                    await Actor.set_status_message(f"{total_pushed} jobs saved so far")

            await asyncio.gather(*(run_board(b) for b in boards))

        failed = sum(1 for s in summary if s["status"] != "ok")
        await Actor.set_value("OUTPUT", {"jobsSaved": total_pushed, "companies": summary, "spendingLimitReached": limit_reached})
        msg = f"Saved {total_pushed} jobs from {len(boards)} boards"
        if failed:
            msg += f"; {failed} input(s) failed or were skipped, see OUTPUT"
        if limit_reached:
            msg += "; stopped at your spending limit"
        await Actor.set_status_message(msg, is_terminal=True)
