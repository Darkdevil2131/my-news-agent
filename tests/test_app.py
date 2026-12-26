import time
import app

def client(monkeypatch):
    monkeypatch.setattr(app, "mailer", lambda **d: "ok")
    app.cache.update(top=[{"title": "<script>x</script>", "link": "https://a.example", "summary": "s", "source": "X"}], at=time.time())
    app.hits.clear()
    return app.app.test_client()

def test_pages_and_escaping(monkeypatch):
    c = client(monkeypatch)
    assert b"<script>x" not in c.get("/").data
    assert [c.get(p).status_code for p in ("/health", "/privacy", "/api/top", "/nope")] == [200, 200, 200, 404]

def test_signup_validation_and_rate_limit(monkeypatch):
    c = client(monkeypatch)
    assert c.post("/subscribe", data={"email": "=bad"}).status_code == 400
    codes = [c.post("/subscribe", data={"email": "a@b.com"}).status_code for _ in range(6)]
    assert codes == [200] * 5 + [429]
