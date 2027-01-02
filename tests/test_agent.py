import time
from agent import rank

def art(title, source, pos=0):
    return {"title": title, "source": source, "link": "https://x/" + title, "pos": pos, "ts": time.time() - 3600}

def test_filters_junk_and_boosts_topics(monkeypatch):
    import agent
    monkeypatch.setattr(agent, "link_works", lambda url: True)
    top = rank({"articles": [art("Best laptop deals today", "A"), art("A quiet gadget update", "B"),
                             art("New AI chip announced", "C", pos=5)]})["top"]
    assert [a["title"] for a in top] == ["New AI chip announced", "A quiet gadget update"]

def test_rank_checks_candidate_links_concurrently_and_keeps_stories_distinct(monkeypatch):
    import agent
    from threading import Lock

    active, maximum = 0, 0
    guard = Lock()

    def link_works(url):
        nonlocal active, maximum
        with guard:
            active += 1
            maximum = max(maximum, active)
        time.sleep(.02)
        with guard:
            active -= 1
        return True

    monkeypatch.setattr(agent, "link_works", link_works)
    top = rank({"articles": [
        art("AI startup announces new model", "A"),
        art("AI startup announces new model today", "B"),
        art("New chip manufacturing expands", "C"),
        art("Security researchers disclose breach", "D"),
    ]})["top"]

    assert maximum > 1
    assert len(top) == 3
    assert len([article for article in top if article["title"].startswith("AI startup announces new model")]) == 1

def test_only_india_intern_roles_and_honest_failure(monkeypatch):
    import agent
    from datetime import datetime, timedelta, timezone
    now = datetime.now(timezone.utc)
    recent = now.isoformat()
    old = (now - timedelta(days=8)).isoformat()
    job = lambda title, place, date=recent, updated=recent, link="https://careers.acme.com/jobs/1": {
        "title": title, "location": {"name": place},
        "absolute_url": link,
        "first_published": date, "updated_at": updated,
    }
    class R:
        def __init__(self, url):
            self.url = url
            self.status_code = 404 if url.endswith("/dead") else 200

        def __enter__(self): return self
        def __exit__(self, *args): pass
        def raise_for_status(self): pass
        def json(self):
            return {"jobs": [job("Software Engineer Intern", "Bengaluru, India"),
                             job("Software Intern", "Dublin"), job("Internal Auditor", "Pune"),
                             job("Senior Engineer", "Pune"), job("Finance Intern", "Mumbai", old, old),
                             job("Design Intern", "Pune", link="https://careers.acme.com/jobs/dead")]}
    monkeypatch.setattr(agent, "GREENHOUSE", ["acme"])
    monkeypatch.setattr(agent, "LEVER", [])
    monkeypatch.setattr(agent, "ASHBY", [])
    monkeypatch.setattr(agent.requests, "get", lambda url, *a, **k: R(url))
    assert [i["title"] for i in agent.internships({})["internships"]] == ["Software Engineer Intern"]
    def down(*a, **k): raise OSError("down")
    monkeypatch.setattr(agent.requests, "get", down)
    assert agent.internships({})["internships"] is None

def test_only_publisher_domains():
    from agent import on_domain
    assert on_domain("https://www.bbc.com/news/x", ("bbc.com",))
    assert not on_domain("https://bbc.com.evil.example/x", ("bbc.com",))

def test_verge_story_images_are_resized_without_changing_other_publishers():
    from urllib.parse import parse_qs, urlparse
    from agent import image
    original = "https://platform.theverge.com/wp-content/uploads/2027/story.jpg?quality=90&w=400"

    resized = image({"media_content": [{"url": original}]})

    assert parse_qs(urlparse(resized).query) == {"quality": ["90"], "w": ["1200"]}
    other = "https://images.example/story.jpg"
    assert image({"media_content": [{"url": other}]}) == other

def test_inc42_story_images_are_resized():
    from agent import image
    original = "https://inc42.com/cdn-cgi/image/quality=90/https://asset.inc42.com/2027/story.jpg"

    resized = image({"media_content": [{"url": original}]})

    assert resized == "https://inc42.com/cdn-cgi/image/width=1200,quality=75/https://asset.inc42.com/2027/story.jpg"

def test_fields():
    from agent import category
    titles = ["Data Science Intern", "Talent Acquisition Intern", "Content - Intern", "Software Engineer Intern",
              "Research Analyst Intern", "Clinical Research Intern", "Intern"]
    assert [category(t) for t in titles] == [
        "Data & AI", "HR", "Marketing & Content", "Tech", "Research",
        "Healthcare & Life Sciences", "Other",
    ]

def test_posted_normalizes_job_board_timestamps():
    from agent import posted
    assert posted("2026-12-01T14:30:00Z") == "2026-12-01"
    assert posted("1796133600000") == "2026-12-01"


def test_internship_freshness_is_seven_days_and_excludes_future(monkeypatch):
    import agent
    from datetime import datetime, timezone
    now = datetime(2026, 12, 1, 18, 0, tzinfo=timezone.utc).timestamp()
    monkeypatch.setattr(agent.time, "time", lambda: now)
    assert agent.is_recent("2026-11-24T18:00:00Z")
    assert not agent.is_recent("2026-11-24T17:59:59Z")
    assert not agent.is_recent("2026-12-01T18:00:01Z")


def test_ashby_only_includes_india_eligible_recent_roles(monkeypatch):
    import agent
    from datetime import datetime, timedelta, timezone
    now = datetime.now(timezone.utc)
    recent = now.isoformat()
    old = (now - timedelta(days=8)).isoformat()

    class Response:
        def raise_for_status(self): pass
        def json(self):
            return {"jobs": [
                {"title": "Finance Intern", "location": "Remote",
                 "address": {"postalAddress": {"addressCountry": "India"}},
                 "publishedAt": recent, "jobUrl": "https://jobs.ashbyhq.com/sarvam/1"},
                {"title": "Design Intern", "location": "Remote",
                 "address": {"postalAddress": {"addressCountry": "USA"}},
                 "publishedAt": recent, "jobUrl": "https://jobs.ashbyhq.com/sarvam/2"},
                {"title": "Marketing Intern", "location": "Bengaluru",
                 "publishedAt": old, "jobUrl": "https://jobs.ashbyhq.com/sarvam/3"},
            ]}

    monkeypatch.setattr(agent, "GREENHOUSE", [])
    monkeypatch.setattr(agent, "LEVER", [])
    monkeypatch.setattr(agent, "ASHBY", ["sarvam"])
    monkeypatch.setattr(agent.requests, "get", lambda *args, **kwargs: Response())
    monkeypatch.setattr(agent, "internship_link_works", lambda url: True)
    result = agent.internships({})["internships"]
    assert [job["title"] for job in result] == ["Finance Intern"]


def test_rank_fetches_open_graph_image_when_feed_has_none(monkeypatch):
    import agent
    monkeypatch.setattr(agent, "link_works", lambda url: True)

    class Response:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def raise_for_status(self):
            pass
        def iter_content(self, chunk_size):
            assert chunk_size == 16384
            yield b'<meta property="og:image" content="https://images.example/story.jpg">'

    monkeypatch.setattr(agent.requests, "get", lambda *args, **kwargs: Response())
    top = agent.rank({"articles": [art("New technology story", "A")]})["top"]
    assert top[0]["image"] == "https://images.example/story.jpg"
