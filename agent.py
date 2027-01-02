"""LangGraph pipeline: fetch free RSS feeds, rank, keep 5. No API keys."""
import calendar, datetime as dt, html, os, re, time
from typing import TypedDict
from urllib.parse import parse_qsl, urlencode, urlparse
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

def optimize_story_image(url):
    parsed = urlparse(html.unescape(url or ""))
    if parsed.scheme != "https":
        return url
    if parsed.hostname == "platform.theverge.com" and parsed.path.startswith("/wp-content/uploads/"):
        query = [(key, value) for key, value in parse_qsl(parsed.query, keep_blank_values=True) if key != "w"]
        query.append(("w", "1200"))
        return parsed._replace(query=urlencode(query)).geturl()
    marker = "/cdn-cgi/image/"
    source_marker = "/https://asset.inc42.com/"
    if parsed.hostname == "inc42.com" and parsed.path.startswith(marker):
        options, separator, source = parsed.path[len(marker):].partition(source_marker)
        if separator:
            options = [option for option in options.split(",") if not option.startswith(("width=", "quality="))]
            options.extend(("width=1200", "quality=75"))
            path = marker + ",".join(options) + separator + source
            return parsed._replace(path=path).geturl()
    return url

def link_works(url):
    """Drop only links that are clearly dead; some publishers block bots with 403."""
    try:
        with requests.get(url, timeout=6, stream=True, headers={"User-Agent": "top5/1.0"}) as r:
            return r.status_code not in (404, 410) and r.status_code < 500
    except Exception:
        return False

def internship_link_works(url):
    try:
        with requests.get(url, timeout=6, stream=True, headers={"User-Agent": "top5/1.0"}) as r:
            return r.status_code == 200 and urlparse(r.url).scheme == "https"
    except requests.RequestException as ex:
        print(f"internship link check failed: {type(ex).__name__}", flush=True)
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
GREENHOUSE = ["groww", "rubrik", "databricks", "stripe", "mongodb", "instawork", "enterpret"]
LEVER = ["cred", "meesho", "paytm", "paytmpayments"]
ASHBY = ["sarvam", "span"]
INDIA = re.compile(r"\b(india|bengaluru|bangalore|hyderabad|pune|mumbai|gurgaon|gurugram|noida|delhi|chennai|kolkata|ahmedabad|jaipur|surat|ludhiana|indore|kochi|chandigarh|coimbatore|nagpur|lucknow|mysuru|mysore|thiruvananthapuram|trivandrum|visakhapatnam|vizag|bhopal|bhubaneswar|vadodara|mangalore|dehradun|patna|raipur|ranchi|goa)\b", re.I)
INTERN = re.compile(r"\b(intern|interns|internship|internships|co[\s-]?op)\b", re.I)
MAX_INTERNSHIPS = 12
INTERNSHIP_AGE = dt.timedelta(days=7)
INDIA_TZ = dt.timezone(dt.timedelta(hours=5, minutes=30))
# first match wins, so the narrower fields come first
CATEGORIES = {
    "Data & AI": r"data|machine learning|\bml\b|\bai\b|analytics",
    "Tech": r"software|developer|engineer|backend|frontend|devops|\bsde\b",
    "Design": r"design|\bux\b|\bui\b|creative|video|graphic",
    "HR": r"\bhr\b|human resource|talent|recruit|people|\bta\b",
    "Marketing & Content": r"marketing|content|social|brand|seo|communication|writer",
    "Finance": r"financ|account|audit|\btax\b|invest",
    "Legal": r"legal|compliance|secretarial|\blaw",
    "Healthcare & Life Sciences": r"health|clinical|biotech|pharma|medical|biomedical|life science",
    "Research": r"research|scientist|laboratory|\blab\b",
    "Education": r"education|teaching|curriculum|tutor|learning",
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
                return optimize_story_image(match.group(1))
    return ""

def posted(value):
    """Normalize job-board timestamps to a calendar date in India."""
    parsed = posting_time(value)
    return parsed.date().isoformat() if parsed else str(value or "")[:10]


def posting_time(value):
    value = str(value or "")
    try:
        if value.isdigit():
            seconds = int(value) / (1000 if len(value) > 10 else 1)
            parsed = dt.datetime.fromtimestamp(seconds, dt.timezone.utc)
        else:
            parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.astimezone(INDIA_TZ)
    except (OverflowError, OSError, ValueError):
        return None


def is_recent(value):
    published = posting_time(value)
    if published is None:
        return False
    now = dt.datetime.fromtimestamp(time.time(), dt.timezone.utc).astimezone(INDIA_TZ)
    age = now - published
    return dt.timedelta(0) <= age <= INTERNSHIP_AGE


def latest_posted(*values):
    dates = [(posting_time(value), value) for value in values if value]
    dates = [(parsed, value) for parsed, value in dates if parsed]
    return max(dates, key=lambda item: item[0])[1] if dates else None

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
    return next((optimize_story_image(u) for u in urls if u.startswith("https://")), "")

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
    ranked = sorted(arts, key=lambda x: x["score"], reverse=True)
    with ThreadPoolExecutor(max_workers=8) as pool:
        for start in range(0, len(ranked), 8):
            candidates = [
                a for a in ranked[start:start + 8]
                if used.get(a["source"], 0) < 2
                and not any(len(words(a["title"]) & words(t["title"])) >= 3 for t in top)
            ]
            works = pool.map(lambda a: link_works(a["link"]), candidates)
            for article, is_live in zip(candidates, works):
                if (not is_live or used.get(article["source"], 0) >= 2 or
                        any(len(words(article["title"]) & words(t["title"])) >= 3 for t in top)):
                    continue
                top.append(article)
                used[article["source"]] = used.get(article["source"], 0) + 1
                if len(top) == 5:
                    break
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
           else f"https://api.lever.co/v0/postings/{name}?mode=json" if kind == "lever"
           else f"https://api.ashbyhq.com/posting-api/job-board/{name}")
    r = requests.get(url, timeout=10, headers={"User-Agent": "top5/1.0"})
    r.raise_for_status()
    if kind == "gh":
        return [{
            "title": j.get("title", ""),
            "location": (j.get("location") or {}).get("name", ""),
            "link": j.get("absolute_url", ""),
            "published": latest_posted(j.get("first_published"), j.get("updated_at")),
            "updated": j.get("updated_at"),
        } for j in r.json()["jobs"]]
    if kind == "lever":
        return [{
            "title": j.get("text", ""),
            "location": (j.get("categories") or {}).get("location", ""),
            "link": j.get("hostedUrl", ""),
            "published": j.get("createdAt"),
            "updated": j.get("createdAt"),
        } for j in r.json()]
    return [{
        "title": j.get("title", ""),
        "location": " ".join(filter(None, [
            j.get("location"),
            (j.get("address") or {}).get("postalAddress", {}).get("addressCountry"),
            " ".join(loc.get("location", "") for loc in j.get("secondaryLocations", [])),
        ])),
        "link": j.get("jobUrl", ""),
        "published": j.get("publishedAt"),
        "updated": j.get("publishedAt"),
    } for j in r.json().get("jobs", []) if j.get("isListed", True)]

def internships(state):
    names = ([("gh", n) for n in GREENHOUSE] + [("lever", n) for n in LEVER] +
             [("ashby", n) for n in ASHBY])
    with ThreadPoolExecutor(len(names) or 1) as pool:
        jobs = {key: pool.submit(board, *key) for key in names}
    found, loaded = [], 0
    for (kind, name), job in jobs.items():
        try:
            rows = job.result()
            loaded += 1
        except Exception as ex:
            print(f"job board {name} failed: {ex}", flush=True)
            continue
        for job_row in rows:
            title, place, link = job_row["title"], job_row["location"], job_row["link"]
            published = job_row.get("published") or job_row.get("updated")
            if (INTERN.search(title) and INDIA.search(place) and is_recent(published) and
                    link.startswith("https://") and urlparse(link).hostname):
                found.append({"title": title, "link": link, "source": name.title(), "summary": place,
                              "domain": category(title), "when": posted(published), "new": True})
    if not loaded:
        return {"internships": None}
    if found:
        with ThreadPoolExecutor(max_workers=min(8, len(found))) as pool:
            verified = pool.map(internship_link_works, (job["link"] for job in found))
            found = [job for job, works in zip(found, verified) if works]
    print(f"job boards loaded: {loaded}/{len(names)}, India intern roles: {len(found)}", flush=True)
    found.sort(key=lambda x: (x["new"], x["when"]), reverse=True)
    return {"internships": found[:MAX_INTERNSHIPS]}

g = StateGraph(State)
g.add_node("fetch", fetch)
g.add_node("rank", rank)
g.add_edge(START, "fetch")
g.add_edge("fetch", "rank")
g.add_node("intern_news", internships)
g.add_edge("rank", "intern_news")
g.add_edge("intern_news", END)
graph = g.compile()
