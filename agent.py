"""LangGraph pipeline: fetch free RSS feeds, rank, keep 5. No API keys."""
import calendar, html, os, re, time
from typing import TypedDict
from urllib.parse import urlparse
from concurrent.futures import ThreadPoolExecutor
import feedparser, requests
from langgraph.graph import StateGraph, START, END

# named publishers only; a story must link to its publisher's own site
FEEDS = {"BBC": "https://feeds.bbci.co.uk/news/technology/rss.xml",
         "TechCrunch": "https://techcrunch.com/feed/",
         "The Verge": "https://www.theverge.com/rss/index.xml",
         "Ars Technica": "https://feeds.arstechnica.com/arstechnica/index",
         "Inc42": "https://inc42.com/feed/"}
DOMAINS = {"BBC": ("bbc.com", "bbc.co.uk"), "TechCrunch": ("techcrunch.com",), "The Verge": ("theverge.com",),
           "Ars Technica": ("arstechnica.com",), "Inc42": ("inc42.com",)}
# publishers accepted for internship news
TRUSTED = ("thehindu.com", "indianexpress.com", "indiatimes.com", "hindustantimes.com", "livemint.com",
           "business-standard.com", "ndtv.com", "inc42.com", "gov.in", "ac.in")

def on_domain(url, domains):
    host = urlparse(url or "").hostname or ""
    return any(host == d or host.endswith("." + d) for d in domains)

def link_works(url):
    """Drop only links that are clearly dead; some publishers block bots with 403."""
    try:
        with requests.get(url, timeout=6, stream=True, headers={"User-Agent": "top5/1.0"}) as r:
            return r.status_code not in (404, 410) and r.status_code < 500
    except Exception:
        return False

STOP = set("the and for with are its from new how why what you your this that will now".split())
WINDOW = 36 * 3600

# set TOPICS on Render (comma separated) to change what gets priority
TOPICS = [t.strip() for t in os.environ.get("TOPICS",
    "ai,llm,openai,anthropic,google,nvidia,chip,security,breach,open source").split(",") if t.strip()]
TOPIC_RE = re.compile(r"\b(" + "|".join(map(re.escape, TOPICS)) + r")s?\b" if TOPICS else r"(?!)", re.I)
JUNK_RE = re.compile(r"(\d+% off|\$\d+ off|\bcoupons?\b|\bpromo codes?\b|\bgift guide\b|\bblack friday\b|\bcyber monday\b|"
                     r"\bon sale\b|\bsponsored\b|\bbest\b.*\bdeals\b|\bdeals of the (day|week)\b)", re.I)

# companies' own public job boards (free, no key). Add or remove names here.
GREENHOUSE = ["groww", "rubrik", "databricks", "stripe", "mongodb"]
LEVER = ["cred", "meesho", "paytm", "paytmpayments"]
INDIA = re.compile(r"\b(india|bengaluru|bangalore|hyderabad|pune|mumbai|gurgaon|gurugram|noida|delhi|chennai|kolkata|ahmedabad|jaipur|surat|ludhiana|indore|kochi|chandigarh|coimbatore|nagpur|lucknow)\b", re.I)
INTERN = re.compile(r"\b(intern|interns|internship|internships)\b", re.I)
# first match wins, so the narrower fields come first
CATEGORIES = {
    "Data & AI": r"data|machine learning|\bml\b|\bai\b|analytics",
    "Tech": r"software|developer|engineer|backend|frontend|devops|\bsde\b",
    "Design": r"design|\bux\b|\bui\b|creative|video|graphic",
    "HR": r"\bhr\b|human resource|talent|recruit|people|\bta\b",
    "Marketing & Content": r"marketing|content|social|brand|seo|communication|writer",
    "Finance": r"financ|account|audit|\btax\b|invest",
    "Legal": r"legal|compliance|secretarial|\blaw",
    "Sales & Business": r"sales|business|operations|strategy|customer|growth|product",
    "Other tech": r"security|cloud|\btech",
}

def category(title):
    return next((name for name, pattern in CATEGORIES.items() if re.search(pattern, title, re.I)), "Other")

def page_image(url):
    try:
        with requests.get(url, timeout=6, headers={"User-Agent": "Mozilla/5.0 (top5 news)"},
                          stream=True) as r:
            r.raise_for_status()
            content = bytearray()
            for chunk in r.iter_content(chunk_size=16384):
                if not chunk:
                    continue
                content.extend(chunk[:200000 - len(content)])
                if len(content) >= 200000:
                    break
    except requests.RequestException as ex:
        print(f"page image fetch failed: {type(ex).__name__}", flush=True)
        return ""

    text = bytes(content).decode("utf-8", errors="replace")
    for tag in re.findall(r"<meta\b[^>]*>", text, re.I):
        if re.search(r'(property|name)=["\'](og:image|twitter:image)["\']', tag, re.I):
            match = re.search(r'content=["\'](https://[^"\']+)', tag, re.I)
            if match:
                return html.unescape(match.group(1))
    return ""

def posted(value):
    """Normalize Greenhouse ISO dates and Lever millisecond timestamps."""
    value = str(value)
    return time.strftime("%Y-%m-%d", time.gmtime(int(value) / 1000)) if value.isdigit() else value[:10]

def is_new(date):
    """Published today or yesterday."""
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", str(date)):
        return False
    today = time.strftime("%Y-%m-%d", time.gmtime(time.time()))
    yesterday = time.strftime("%Y-%m-%d", time.gmtime(time.time() - 86400))
    return str(date) in (today, yesterday)

class State(TypedDict, total=False):
    internships: list | None  # None means the feed could not be loaded
    articles: list
    top: list

def clean(t):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", t or "")).split())

def words(t):
    return {w for w in re.findall(r"[a-z0-9]+", t.lower()) if len(w) > 2 and w not in STOP}

def image(e):
    urls = [m.get("url", "") for m in e.get("media_content", []) + e.get("media_thumbnail", [])]
    urls += [x.get("href", "") for x in e.get("enclosures", []) if x.get("type", "").startswith("image")]
    body = e.get("summary", "") + "".join(c.get("value", "") for c in e.get("content", []))
    urls += re.findall(r'<img[^>]+src="([^"]+)"', body)
    return next((html.unescape(u) for u in urls if u.startswith("https://")), "")

def fetch(state):
    out, now = [], time.time()
    def get(url):
        r = requests.get(url, timeout=10, headers={"User-Agent": "top5/1.0"})
        r.raise_for_status()
        return r
    with ThreadPoolExecutor(len(FEEDS)) as pool:
        jobs = {name: pool.submit(get, url) for name, url in FEEDS.items()}
    for source, job in jobs.items():
        try:
            r = job.result()
            for pos, e in enumerate(feedparser.parse(r.content).entries[:30]):
                stamp = e.get("published_parsed") or e.get("updated_parsed")
                link = e.get("link", "")
                if not stamp or now - calendar.timegm(stamp) > WINDOW or not link.startswith("https://") or not on_domain(link, DOMAINS[source]):
                    continue
                text = clean(e.get("summary"))
                if len(text) > 180:
                    text = text[:180].rsplit(" ", 1)[0] + "…"
                out.append({"source": source, "title": clean(e.get("title")), "link": link,
                            "summary": text, "pos": pos, "image": image(e), "ts": calendar.timegm(stamp)})
        except Exception as ex:
            print(f"{source} failed: {ex}", flush=True)
    return {"articles": out}

def rank(state):
    arts, now = state["articles"], time.time()
    for a in arts:
        others = {b["source"] for b in arts if b["source"] != a["source"]
                  and len(words(a["title"]) & words(b["title"])) >= 3}
        a["score"] = 3 * len(others) + 2 * (1 - (now - a["ts"]) / WINDOW) + 1 / (1 + a["pos"] / 5)
    arts = [a for a in arts if not JUNK_RE.search(a["title"])]
    for a in arts:
        a["score"] += 1.5 * bool(TOPIC_RE.search(a["title"]))
    top, used = [], {}
    for a in sorted(arts, key=lambda x: x["score"], reverse=True):
        if used.get(a["source"], 0) >= 2 or any(len(words(a["title"]) & words(t["title"])) >= 3 for t in top):
            continue
        if not link_works(a["link"]):
            continue
        top.append(a)
        used[a["source"]] = used.get(a["source"], 0) + 1
        if len(top) == 5:
            break
    missing_images = [article for article in top if not article.get("image")]
    if missing_images:
        with ThreadPoolExecutor(max_workers=len(missing_images)) as pool:
            images = pool.map(page_image, (article["link"] for article in missing_images))
            for article, image_url in zip(missing_images, images):
                article["image"] = image_url
    return {"top": top}

def board(kind, name):
    url = (f"https://boards-api.greenhouse.io/v1/boards/{name}/jobs" if kind == "gh"
           else f"https://api.lever.co/v0/postings/{name}?mode=json")
    r = requests.get(url, timeout=10, headers={"User-Agent": "top5/1.0"})
    r.raise_for_status()
    if kind == "gh":
        return [(j["title"], (j.get("location") or {}).get("name", ""), j["absolute_url"], str(j.get("updated_at", "")), str(j.get("first_published") or ""))
                for j in r.json()["jobs"]]
    return [(j["text"], (j.get("categories") or {}).get("location", ""), j["hostedUrl"], str(j.get("createdAt", "")), str(j.get("createdAt", "")))
            for j in r.json()]

def internships(state):
    names = [("gh", n) for n in GREENHOUSE] + [("lever", n) for n in LEVER]
    with ThreadPoolExecutor(len(names) or 1) as pool:
        jobs = {key: pool.submit(board, *key) for key in names}
    found, loaded = [], 0
    for (_, name), job in jobs.items():
        try:
            rows = job.result()
            loaded += 1
        except Exception as ex:
            print(f"job board {name} failed: {ex}", flush=True)
            continue
        for title, place, link, when, first in rows:
            if INTERN.search(title) and INDIA.search(place) and link.startswith("https://"):
                found.append({"title": title, "link": link, "source": name.title(), "summary": place,
                              "domain": category(title), "when": posted(when), "new": bool(first) and is_new(posted(first))})
    if not loaded:
        return {"internships": None}
    print(f"job boards loaded: {loaded}/{len(names)}, India intern roles: {len(found)}", flush=True)
    found.sort(key=lambda x: (x["new"], x["when"]), reverse=True)
    return {"internships": found[:100]}

g = StateGraph(State)
g.add_node("fetch", fetch)
g.add_node("rank", rank)
g.add_edge(START, "fetch")
g.add_edge("fetch", "rank")
g.add_node("intern_news", internships)
g.add_edge("rank", "intern_news")
g.add_edge("intern_news", END)
graph = g.compile()
