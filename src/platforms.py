"""Applicant tracking systems: detection, feed URLs and parsers into one job schema.

Every parser is a pure function (raw feed in, list of jobs out) so it can be tested
without network access. Only public, unauthenticated endpoints that the vendors
provide for publishing jobs are used.
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from urllib.parse import urlparse

from .utils import clean, html_to_text, scrub_contacts, to_iso

PLATFORMS = ("greenhouse", "lever", "ashby", "workable", "smartrecruiters", "personio", "teamtailor")


@dataclass(frozen=True)
class Board:
    """One company board on one platform."""

    platform: str
    slug: str
    host: str | None = None  # Teamtailor custom domain, Lever EU region, Personio TLD

    @property
    def key(self) -> str:
        return f"{self.platform}:{self.slug}"


class DetectionError(ValueError):
    pass


_SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def detect(entry: str) -> Board:
    """Work out the platform and company slug from a URL or a 'platform:slug' string."""
    raw = (entry or "").strip()
    if not raw:
        raise DetectionError("Empty entry")

    m = re.match(r"^([a-z]+):([^/\s]+)$", raw, re.I)
    if m and m.group(1).lower() in PLATFORMS:
        platform, slug = m.group(1).lower(), m.group(2)
        if not _SLUG.match(slug):
            raise DetectionError(f"Invalid company name: {slug}")
        return Board(platform, slug)

    url = raw if "://" in raw else "https://" + raw
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    parts = [p for p in parsed.path.split("/") if p]

    def first_part() -> str:
        if not parts:
            raise DetectionError(f"No company name in URL: {raw}")
        return parts[0]

    if host in ("boards.greenhouse.io", "job-boards.greenhouse.io", "job-boards.eu.greenhouse.io", "boards.eu.greenhouse.io"):
        return Board("greenhouse", first_part())
    if host == "boards-api.greenhouse.io":
        # boards-api.greenhouse.io/v1/boards/{slug}/jobs
        if "boards" in parts and parts.index("boards") + 1 < len(parts):
            return Board("greenhouse", parts[parts.index("boards") + 1])
        raise DetectionError(f"No company name in URL: {raw}")
    if host in ("jobs.lever.co", "jobs.eu.lever.co"):
        return Board("lever", first_part(), "eu" if ".eu." in host else None)
    if host in ("api.lever.co", "api.eu.lever.co") and len(parts) >= 3:
        return Board("lever", parts[2], "eu" if ".eu." in host else None)
    if host == "jobs.ashbyhq.com":
        return Board("ashby", first_part())
    if host == "apply.workable.com":
        if parts and parts[0] == "j":
            raise DetectionError(f"Workable job links do not name the company; use the careers page URL: {raw}")
        return Board("workable", first_part())
    if host.endswith(".workable.com") and host.count(".") == 2 and not host.startswith(("www.", "apply.", "jobs.")):
        return Board("workable", host.split(".")[0])
    if host in ("careers.smartrecruiters.com", "jobs.smartrecruiters.com"):
        return Board("smartrecruiters", first_part())
    m = re.match(r"^([a-z0-9-]+)\.jobs\.personio\.(de|com)$", host)
    if m:
        return Board("personio", m.group(1), m.group(2))
    m = re.match(r"^([a-z0-9-]+)\.teamtailor\.com$", host)
    if m and m.group(1) not in ("www", "app", "partner", "career"):
        return Board("teamtailor", m.group(1))
    if host and "." in host:
        # A custom careers domain: Teamtailor serves /jobs.rss on custom domains too.
        return Board("teamtailor", host, host)
    raise DetectionError(f"Could not recognise a supported careers page: {raw}")


def feed_url(board: Board, *, include_description: bool, language: str = "en") -> str:
    s = board.slug
    if board.platform == "greenhouse":
        return f"https://boards-api.greenhouse.io/v1/boards/{s}/jobs" + ("?content=true" if include_description else "")
    if board.platform == "lever":
        base = "https://api.eu.lever.co" if board.host == "eu" else "https://api.lever.co"
        return f"{base}/v0/postings/{s}?mode=json"
    if board.platform == "ashby":
        return f"https://api.ashbyhq.com/posting-api/job-board/{s}?includeCompensation=true"
    if board.platform == "workable":
        return f"https://apply.workable.com/api/v1/widget/accounts/{s}" + ("?details=true" if include_description else "")
    if board.platform == "smartrecruiters":
        return f"https://api.smartrecruiters.com/v1/companies/{s}/postings?limit=100&offset={{offset}}"
    if board.platform == "personio":
        return f"https://{s}.jobs.personio.{board.host or 'de'}/xml?language={language}"
    if board.platform == "teamtailor":
        host = board.host or f"{s}.teamtailor.com"
        return f"https://{host}/jobs.rss"
    raise DetectionError(f"Unsupported platform {board.platform}")


def smartrecruiters_detail_url(board: Board, posting_id: str) -> str:
    return f"https://api.smartrecruiters.com/v1/companies/{board.slug}/postings/{posting_id}"


# ---------------------------------------------------------------------------
# Normalised job record
# ---------------------------------------------------------------------------

def _job(board: Board, **fields: object) -> dict:
    record = {
        "platform": board.platform,
        "company": board.slug,
        "companyName": None,
        "jobId": None,
        "title": None,
        "department": None,
        "team": None,
        "location": None,
        "locations": [],
        "country": None,
        "remote": None,
        "workplaceType": None,
        "employmentType": None,
        "seniority": None,
        "salaryMin": None,
        "salaryMax": None,
        "salaryCurrency": None,
        "salaryPeriod": None,
        "postedAt": None,
        "url": None,
        "applyUrl": None,
        "descriptionText": None,
    }
    record.update(fields)
    if not record["companyName"]:
        record["companyName"] = board.slug if board.platform != "teamtailor" or not board.host else board.host
    record["jobId"] = clean(record["jobId"])
    record["descriptionText"] = scrub_contacts(record["descriptionText"])
    record["locations"] = [loc for loc in dict.fromkeys(record["locations"] or []) if loc]
    if not record["location"] and record["locations"]:
        record["location"] = record["locations"][0]
    return record


def _workplace(value: object) -> tuple[bool | None, str | None]:
    text = (clean(value) or "").lower().replace("-", "").replace("_", "")
    if not text:
        return None, None
    if "remote" in text:
        return True, "remote"
    if "hybrid" in text:
        return False, "hybrid"
    if text in ("onsite", "office", "inoffice", "notremote", "none"):
        return False, "onsite"
    return None, None


# ---------------------------------------------------------------------------
# Parsers
# ---------------------------------------------------------------------------

def parse_greenhouse(board: Board, raw: str) -> list[dict]:
    data = json.loads(raw)
    jobs = []
    for j in data.get("jobs", []):
        location = clean((j.get("location") or {}).get("name"))
        departments = [clean(d.get("name")) for d in j.get("departments") or [] if d.get("name")]
        offices = [clean(o.get("name")) for o in j.get("offices") or [] if o.get("name")]
        remote, workplace = _workplace(location) if location and "remote" in location.lower() else (None, None)
        jobs.append(_job(
            board,
            companyName=clean(j.get("company_name")),
            jobId=j.get("id"),
            title=clean(j.get("title")),
            department=departments[0] if departments else None,
            location=location,
            locations=[location] + offices if location else offices,
            remote=remote,
            workplaceType=workplace,
            postedAt=to_iso(j.get("first_published") or j.get("updated_at")),
            url=clean(j.get("absolute_url")),
            applyUrl=clean(j.get("absolute_url")),
            descriptionText=html_to_text(j.get("content")),
        ))
    return jobs


_LEVER_PERIODS = {"per-year-salary": "year", "per-month-salary": "month", "per-hour-wage": "hour", "per-week-salary": "week", "per-day-wage": "day"}


def parse_lever(board: Board, raw: str) -> list[dict]:
    data = json.loads(raw)
    if isinstance(data, dict) and data.get("ok") is False:
        raise ValueError(data.get("error") or "Lever returned an error")
    jobs = []
    for j in data:
        cat = j.get("categories") or {}
        remote, workplace = _workplace(j.get("workplaceType"))
        salary = j.get("salaryRange") or {}
        parts = [j.get("descriptionPlain")]
        for lst in j.get("lists") or []:
            items = html_to_text(lst.get("content"))
            parts.append(f"{lst.get('text', '').strip()}\n{items}" if items else lst.get("text"))
        parts.append(j.get("additionalPlain"))
        description = "\n\n".join(p.strip() for p in parts if p and p.strip()) or None
        jobs.append(_job(
            board,
            jobId=j.get("id"),
            title=clean(j.get("text")),
            department=clean(cat.get("department")),
            team=clean(cat.get("team")),
            location=clean(cat.get("location")),
            locations=cat.get("allLocations") or [cat.get("location")],
            country=clean(j.get("country")),
            remote=remote,
            workplaceType=workplace,
            employmentType=clean(cat.get("commitment")),
            salaryMin=salary.get("min"),
            salaryMax=salary.get("max"),
            salaryCurrency=clean(salary.get("currency")),
            salaryPeriod=_LEVER_PERIODS.get(salary.get("interval"), clean(salary.get("interval"))),
            postedAt=to_iso(j.get("createdAt")),
            url=clean(j.get("hostedUrl")),
            applyUrl=clean(j.get("applyUrl")),
            descriptionText=description,
        ))
    return jobs


def parse_ashby(board: Board, raw: str) -> list[dict]:
    data = json.loads(raw)
    jobs = []
    for j in data.get("jobs", []):
        if j.get("isListed") is False:
            continue
        remote, workplace = _workplace(j.get("workplaceType"))
        if remote is None and j.get("isRemote") is not None:
            remote = bool(j.get("isRemote"))
        locations = [j.get("location")] + [s.get("location") for s in j.get("secondaryLocations") or []]
        country = ((j.get("address") or {}).get("postalAddress") or {}).get("addressCountry")
        comp = j.get("compensation") or {}
        smin = smax = currency = period = None
        for tier in comp.get("compensationTiers") or []:
            for c in tier.get("components") or []:
                if c.get("compensationType") == "Salary" and c.get("minValue") is not None:
                    smin, smax, currency = c.get("minValue"), c.get("maxValue"), c.get("currencyCode")
                    period = {"1 YEAR": "year", "1 MONTH": "month", "1 HOUR": "hour"}.get(c.get("interval"), clean(c.get("interval")))
                    break
            if smin is not None:
                break
        jobs.append(_job(
            board,
            jobId=j.get("id"),
            title=clean(j.get("title")),
            department=clean(j.get("department")),
            team=clean(j.get("team")),
            location=clean(j.get("location")),
            locations=locations,
            country=clean(country),
            remote=remote,
            workplaceType=workplace,
            employmentType=clean(j.get("employmentType")),
            salaryMin=smin,
            salaryMax=smax,
            salaryCurrency=clean(currency),
            salaryPeriod=period,
            postedAt=to_iso(j.get("publishedAt")),
            url=clean(j.get("jobUrl")),
            applyUrl=clean(j.get("applyUrl")),
            descriptionText=clean(j.get("descriptionPlain")) or html_to_text(j.get("descriptionHtml")),
        ))
    return jobs


def parse_workable(board: Board, raw: str) -> list[dict]:
    data = json.loads(raw)
    company = clean(data.get("name"))
    jobs = []
    for j in data.get("jobs", []):
        locs = []
        for loc in j.get("locations") or []:
            locs.append(", ".join(p for p in (loc.get("city"), loc.get("region"), loc.get("country")) if p))
        if not locs:
            locs.append(", ".join(p for p in (j.get("city"), j.get("state"), j.get("country")) if p))
        remote = bool(j.get("telecommuting")) if j.get("telecommuting") is not None else None
        description = "\n\n".join(
            t for t in (html_to_text(j.get(k)) for k in ("description", "requirements", "benefits")) if t
        ) or None
        jobs.append(_job(
            board,
            companyName=company,
            jobId=j.get("shortcode"),
            title=clean(j.get("title")),
            department=clean(j.get("department")),
            locations=locs,
            country=clean(j.get("country")),
            remote=remote,
            workplaceType="remote" if remote else None,
            employmentType=clean(j.get("employment_type")),
            seniority=clean(j.get("experience")),
            postedAt=to_iso(j.get("published_on") or j.get("created_at")),
            url=clean(j.get("shortlink") or j.get("url")),
            applyUrl=clean(j.get("application_url")),
            descriptionText=description,
        ))
    return jobs


def parse_smartrecruiters_page(board: Board, raw: str) -> tuple[list[dict], int]:
    """Parse one page of postings. Returns jobs and totalFound."""
    data = json.loads(raw)
    jobs = []
    for j in data.get("content", []):
        loc = j.get("location") or {}
        if loc.get("remote"):
            remote, workplace = True, "remote"
        elif loc.get("hybrid"):
            remote, workplace = False, "hybrid"
        else:
            remote, workplace = None, None
        company = j.get("company") or {}
        identifier = clean(company.get("identifier")) or board.slug
        jobs.append(_job(
            board,
            companyName=clean(company.get("name")),
            jobId=j.get("id"),
            title=clean(j.get("name")),
            department=clean((j.get("department") or {}).get("label")),
            location=clean(loc.get("fullLocation")),
            locations=[loc.get("fullLocation")],
            country=clean((loc.get("country") or "").upper()),
            remote=remote,
            workplaceType=workplace,
            employmentType=clean((j.get("typeOfEmployment") or {}).get("label")),
            seniority=clean((j.get("experienceLevel") or {}).get("label")),
            postedAt=to_iso(j.get("releasedDate")),
            url=f"https://jobs.smartrecruiters.com/{identifier}/{j.get('id')}",
            applyUrl=f"https://jobs.smartrecruiters.com/{identifier}/{j.get('id')}",
        ))
    return jobs, int(data.get("totalFound") or 0)


def apply_smartrecruiters_detail(job: dict, raw: str) -> dict:
    data = json.loads(raw)
    sections = ((data.get("jobAd") or {}).get("sections") or {})
    parts = []
    for key in ("companyDescription", "jobDescription", "qualifications", "additionalInformation"):
        sec = sections.get(key) or {}
        text = html_to_text(sec.get("text"))
        if text:
            parts.append(f"{sec.get('title') or key}\n{text}")
    job = dict(job)
    job["descriptionText"] = scrub_contacts("\n\n".join(parts)) or None
    job["url"] = clean(data.get("postingUrl")) or job["url"]
    job["applyUrl"] = clean(data.get("applyUrl")) or job["applyUrl"]
    return job


def _text(el: ET.Element | None, tag: str) -> str | None:
    if el is None:
        return None
    found = el.find(tag)
    return clean(found.text) if found is not None else None


def parse_personio(board: Board, raw: str) -> list[dict]:
    root = ET.fromstring(raw.encode("utf-8") if isinstance(raw, str) else raw)
    host = f"{board.slug}.jobs.personio.{board.host or 'de'}"
    jobs = []
    for p in root.iter("position"):
        pid = _text(p, "id")
        parts = []
        descs = p.find("jobDescriptions")
        if descs is not None:
            for d in descs.findall("jobDescription"):
                name, value = _text(d, "name"), html_to_text(_text(d, "value"))
                if value:
                    parts.append(f"{name}\n{value}" if name else value)
        salary = p.find("salaryInformation")
        office = _text(p, "office")
        additional = [clean(o.text) for o in p.findall("additionalOffices/office")]
        url = _text(p, "applyUrl") or (f"https://{host}/job/{pid}" if pid else None)
        jobs.append(_job(
            board,
            companyName=_text(p, "subcompany"),
            jobId=pid,
            title=_text(p, "name"),
            department=_text(p, "department"),
            team=_text(p, "recruitingCategory"),
            location=office,
            locations=[office] + additional,
            employmentType=" / ".join(x for x in (_text(p, "employmentType"), _text(p, "schedule")) if x) or None,
            seniority=_text(p, "seniority"),
            salaryMin=_num(_text(salary, "min")),
            salaryMax=_num(_text(salary, "max")),
            salaryCurrency=_text(salary, "currencyCode"),
            salaryPeriod={"yearly": "year", "monthly": "month", "hourly": "hour"}.get(_text(salary, "type") or "", _text(salary, "type")),
            postedAt=to_iso(_text(p, "createdAt")),
            url=url,
            applyUrl=url,
            descriptionText="\n\n".join(parts) or None,
        ))
    return jobs


_TT = "{https://teamtailor.com/locations}"


def parse_teamtailor(board: Board, raw: str) -> list[dict]:
    root = ET.fromstring(raw.encode("utf-8") if isinstance(raw, str) else raw)
    channel = root.find("channel")
    if channel is None:
        raise ValueError("Not a Teamtailor RSS feed")
    jobs = []
    for item in channel.findall("item"):
        locs, countries = [], []
        for loc in item.findall(f"{_TT}locations/{_TT}location"):
            name = _text(loc, f"{_TT}name") or ", ".join(
                x for x in (_text(loc, f"{_TT}city"), _text(loc, f"{_TT}country")) if x
            )
            locs.append(name)
            countries.append(_text(loc, f"{_TT}country"))
        remote, workplace = _workplace(_text(item, "remoteStatus"))
        link = _text(item, "link")
        jobs.append(_job(
            board,
            companyName=_text(item, "company_name") or _text(channel, "title"),
            jobId=_teamtailor_id(link) or _text(item, "guid"),
            title=_text(item, "title"),
            department=_text(item, f"{_TT}department"),
            team=_text(item, f"{_TT}role"),
            locations=locs,
            country=next((c for c in countries if c), None),
            remote=remote,
            workplaceType=workplace,
            postedAt=to_iso(_text(item, "pubDate")),
            url=link,
            applyUrl=f"{link}/applications/new" if link else None,
            descriptionText=html_to_text(_text(item, "description")),
        ))
    return jobs


def _teamtailor_id(link: str | None) -> str | None:
    if not link:
        return None
    m = re.search(r"/jobs/(\d+)", link)
    return m.group(1) if m else None


def _num(value: str | None) -> float | int | None:
    if value is None:
        return None
    try:
        f = float(value)
        return int(f) if f.is_integer() else f
    except ValueError:
        return None


PARSERS = {
    "greenhouse": parse_greenhouse,
    "lever": parse_lever,
    "ashby": parse_ashby,
    "workable": parse_workable,
    "personio": parse_personio,
    "teamtailor": parse_teamtailor,
}
