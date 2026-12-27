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

def test_only_india_intern_roles_and_honest_failure(monkeypatch):
    import agent
    job = lambda title, place: {"title": title, "location": {"name": place}, "absolute_url": "https://j.example/1", "updated_at": "2026-12-01"}
    class R:
        def raise_for_status(self): pass
        def json(self):
            return {"jobs": [job("Software Engineer Intern", "Bengaluru, India"), job("Software Intern", "Dublin"),
                             job("Internal Auditor", "Pune"), job("Senior Engineer", "Pune")]}
    monkeypatch.setattr(agent, "GREENHOUSE", ["acme"])
    monkeypatch.setattr(agent, "LEVER", [])
    monkeypatch.setattr(agent.requests, "get", lambda *a, **k: R())
    assert [i["title"] for i in agent.internships({})["internships"]] == ["Software Engineer Intern"]
    def down(*a, **k): raise OSError("down")
    monkeypatch.setattr(agent.requests, "get", down)
    assert agent.internships({})["internships"] is None

def test_only_publisher_domains():
    from agent import on_domain
    assert on_domain("https://www.bbc.com/news/x", ("bbc.com",))
    assert not on_domain("https://bbc.com.evil.example/x", ("bbc.com",))

def test_fields():
    from agent import category
    titles = ["Data Science Intern", "Talent Acquisition Intern", "Content - Intern", "Software Engineer Intern", "Intern"]
    assert [category(t) for t in titles] == ["Data & AI", "HR", "Marketing & Content", "Tech", "Other"]

def test_posted_normalizes_job_board_timestamps():
    from agent import posted
    assert posted("2026-12-01T14:30:00Z") == "2026-12-01"
    assert posted("1796133600000") == "2026-12-01"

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

def test_is_new_only_marks_today_or_yesterday(monkeypatch):
    import agent
    monkeypatch.setattr(agent.time, "time", lambda: 1796133600)
    today = "2026-12-01"
    yesterday = "2026-11-30"
    assert agent.is_new(today)
    assert agent.is_new(yesterday)
    assert not agent.is_new("2026-11-29")
    assert not agent.is_new("")
