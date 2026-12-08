"""Runs the whole Actor locally against the fixtures, with the network replaced by a mock."""

import json
import os
import subprocess
import sys
from pathlib import Path

FIX = Path(__file__).parent / "fixtures"

def run_actor(tmp_path: Path, actor_input: dict) -> tuple[list[dict], dict]:
    """Run the Actor in a fresh process (the SDK keeps global state) with the mocked network."""
    storage = tmp_path / "storage"
    (storage / "key_value_stores" / "default").mkdir(parents=True)
    (storage / "key_value_stores" / "default" / "INPUT.json").write_text(json.dumps(actor_input))
    env = dict(os.environ, APIFY_LOCAL_STORAGE_DIR=str(storage), CRAWLEE_STORAGE_DIR=str(storage),
               APIFY_PURGE_ON_START="false", CRAWLEE_PURGE_ON_START="false")
    root = Path(__file__).parent.parent
    proc = subprocess.run([sys.executable, "-m", "tests.mocked_run"], cwd=root, env=env, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr[-3000:]
    items = [json.loads(f.read_text()) for f in sorted((storage / "datasets" / "default").glob("0*.json"))]
    output = json.loads((storage / "key_value_stores" / "default" / "OUTPUT").read_text())
    return items, output


def test_full_run(tmp_path):
    items, output = run_actor(tmp_path, {
        "companies": [
            "https://boards.greenhouse.io/gitlab",
            "https://jobs.lever.co/leverdemo",
            "https://jobs.ashbyhq.com/ashby",
            "https://apply.workable.com/hirefellows/",
            "https://careers.smartrecruiters.com/smartrecruiters",
            "https://teamative.jobs.personio.de",
            "https://polestar.teamtailor.com",
            "https://unknown.example.org",
            "https://apply.workable.com/j/D598232CFB",
        ],
        "includeDescription": True,
    })
    assert len(items) == 14, output
    assert {i["platform"] for i in items} == set(["greenhouse", "lever", "ashby", "workable", "smartrecruiters", "personio", "teamtailor"])
    statuses = {c["input"]: c["status"] for c in output["companies"]}
    assert statuses["teamtailor:unknown.example.org"] == "failed"
    assert "skipped" in statuses.values()
    assert output["jobsSaved"] == 14


def test_filters_and_monitor(tmp_path):
    items, output = run_actor(tmp_path, {
        "companies": ["https://jobs.lever.co/leverdemo", "workable:hirefellows"],
        "keywords": ["manager", "developer"],
        "includeDescription": False,
        "onlyNewJobs": True,
        "monitorName": "test",
    })
    titles = sorted(i["title"] for i in items)
    assert titles == ["Customer Success Manager", "Full Stack Developer - Lovable & Supabase"]
    assert all(i["descriptionText"] is None for i in items)
    assert all(i["isNew"] is True for i in items)


SCHEMA_INPUT = {"companies": ["https://boards.greenhouse.io/gitlab", "https://jobs.lever.co/leverdemo", "https://jobs.ashbyhq.com/ashby", "https://apply.workable.com/hirefellows/", "https://careers.smartrecruiters.com/smartrecruiters", "https://teamative.jobs.personio.de", "https://polestar.teamtailor.com"], "includeDescription": True}


def test_items_match_declared_schema(tmp_path):
    import jsonschema
    schema = json.loads((Path(__file__).parent.parent / ".actor" / "dataset_schema.json").read_text())["fields"]
    items, _ = run_actor(tmp_path, SCHEMA_INPUT)
    assert items
    for item in items:
        jsonschema.validate(item, schema)
