import os, re, threading, time
import requests
from flask import Flask, jsonify, render_template, request
from agent import graph, CATEGORIES
FIELDS = ["All", *CATEGORIES, "Other"]

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 4096
cache = {"top": [], "internships": None, "at": 0, "tried": 0, "refreshed_at": 0}
lock = threading.Lock()
hits = {}
EMAIL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._%+-]{0,63}@[A-Za-z0-9.-]{1,180}\.[A-Za-z]{2,}$")

def update_cache():
    result = graph.invoke({})
    now = time.time()
    top = result["top"]
    if top:  # keep the old list if feeds are down
        cache.update(top=top, at=now)
    cache["internships"] = result.get("internships")
    cache["refreshed_at"] = now

def refresh():
    try:
        update_cache()
    except Exception as ex:
        print(f"refresh failed: {ex}", flush=True)
    finally:
        lock.release()

def news():
    now = time.time()
    if now - cache["refreshed_at"] > 1800 and now - cache["tried"] > 60 and lock.acquire(blocking=False):
        cache["tried"] = now
        worker = threading.Thread(target=refresh, daemon=True)
        worker.start()
    return cache

def mailer(**data):
    try:
        data["secret"] = os.environ["MAILER_SECRET"]
        r = requests.post(os.environ["MAILER_URL"], json=data, timeout=45)
        reply = r.text.strip()
        if r.status_code >= 400 or reply != "ok":
            text = reply
            for key in ("secret", "token", "email"):
                value = data.get(key)
                if value:
                    text = text.replace(str(value), "[redacted]")
            text = re.sub(r"(?is)<(script|style)\b[^>]*>.*?</\1\s*>", " ", text)
            text = " ".join(re.sub(r"<[^>]*>", " ", text).split())
            print(f"mailer replied (HTTP {r.status_code}): {text[:300]}", flush=True)
        r.raise_for_status()
        return reply
    except Exception as ex:
        print(f"mailer failed: {type(ex).__name__}", flush=True)
        return "error"

def page(title, text="", token="", action=""):
    return render_template("action.html", title=title, text=text, token=token, action=action)

def stamp(c):
    return time.strftime("%d %b, %H:%M UTC", time.gmtime(c["at"])) if c["at"] else ""

@app.get("/")
def home():
    c = news()
    jobs = None if c["internships"] is None else c["internships"][:4]
    return render_template("index.html", stories=c.get("top"), jobs=jobs, updated=stamp(c))

@app.get("/internships")
def internships_page():
    c = news()
    field = request.args.get("domain", "All")
    field = field if field in FIELDS else "All"
    every = c["internships"]
    counts = {f: sum(f == "All" or j.get("domain") == f for j in every or []) for f in FIELDS}
    jobs = None
    if every is not None:
        matching = [j for j in every if field == "All" or j.get("domain") == field]
        jobs = matching[:12]
    return render_template("internships.html", jobs=jobs, field=field, fields=FIELDS, counts=counts, updated=stamp(c))

@app.get("/subscribe")
def subscribe_page():
    return render_template("subscribe.html", fields=FIELDS)

@app.get("/api/top")
def api_top():
    if time.time() - cache["refreshed_at"] > 1800:
        if not lock.acquire(timeout=110):
            return jsonify(error="news refresh is still running"), 503
        try:
            if time.time() - cache["refreshed_at"] > 1800:
                update_cache()
        except Exception as ex:
            print(f"scheduled refresh failed: {ex}", flush=True)
            return jsonify(error="news refresh failed"), 503
        finally:
            lock.release()
    c = cache
    if not c["top"] or time.time() - c["at"] > 6 * 3600:
        return jsonify(error="no fresh news"), 503
    jobs = c["internships"]
    if jobs is not None:  # the email shows the summary, so the label goes there
        jobs = [dict(j, summary="NEW · " + j["summary"]) if j.get("new") else j for j in jobs]
    return jsonify(stories=c["top"], internships=jobs)

@app.post("/subscribe")
def subscribe():
    email = request.form.get("email", "").strip().lower()
    if request.form.get("website"):  # bot trap
        return page("Check your inbox")
    if not EMAIL.match(email):
        return page("That email doesn’t look right", "Go back and check the address."), 400
    ip = request.headers.get("X-Forwarded-For", request.remote_addr or "").split(",")[0]
    if len(hits) > 5000:
        hits.clear()
    recent = [t for t in hits.get(ip, []) if time.time() - t < 3600]
    if len(recent) >= 5:
        return page("Too many tries", "Try again in an hour."), 429
    hits[ip] = recent + [time.time()]
    field = request.form.get("domain", "All")
    field = field if field in FIELDS else "All"
    if mailer(action="subscribe", email=email, domain=field) == "ok":
        return page("Check your inbox", "Open the confirmation email to start getting stories. Look in spam if you don’t see it.")
    return page("Signup didn’t go through", "Please try again later."), 502

@app.route("/<any(confirm, unsubscribe):action>", methods=["GET", "POST"])
def manage(action):
    token = request.values.get("token", "")
    if request.method == "GET":  # a button, so email scanners can’t trigger it
        return page(f"{action.title()} your subscription", token=token, action=action)
    result = mailer(action=action, token=token)
    if result == "ok":
        return page("You’re subscribed" if action == "confirm" else "You’re unsubscribed")
    return page("That didn’t work", "The link may be old. Try again later."), 400

@app.get("/privacy")
def privacy():
    return page("Privacy", "We store your email address only to send this newsletter. It is kept in a private Google Sheet and deleted when you unsubscribe. We don’t sell it or add trackers. The page loads its fonts from Google Fonts.")

@app.get("/health")
def health():
    return "ok"

@app.errorhandler(404)
def missing(_):
    return page("Page not found"), 404

@app.errorhandler(500)
def broken(_):
    return page("Something went wrong", "Try again in a minute."), 500

@app.after_request
def secure(r):
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["X-Frame-Options"] = "DENY"
    r.headers["Referrer-Policy"] = "no-referrer"
    r.headers["Content-Security-Policy"] = ("default-src 'self'; script-src 'unsafe-inline' https://cdnjs.cloudflare.com; script-src-attr 'unsafe-inline'; "
        "style-src 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; "
        "img-src https: data:; frame-ancestors 'none'")
    return r

if __name__ == "__main__":
    app.run(port=5000)
