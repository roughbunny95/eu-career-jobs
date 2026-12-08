"""Runs the Actor with every HTTP request answered from tests/fixtures (used by test_e2e)."""

import asyncio
from pathlib import Path

import httpx

FIX = Path(__file__).parent / "fixtures"

ROUTES = {
    "boards-api.greenhouse.io": ("greenhouse.json", "application/json"),
    "api.lever.co": ("lever.json", "application/json"),
    "api.ashbyhq.com": ("ashby.json", "application/json"),
    "apply.workable.com": ("workable.json", "application/json"),
    "teamative.jobs.personio.de": ("personio.xml", "application/xml"),
    "polestar.teamtailor.com": ("teamtailor.rss", "application/rss+xml"),
}


def handler(request: httpx.Request) -> httpx.Response:
    host = request.url.host
    if host == "api.smartrecruiters.com":
        name = "smartrecruiters_detail.json" if request.url.path.rstrip("/").split("/")[-1].isdigit() else "smartrecruiters.json"
        return httpx.Response(200, text=(FIX / name).read_text(), headers={"content-type": "application/json"})
    if host in ROUTES:
        name, ctype = ROUTES[host]
        return httpx.Response(200, text=(FIX / name).read_text(), headers={"content-type": ctype})
    return httpx.Response(404, text="not found")



real_client = httpx.AsyncClient


def fake_client(*args, **kwargs):
    kwargs["transport"] = httpx.MockTransport(handler)
    return real_client(*args, **kwargs)


if __name__ == "__main__":
    from src import main as m

    m.httpx.AsyncClient = fake_client
    asyncio.run(m.main())
