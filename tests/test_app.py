import time
from types import SimpleNamespace
import app

def client(monkeypatch):
    monkeypatch.setattr(app, "mailer", lambda **d: "ok")
    app.cache.update(top=[{"title": "<script>x</script>", "link": "https://a.example", "summary": "s", "source": "X"}],
                     at=time.time(), refreshed_at=time.time())
    app.hits.clear()
    return app.app.test_client()

def test_pages_and_escaping(monkeypatch):
    c = client(monkeypatch)
    home = c.get("/")
    assert b"<script>x" not in home.data
    assert b"fonts.googleapis.com" not in home.data
    assert b"cdnjs.cloudflare.com" not in home.data
    assert b'class="book-scene"' in home.data
    assert b"page-in" in home.data
    assert b"requestAnimationFrame" in home.data
    assert b"mouse-bubble" in home.data
    assert b"pointer:fine" in home.data
    assert "https://cdnjs.cloudflare.com" not in home.headers["Content-Security-Policy"]
    assert [c.get(p).status_code for p in ("/health", "/privacy", "/api/top", "/nope")] == [200, 200, 200, 404]

def test_signup_validation_and_rate_limit(monkeypatch):
    c = client(monkeypatch)
    assert c.post("/subscribe", data={"email": "=bad"}).status_code == 400
    codes = [c.post("/subscribe", data={"email": "a@b.com"}).status_code for _ in range(6)]
    assert codes == [200] * 5 + [429]

def test_empty_field_does_not_show_openings_from_other_fields(monkeypatch):
    c = client(monkeypatch)
    app.cache["internships"] = [
        {"title": "Recent Tech role", "link": "https://jobs.example/1", "source": "Acme",
         "summary": "Bengaluru", "domain": "Tech"},
        {"title": "Older Data role", "link": "https://jobs.example/2", "source": "Acme",
         "summary": "Pune", "domain": "Data & AI"},
    ]

    response = c.get("/internships?domain=Design")
    assert b"No verified internship in this field" in response.data
    assert b"Recent Tech role" not in response.data
    assert b"Older Data role" not in response.data

def test_refresh_does_not_keep_stale_openings_on_feed_failure_or_empty_result(monkeypatch):
    client(monkeypatch)
    old_jobs = [{"title": "Still listed", "domain": "Tech"}]
    app.cache["internships"] = old_jobs

    for feed_result, expected in ((None, None), ([], [])):
        monkeypatch.setattr(app, "graph", SimpleNamespace(invoke=lambda _: {
            "top": [{"title": "Latest story"}], "internships": feed_result
        }))
        assert app.lock.acquire(blocking=False)
        app.refresh()
        assert app.cache["internships"] == expected

def test_cold_news_requests_do_not_wait_for_background_refresh(monkeypatch):
    class Lock:
        def __init__(self):
            self.calls = []
            self.held = False

        def acquire(self, *args, **kwargs):
            self.calls.append((args, kwargs))
            if self.held:
                return False
            self.held = True
            return True

        def locked(self):
            return self.held

    class Thread:
        def __init__(self, target, daemon):
            self.target = target
            self.daemon = daemon
            self.started = False

        def start(self):
            self.started = True

        def join(self, timeout=None):
            raise AssertionError("request waited for the background refresh")

    lock = Lock()
    threads = []

    def make_thread(*args, **kwargs):
        thread = Thread(*args, **kwargs)
        threads.append(thread)
        return thread

    monkeypatch.setattr(app, "lock", lock)
    monkeypatch.setattr(app.threading, "Thread", make_thread)
    for key, value in {"top": [], "internships": None, "at": 0, "tried": 0, "refreshed_at": 0}.items():
        monkeypatch.setitem(app.cache, key, value)

    client = app.app.test_client()
    assert client.get("/").status_code == 200
    assert client.get("/internships").status_code == 200

    assert len(threads) == 1
    assert threads[0].started
    assert lock.calls == [((), {"blocking": False})]

def test_new_pages_render_and_filter_internships(monkeypatch):
    c = client(monkeypatch)
    app.cache["internships"] = [
        {"title": "Tech intern", "link": "https://jobs.example/1", "source": "Acme",
         "summary": "Bengaluru", "domain": "Tech"},
        {"title": "Design intern", "link": "https://jobs.example/2", "source": "Beta",
         "summary": "Pune", "domain": "Design"},
    ]

    assert c.get("/subscribe").status_code == 200
    response = c.get("/internships?domain=Design")
    assert response.status_code == 200
    assert b"Design intern" in response.data
    assert b"Tech intern" not in response.data

def test_homepage_reports_job_board_outage(monkeypatch):
    c = client(monkeypatch)
    app.cache["internships"] = None
    assert b"job boards couldn" in c.get("/").data

def test_homepage_reports_and_polls_initial_refresh(monkeypatch):
    c = client(monkeypatch)
    app.cache.update(top=[], internships=None, at=0, refreshed_at=0, tried=time.time())
    monkeypatch.setattr(app, "news", lambda: app.cache)
    monkeypatch.setattr(app, "lock", SimpleNamespace(locked=lambda: True))

    response = c.get("/")

    assert response.status_code == 200
    assert b"Fetching the latest stories from publishers" in response.data
    assert b"Checking company career boards" in response.data
    assert b"couldn\xe2\x80\x99t be loaded" not in response.data
    assert b"fetch('/api/top'" in response.data

def test_homepage_defers_story_photos_until_near_viewport(monkeypatch):
    c = client(monkeypatch)
    app.cache["top"] = [{
        "title": "Story with photo", "link": "https://publisher.example/story",
        "summary": "Summary", "source": "Publisher", "image": "https://images.example/story.jpg",
    }]

    response = c.get("/")

    assert response.status_code == 200
    assert b'data-src="https://images.example/story.jpg"' in response.data
    assert b'rootMargin:\'300px 0px\'' in response.data

def test_mailer_logs_unexpected_reply_and_redacts_signup_details(monkeypatch, capsys):
    class Response:
        status_code = 200
        text = "<html><body>Cannot send to person@example.com; key test-secret</body></html>"

        def raise_for_status(self):
            pass

    monkeypatch.setenv("MAILER_SECRET", "test-secret")
    monkeypatch.setenv("MAILER_URL", "https://mailer.example/exec")
    monkeypatch.setattr(app.requests, "post", lambda *args, **kwargs: Response())

    assert app.mailer(action="subscribe", email="person@example.com") == \
        "<html><body>Cannot send to person@example.com; key test-secret</body></html>"
    output = capsys.readouterr().out
    assert "Cannot send to [redacted]; key [redacted]" in output
    assert "person@example.com" not in output
    assert "test-secret" not in output

def test_mailer_logs_body_before_handling_http_error(monkeypatch, capsys):
    class Response:
        status_code = 503
        text = "Apps Script quota exceeded"

        def raise_for_status(self):
            raise app.requests.HTTPError("service unavailable")

    monkeypatch.setenv("MAILER_SECRET", "test-secret")
    monkeypatch.setenv("MAILER_URL", "https://mailer.example/exec")
    monkeypatch.setattr(app.requests, "post", lambda *args, **kwargs: Response())

    assert app.mailer(action="subscribe", email="person@example.com") == "error"
    output = capsys.readouterr().out
    assert "mailer replied (HTTP 503): Apps Script quota exceeded" in output
    assert "mailer failed: HTTPError" in output

def test_api_prefixes_new_internship_summary(monkeypatch):
    c = client(monkeypatch)
    app.cache.update(internships=[
        {"title": "New role", "summary": "Bengaluru", "new": True},
        {"title": "Older role", "summary": "Pune", "new": False},
    ], at=time.time())

    response = c.get("/api/top")
    jobs = response.get_json()["internships"]
    assert jobs[0]["summary"] == "NEW · Bengaluru"
    assert jobs[1]["summary"] == "Pune"


def test_news_api_schedules_stale_refresh_without_blocking(monkeypatch):
    c = client(monkeypatch)
    calls = []
    workers = []
    fresh = [{"title": "Fresh internship", "summary": "Bengaluru", "new": True}]
    monkeypatch.setattr(app, "graph", SimpleNamespace(invoke=lambda _: calls.append(True) or {
        "top": [{"title": "Fresh story"}], "internships": fresh
    }))
    app.cache.update(refreshed_at=0, tried=0)

    class Thread:
        def __init__(self, target, daemon):
            self.target = target
            self.daemon = daemon
            workers.append(self)

        def start(self):
            pass

    monkeypatch.setattr(app.threading, "Thread", Thread)
    response = c.get("/api/top")

    assert response.status_code == 503
    assert response.headers["Retry-After"] == "5"
    assert calls == []
    assert len(workers) == 1
    workers[0].target()
    updated = c.get("/api/top")
    assert updated.status_code == 200
    assert updated.get_json()["internships"] == [dict(fresh[0], summary="NEW · Bengaluru")]
    assert calls == [True]
    assert app.cache["refreshed_at"] > 0


def test_internship_page_limits_results_to_twelve(monkeypatch):
    c = client(monkeypatch)
    app.cache["internships"] = [
        {"title": f"Internship {i}", "link": f"https://jobs.example/{i}", "source": "Acme",
         "summary": "Bengaluru", "domain": "Tech"}
        for i in range(15)
    ]

    response = c.get("/internships")

    assert response.status_code == 200
    assert b"Internship 11" in response.data
    assert b"Internship 12" not in response.data
