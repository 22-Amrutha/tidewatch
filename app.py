"""Tidewatch: live brand sentiment from Google Play and the Apple App Store. Run: python app.py"""
import json, os, sqlite3, threading, time, urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from google_play_scraper import reviews, Sort
from sentiment import score, label
from emotions import tag, EMOTIONS, TOPICS
from risk import assess

HERE = Path(__file__).parent
DB, PORT, DAYS, EVERY = HERE / "reviews.db", int(os.environ.get("PORT", 8000)), 30, 20
# Public only when asked (set on the host); on your own computer it stays private
HOST = os.environ.get("HOST", "127.0.0.1")
# brand: (Google Play package, App Store id), India storefront
APPS = {"Flipkart": ("com.flipkart.android", 742044692),
        "Amazon": ("in.amazon.mShop.android.shopping", 1478350915),
        "Meesho": ("com.meesho.supply", 1457958492),
        "Myntra": ("com.myntra.android", 907394059),
        "Ajio": ("com.ril.ajio", 1113425372),
        "Nykaa": ("com.fsn.nykaa", 1022363908),
        "Savana": ("com.savana.in", 6476902707)}
LANGS = ("en", "hi")
SOURCES = ("play", "appstore")
APPLE_EVERY = 600  # Apple throttles frequent requests
status = {b: {s: {"checked": 0, "note": "Waiting"} for s in SOURCES} for b in APPS}
slots = threading.Semaphore(3)   # brands backfilled at once

def db():
    c = sqlite3.connect(DB, timeout=60)
    c.row_factory = sqlite3.Row
    return c

def save(rows):
    """rows: (id, brand, source, author, text, rating, ts)"""
    scored = []
    for r in rows:
        v = score(r[4])
        scored.append((*r, v, label(v), *tag(r[4], label(v))))
    c = db()
    with c:
        c.executemany("INSERT OR REPLACE INTO r VALUES(?,?,?,?,?,?,?,?,?,?,?)", scored)
    c.close()

def rows_of(brand, items):
    return [(x["reviewId"], brand, "play", x["userName"], x["content"], x["score"], x["at"].timestamp())
            for x in items if x.get("content") and x.get("at")]

def backfill(brand):
    """Page backwards, newest first, until DAYS days are covered."""
    cutoff, ok = time.time() - DAYS * 86400, True
    for lang in LANGS:
        token, fails = None, 0
        while True:
            try:
                items, token = reviews(APPS[brand][0], lang=lang, country="in", sort=Sort.NEWEST,
                                       count=200, continuation_token=token)
                fails = 0
            except Exception as e:
                fails += 1
                status[brand]["play"]["note"] = f"Play error: {e}"
                if fails >= 5:
                    ok = False
                    break
                time.sleep(5 * fails)
                continue
            save(rows_of(brand, items))
            if not items or items[-1]["at"].timestamp() < cutoff:
                # an empty page on the first English request means nothing was fetched
                ok = ok and not (lang == "en" and not items and token is None)
                break
            if token.token is None:
                break
            time.sleep(1)
    status[brand]["play"]["note"] = "30-day download finished" if ok else "30-day download incomplete"

def backfill_queued(brand):
    with slots:
        status[brand]["play"]["note"] = "Downloading 30 days"
        backfill(brand)

def live():
    while True:
        for brand, (play_id, _) in APPS.items():
            for lang in LANGS:
                try:
                    items, _ = reviews(play_id, lang=lang, country="in", sort=Sort.NEWEST, count=100)
                    save(rows_of(brand, items))
                    if items:
                        status[brand]["play"]["checked"] = time.time()
                except Exception as e:
                    status[brand]["play"]["note"] = f"Play error: {e}"
        time.sleep(EVERY)

def get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)

def apple_page(app_id, page):
    """Apple's review feed often answers empty, so try two URL spellings."""
    base = f"https://itunes.apple.com/in/rss/customerreviews/page={page}/id={app_id}"
    for tail in ("/sortby=mostrecent/json", "/sortBy=mostRecent/json"):
        entries = get_json(f"{base}{tail}?t={int(time.time())}").get("feed", {}).get("entry", [])
        entries = [entries] if isinstance(entries, dict) else entries
        entries = [e for e in entries if "im:rating" in e]
        if entries:
            return entries
        time.sleep(1)
    return []

def apple_rows(brand, entries):
    return [("as-" + e["id"]["label"], brand, "appstore", e["author"]["name"]["label"],
             e["title"]["label"] + ". " + e["content"]["label"], int(e["im:rating"]["label"]),
             datetime.fromisoformat(e["updated"]["label"].replace("Z", "+00:00")).timestamp())
            for e in entries]

def apple():
    while True:
        for brand, (_, app_id) in APPS.items():
            st, found = status[brand]["appstore"], 0
            try:
                for page in range(1, 11):  # Apple serves at most 10 pages
                    entries = apple_page(app_id, page)
                    if not entries:
                        break
                    save(apple_rows(brand, entries))
                    found += len(entries)
                    time.sleep(1)
                st.update(checked=time.time(), note=f"{found} reviews received" if found
                          else "Apple's feed returned no reviews; will retry")
            except Exception as e:
                st["note"] = f"App Store error: {e}"
        time.sleep(APPLE_EVERY)

def data(brand, source, emotion):
    since = time.time() - DAYS * 86400
    sources = SOURCES if source == "all" else (source, source)
    base = "ts>=? AND source IN (?,?)"
    args = [since, *sources]
    mine = [brand, *args]
    cols = ["COUNT(*) n", "SUM(label='pos') pos", "SUM(label='neg') neg", "AVG(rating) rating"]
    cols += [f"SUM(emotion='{e}') \"e_{e}\"" for e in [*EMOTIONS, "Unclear"]]
    for t in TOPICS:  # names are fixed constants, not user input
        cols += [f"SUM(topics LIKE '%,{t},%') \"t_{t}\"",
                 f"SUM(label='neg' AND topics LIKE '%,{t},%') \"c_{t}\""]
    agg = ", ".join(cols)
    c = db()
    q = lambda sql, a: [dict(x) for x in c.execute(sql, a)]
    feed = "SELECT source,author,text,rating,ts,label,emotion FROM r WHERE brand=? AND " + base
    if emotion:
        feed += " AND emotion=?"
    out = {"total": q(f"SELECT {agg}, MIN(ts) oldest FROM r WHERE brand=? AND {base}", mine)[0],
           "brands": q(f"SELECT brand, {agg} FROM r WHERE {base} GROUP BY brand", args),
           "days": q(f"SELECT brand, date(ts,'unixepoch','localtime') d, COUNT(*) n, SUM(label='pos') pos, "
                     f"SUM(label='neg') neg FROM r WHERE {base} GROUP BY brand, d ORDER BY d", args),
           "latest": q(feed + " ORDER BY ts DESC LIMIT 40", mine + ([emotion] if emotion else [])),
           "names": list(APPS), "emotions": list(EMOTIONS), "topics": list(TOPICS), "status": status[brand],
           "risk": [assess(c, b, SOURCES if source == "all" else (source,), list(TOPICS)) for b in APPS]}
    c.close()
    for m in out["latest"]:  # never send full reviewer names to the browser
        m["author"] = (m["author"] or "?").strip()[:1] + "***"
    return out

def upgrade(c):
    """Add emotion/topic columns to an older database and tag its rows."""
    have = [x[1] for x in c.execute("PRAGMA table_info(r)")]
    for col in ("emotion", "topics"):
        if col not in have:
            c.execute(f"ALTER TABLE r ADD COLUMN {col}")
    todo = c.execute("SELECT id,text,label FROM r WHERE emotion IS NULL").fetchall()
    if todo:
        print(f"Tagging emotions in {len(todo)} saved reviews, one time only...")
        c.executemany("UPDATE r SET emotion=?, topics=? WHERE id=?",
                      [(*tag(x["text"], x["label"]), x["id"]) for x in todo])

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def send(self, body, kind="application/json"):
        self.send_response(200)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body.encode("utf-8"))

    def do_GET(self):
        u = urlparse(self.path); q = parse_qs(u.query)
        if u.path == "/":
            return self.send((HERE / "index.html").read_text(encoding="utf-8"), "text/html")
        brand = q.get("brand", [""])[0]
        if u.path == "/api/data" and brand in APPS:
            source = q.get("source", ["all"])[0]
            return self.send(json.dumps(data(brand, source if source in SOURCES else "all", q.get("emotion", [""])[0])))
        self.send_error(404)

if __name__ == "__main__":
    c = db()
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("CREATE TABLE IF NOT EXISTS r(id TEXT PRIMARY KEY,brand,source,author,text,rating,ts REAL,score,label)")
    with c:
        upgrade(c)
        c.execute("DELETE FROM r WHERE source='direct'")
        c.execute("CREATE INDEX IF NOT EXISTS r_brand_ts ON r(brand, ts)")
    c.close()
    for b in APPS:
        threading.Thread(target=backfill_queued, args=(b,), daemon=True).start()
    for job in (live, apple):
        threading.Thread(target=job, daemon=True).start()
    print(f"Dashboard: http://localhost:{PORT}")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
