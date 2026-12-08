from pathlib import Path

import pytest

from src import platforms as P
from src.main import matches
from src.utils import html_to_text, scrub_contacts, to_iso

FIX = Path(__file__).parent / "fixtures"


def read(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "entry,platform,slug,host",
    [
        ("https://boards.greenhouse.io/gitlab", "greenhouse", "gitlab", None),
        ("https://job-boards.greenhouse.io/gitlab/jobs/8771512002", "greenhouse", "gitlab", None),
        ("https://jobs.lever.co/leverdemo/ad208490", "lever", "leverdemo", None),
        ("https://jobs.eu.lever.co/acme", "lever", "acme", "eu"),
        ("https://jobs.ashbyhq.com/Ashby", "ashby", "Ashby", None),
        ("https://apply.workable.com/hirefellows/", "workable", "hirefellows", None),
        ("hirefellows.workable.com", "workable", "hirefellows", None),
        ("https://careers.smartrecruiters.com/BoschGroup", "smartrecruiters", "BoschGroup", None),
        ("https://teamative.jobs.personio.de/job/2894524", "personio", "teamative", "de"),
        ("https://acme.jobs.personio.com", "personio", "acme", "com"),
        ("https://polestar.teamtailor.com/jobs", "teamtailor", "polestar", None),
        ("https://jobs.tibber.com", "teamtailor", "jobs.tibber.com", "jobs.tibber.com"),
        ("greenhouse:stripe", "greenhouse", "stripe", None),
        ("Personio:celonis", "personio", "celonis", None),
    ],
)
def test_detect(entry, platform, slug, host):
    b = P.detect(entry)
    assert (b.platform, b.slug, b.host) == (platform, slug, host)


@pytest.mark.parametrize("entry", ["", "https://apply.workable.com/j/D598232CFB", "foo:bar", "greenhouse:bad/slug"])
def test_detect_rejects(entry):
    with pytest.raises(P.DetectionError):
        P.detect(entry)


def test_feed_urls():
    assert P.feed_url(P.Board("lever", "acme", "eu"), include_description=True) == "https://api.eu.lever.co/v0/postings/acme?mode=json"
    assert P.feed_url(P.Board("personio", "x", "com"), include_description=True, language="it").endswith(".jobs.personio.com/xml?language=it")
    assert "content=true" in P.feed_url(P.Board("greenhouse", "x"), include_description=True)
    assert "content=true" not in P.feed_url(P.Board("greenhouse", "x"), include_description=False)
    assert P.feed_url(P.Board("teamtailor", "jobs.tibber.com", "jobs.tibber.com"), include_description=True) == "https://jobs.tibber.com/jobs.rss"


REQUIRED = {"platform", "company", "jobId", "title", "url", "postedAt"}


def check_common(jobs, n):
    assert len(jobs) == n
    for j in jobs:
        assert REQUIRED <= set(j)
        assert j["jobId"] and j["title"] and j["url"].startswith("https://")
        assert j["postedAt"] is None or j["postedAt"].endswith("Z")


def test_greenhouse():
    jobs = P.parse_greenhouse(P.Board("greenhouse", "gitlab"), read("greenhouse.json"))
    check_common(jobs, 2)
    assert jobs[0]["title"] == "Backend Engineer, GitLab Orbit"
    assert jobs[0]["companyName"] == "GitLab"
    assert jobs[0]["remote"] is True
    assert jobs[0]["postedAt"] == "2026-10-23T22:47:07Z"


def test_lever():
    jobs = P.parse_lever(P.Board("lever", "leverdemo"), read("lever.json"))
    check_common(jobs, 2)
    j = jobs[0]
    assert j["salaryMin"] == 85000 and j["salaryCurrency"] == "USD" and j["salaryPeriod"] == "year"
    assert j["workplaceType"] == "hybrid" and j["remote"] is False
    assert "Skill Set:" in j["descriptionText"] and "- 3+ years" in j["descriptionText"]
    assert jobs[1]["workplaceType"] == "onsite"


def test_ashby():
    jobs = P.parse_ashby(P.Board("ashby", "ashby"), read("ashby.json"))
    check_common(jobs, 2)
    j = jobs[0]
    assert j["remote"] is True and j["workplaceType"] == "remote"
    assert "Italy" in j["locations"]
    assert j["salaryMin"] == 150000 and j["salaryCurrency"] == "EUR"


def test_workable_scrubs_contacts():
    jobs = P.parse_workable(P.Board("workable", "hirefellows"), read("workable.json"))
    check_common(jobs, 2)
    assert jobs[0]["location"] == "Manama, Capital Governorate, Bahrain"
    assert jobs[1]["remote"] is True
    assert "hr@hirefellows.com" not in jobs[1]["descriptionText"]
    assert "[email removed]" in jobs[1]["descriptionText"]


def test_smartrecruiters():
    board = P.Board("smartrecruiters", "smartrecruiters")
    jobs, total = P.parse_smartrecruiters_page(board, read("smartrecruiters.json"))
    check_common(jobs, 2)
    assert total == 2
    assert jobs[0]["remote"] is True and jobs[1]["workplaceType"] == "hybrid"
    assert "creator" not in jobs[0] and "Jane Recruiter" not in str(jobs[0])
    detailed = P.apply_smartrecruiters_detail(jobs[0], read("smartrecruiters_detail.json"))
    assert detailed["url"].startswith("https://jobs.smartrecruiters.com/SmartRecruiters/744000164793960")
    assert "jane.doe@example.com" not in detailed["descriptionText"]
    assert "+48 123 456 789" not in detailed["descriptionText"]
    assert "Qualifications" in detailed["descriptionText"]


def test_personio():
    jobs = P.parse_personio(P.Board("personio", "teamative", "de"), read("personio.xml"))
    check_common(jobs, 2)
    assert jobs[1]["title"] == "HR Specialist People & Culture"
    assert jobs[1]["salaryMin"] == 48000 and jobs[1]["salaryCurrency"] == "EUR" and jobs[1]["salaryPeriod"] == "year"
    assert jobs[0]["location"] == "DE - Stuttgart"


def test_teamtailor():
    jobs = P.parse_teamtailor(P.Board("teamtailor", "polestar"), read("teamtailor.rss"))
    check_common(jobs, 2)
    j = jobs[0]
    assert j["jobId"] == "8831550"
    assert j["companyName"] == "Polestar"
    assert j["location"] == "Seoul, South Korea" and j["country"] == "South Korea"
    assert j["department"] == "Global Sales" and j["workplaceType"] == "hybrid"


def test_filters():
    job = {"title": "Senior Python Developer", "location": "Milan, Italy", "country": "IT", "locations": [], "remote": False}
    assert matches(job, ["python"], [], [], False)
    assert not matches(job, ["java"], [], [], False)
    assert not matches(job, [], ["senior"], [], False)
    assert matches(job, [], [], ["italy"], False)
    assert not matches(job, [], [], ["germany"], False)
    assert not matches(job, [], [], [], True)


def test_utils():
    assert html_to_text("<p>a&amp;b</p><ul><li>x</li></ul>") == "a&b\n\n- x"
    assert html_to_text("&lt;p&gt;double&lt;/p&gt;") == "double"
    assert scrub_contacts("Salary 48000 - 58000 EUR, 2024-2026") == "Salary 48000 - 58000 EUR, 2024-2026"
    assert to_iso(1788199939703).startswith("2026-")
    assert to_iso("Wed, 02 Dec 2026 15:21:18 +0100") == "2026-12-02T14:21:18Z"
    assert to_iso("2026-09-22") == "2026-09-22T00:00:00Z"
