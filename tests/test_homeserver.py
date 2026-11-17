"""The poller end to end, with Instagram, Claude and GitHub replaced by fakes."""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

pytest.importorskip("instagrapi")

from fastapi.testclient import TestClient

from radar_ig import poller as poller_mod
from radar_ig.admin import create_app
from radar_ig.config import Config
from radar_ig.extract import ExtractedJob, Extraction
from radar_ig.ig import StoryItem, unwrap_link
from radar_ig.poller import Poller
from radar_ig.publish import Publisher
from radar_ig.store import Store


class FakeIG:
    def __init__(self, cfg, stories):
        self.cfg, self._stories = cfg, stories

    def login(self):
        pass

    def stories(self):
        return self._stories

    def download(self, story):
        path = self.cfg.media_dir / f"{story.pk}.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"\xff\xd8fake")
        return StoryItem(pk=str(story.pk), taken_at=int(story.taken_at.timestamp()), media_type=1,
                         links=["https://jobs.lever.co/acme/11111111-1111-1111-1111-111111111111"], media=[path])


@pytest.fixture
def setup(tmp_path, monkeypatch):
    cfg = Config(var_dir=tmp_path, github_token="", github_repo="", ntfy_topic="")
    store = Store(cfg.db_path)
    publisher = Publisher(cfg, store)
    publisher._jobs = [{"id": "built1", "company": "Stripe", "title": "Software Engineer Intern",
                        "terms": [], "sources": [["simplify", "https://stripe.com/x"]]}]
    publisher._jobs_at = float("inf")

    extraction = Extraction(is_job_post=True, notes="two roles", jobs=[
        ExtractedJob(company="Acme", title="SWE Intern", type="internship", locations=["NYC"],
                     terms=["Summer 2027"], url="", deadline="", confidence=0.9),
        ExtractedJob(company="Stripe", title="Software Engineering Internship", type="internship",
                     locations=[], terms=[], url="", deadline="", confidence=0.5),
        ExtractedJob(company="Ad", title="Buy our course", type="other", locations=[], terms=[],
                     url="", deadline="", confidence=0.9),
    ])
    monkeypatch.setattr(poller_mod, "extract", lambda *a, **k: extraction)

    p = Poller(cfg, store, publisher)
    story = SimpleNamespace(pk=42, taken_at=datetime.now(timezone.utc))
    p.ig = FakeIG(cfg, [story])
    published = []
    monkeypatch.setattr(p, "publish", lambda jobs: published.append(jobs))
    return p, store, publisher, published


def test_poll_extracts_and_publishes(setup):
    p, store, publisher, published = setup
    assert p.poll_once() == 1
    jobs = {j["id"]: j for j in store.jobs_for("42")}
    assert set(jobs) == {"42-0", "42-1"}  # the ad was dropped
    assert jobs["42-0"]["status"] == "published"
    assert jobs["42-1"]["status"] == "pending"  # low confidence waits for review
    assert jobs["42-1"]["match_id"] == "built1"
    assert [j["id"] for j in published[0]] == ["42-0"]

    feed = publisher.feed()
    assert [j["source_id"] for j in feed["jobs"]] == ["42-0"]
    assert feed["jobs"][0]["url"].startswith("https://www.google.com/search")

    # Seen stories are skipped next time.
    assert p.poll_once() == 0


def test_admin_approve(setup):
    p, store, publisher, _ = setup
    p.poll_once()
    client = TestClient(create_app(p))
    assert "Software Engineering Internship" in client.get("/").text
    r = client.post("/jobs/42-1", data={"company": "Stripe", "title": "SWE Intern", "url": "https://s.com/a",
                                        "locations": "SF; NYC", "type": "internship", "status": "published"},
                    follow_redirects=False)
    assert r.status_code == 303
    j = store.job("42-1")
    assert j["status"] == "published" and j["locations"] == ["SF", "NYC"]
    assert len(publisher.feed()["jobs"]) == 2
    assert client.get("/media/42.jpg").status_code == 200
    assert client.get("/media/..%2Fradar.sqlite3").status_code == 404


def test_unwrap_link():
    assert unwrap_link("https://l.instagram.com/?u=https%3A%2F%2Fx.com%2Fjob&e=1") == "https://x.com/job"
    assert unwrap_link("https://x.com/a") == "https://x.com/a"
