#!/usr/bin/env python3
"""Déneigement API: overnight winter street-parking status for La Prairie, Quebec.

The server reads a small JSON data file (one entry per night, written by a separate nightly job that checks the City's
snow-removal information line) and answers HTTP requests according to the current time. Standard library only.

Run:  DENEIGEMENT_DATA=examples/data.json python3 server.py   (then open http://127.0.0.1:8990/deneigement/)
"""
import datetime as dt
import json
import os
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit
from zoneinfo import ZoneInfo

VERSION = "1.0.0"
TZ = ZoneInfo("America/Toronto")
HERE = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.environ.get("DENEIGEMENT_DATA", os.path.join(HERE, "data", "la-prairie.json"))
HOSTS = [h.strip() for h in os.environ.get("DENEIGEMENT_HOST", "127.0.0.1").split(",") if h.strip()]
PORT = int(os.environ.get("DENEIGEMENT_PORT", "8990"))
BASE_URL = os.environ.get("DENEIGEMENT_BASE_URL", "https://api.010501.xyz")
PROJECT = "/deneigement"  # every project lives under its own path; the domain root lists projects
API = PROJECT + "/v1"
WEB = os.path.join(HERE, "web")

CITY = {"id": "la-prairie", "name": "La Prairie", "region": "QC", "country": "CA", "timezone": "America/Toronto",
        "season": {"first_night": "12-01", "last_night": "04-01"},
        "source": {"name": "Ville de La Prairie, Info déneigement", "phone": "+1-450-444-5999", "url": "https://www.laprairie.ca"}}
# The City updates its message every day from 18:00; the line is checked at 18:10, then 18:40 and 19:30 if needed.
CHECKS = [(18, 10), (18, 40), (19, 30)]
LAST_CHECK_DEADLINE = (20, 0)  # after 20:00 the day before, a night without a result becomes "unknown"
STATUSES = ("allowed", "prohibited", "unknown")
LEGACY = {"autorise": "allowed", "interdit": "prohibited", "inconnu": "unknown"}  # data files written before v1
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")

_cache = {"mtime": None, "nights": {}}
_lock = threading.Lock()


def load() -> dict:
    """Known nights, {YYYY-MM-DD: {status, checked_at}}; the file is re-read only when it changes."""
    try:
        mtime = os.stat(DATA_FILE).st_mtime_ns
    except OSError:
        return _cache["nights"]
    with _lock:
        if _cache["mtime"] != mtime:
            try:
                with open(DATA_FILE, encoding="utf-8") as f:
                    data = json.load(f)
                nights = {}
                for day, v in (data.get("nights") or data.get("nuits") or {}).items():
                    if not (DATE_RE.fullmatch(day) and isinstance(v, dict)):
                        continue
                    status = LEGACY.get(v.get("etat"), v.get("status"))
                    checked = v.get("checked_at", v.get("appel"))
                    if status in STATUSES:
                        nights[day] = {"status": status, "checked_at": checked if isinstance(checked, int) else None}
                _cache.update(mtime=mtime, nights=nights)
            except (OSError, ValueError, AttributeError) as e:
                print(f"unreadable data file, keeping previous content: {e}", file=sys.stderr, flush=True)
        return _cache["nights"]


def iso(t) -> str | None:
    if t is None:
        return None
    if isinstance(t, (int, float)):
        t = dt.datetime.fromtimestamp(t, TZ)
    return t.isoformat(timespec="seconds")


def in_season(night: dt.date) -> bool:
    return night.month in (12, 1, 2, 3) or (night.month == 4 and night.day == 1)


def upcoming_night(now: dt.datetime) -> dt.date:
    """The current night (00:00-07:00) or the next one, identified by the date of its morning."""
    return now.date() if now.hour < 7 else now.date() + dt.timedelta(days=1)


def at(day: dt.date, hm) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(*hm), TZ)


def night_json(night: dt.date, now: dt.datetime, nights: dict) -> dict:
    eve = night - dt.timedelta(days=1)
    entry = nights.get(night.isoformat(), {}) if in_season(night) else {}
    if not in_season(night):
        status = "off_season"
    elif entry.get("status") in ("allowed", "prohibited"):
        status = entry["status"]
    elif now < at(eve, LAST_CHECK_DEADLINE):
        status = "pending"
    else:
        status = "unknown"
    start, end = at(night, (0, 0)), at(night, (7, 0))
    return {
        "city": CITY["id"],
        "night": night.isoformat(),
        "starts_at": iso(start),
        "ends_at": iso(end),
        "active": start <= now < end,
        "status": status,
        "parking_allowed": {"allowed": True, "prohibited": False}.get(status),
        "side": ("even" if night.day % 2 == 0 else "odd") if status == "allowed" else None,
        "checked_at": iso(entry.get("checked_at")) if status in ("allowed", "prohibited", "unknown") else None,
    }


def next_check(now: dt.datetime, nights: dict) -> str | None:
    for day in (now.date(), now.date() + dt.timedelta(days=1)):
        night = day + dt.timedelta(days=1)
        if not in_season(night) or nights.get(night.isoformat(), {}).get("status") in ("allowed", "prohibited"):
            continue
        for hm in CHECKS:
            if at(day, hm) > now:
                return iso(at(day, hm))
    return None


def error(code: int, name: str, message: str):
    return code, {"error": {"code": name, "message": message}}


def route(path: str, query: dict, now: dt.datetime | None = None):
    """API path (without the /deneigement/v1 prefix) → (HTTP status, JSON object)."""
    now = now or dt.datetime.now(TZ)
    p = path.rstrip("/") or "/"
    city = "/cities/" + CITY["id"]
    tonight_url = BASE_URL + API + city + "/tonight"
    if p == "/cities":
        return 200, {"cities": [{**CITY, "tonight_url": tonight_url}]}
    if p == city:
        return 200, {**CITY, "tonight_url": tonight_url}
    if p == city + "/tonight":
        nights = load()
        return 200, {**night_json(upcoming_night(now), now, nights), "next_check_at": next_check(now, nights)}
    if p == city + "/nights":
        try:
            limit = int((query.get("limit") or ["30"])[0])
            if not 1 <= limit <= 150:
                raise ValueError
        except ValueError:
            return error(400, "invalid_parameter", "limit must be an integer between 1 and 150.")
        nights = load()
        days = sorted((d for d in nights if d <= upcoming_night(now).isoformat()), reverse=True)[:limit]
        return 200, {"city": CITY["id"], "nights": [night_json(dt.date.fromisoformat(d), now, nights) for d in days]}
    if p.startswith(city + "/nights/"):
        day = p[len(city + "/nights/"):]
        try:
            if not DATE_RE.fullmatch(day):
                raise ValueError
            night = dt.date.fromisoformat(day)
        except ValueError:
            return error(400, "invalid_date", "Expected a date in YYYY-MM-DD format.")
        return 200, night_json(night, now, load())
    if p.startswith("/cities/"):
        return error(404, "city_not_found", "Unknown city. See /deneigement/v1/cities.")
    if p == "/health":
        nights = load()
        last = max((v["checked_at"] for v in nights.values() if v.get("checked_at")), default=None)
        # During the season, the line must have been checked in the last 30 hours.
        ok = not in_season(upcoming_night(now)) or (last is not None and now.timestamp() - last < 30 * 3600)
        return (200 if ok else 503), {"status": "ok" if ok else "degraded", "last_check_at": iso(last), "version": VERSION}
    return error(404, "not_found", "Unknown endpoint. Documentation: " + BASE_URL + PROJECT + "/")


def legacy_redirect(path: str, query: dict):
    """URLs of the pre-release versions → current URL (and query), or None."""
    for old in ("/deneigement/v1/stationnement", "/v1/stationnement"):
        if path == old or path.startswith(old + "/"):
            rest = path[len(old):].rstrip("/")
            if rest in ("", ".json"):
                return API + "/cities", {}
            rest = rest.removesuffix(".json")
            if rest == "/la-prairie":
                return API + "/cities/la-prairie/tonight", {}
            if rest == "/la-prairie/historique":
                return API + "/cities/la-prairie/nights", ({"limit": query["jours"][0]} if "jours" in query else {})
            if rest.startswith("/la-prairie/"):
                return API + "/cities/la-prairie/nights/" + rest[len("/la-prairie/"):], {}
            return None
    if path in ("/v1/sante", "/deneigement/v1/sante"):
        return API + "/health", {}
    if path in ("/openapi.json", "/doc.js"):
        return PROJECT + path, {}
    return None


FILES = {"/": ("root.html", "text/html; charset=utf-8"),
         "/robots.txt": ("robots.txt", "text/plain; charset=utf-8"),
         PROJECT + "/": ("index.html", "text/html; charset=utf-8"),
         PROJECT + "/fr/": ("fr.html", "text/html; charset=utf-8"),
         PROJECT + "/doc.js": ("doc.js", "text/javascript; charset=utf-8"),
         PROJECT + "/openapi.json": ("openapi.json", "application/json; charset=utf-8")}
CSP = ("default-src 'none'; script-src 'self'; connect-src 'self'; style-src 'unsafe-inline'; img-src 'self' data:; "
       "base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
JSON_TYPE = "application/json; charset=utf-8"


class Handler(BaseHTTPRequestHandler):
    server_version = "deneigement-api/" + VERSION
    sys_version = ""
    protocol_version = "HTTP/1.1"
    timeout = 15

    def log_message(self, *args):  # access logs are kept by the reverse proxy
        pass

    def send(self, code: int, body: bytes, content_type: str, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_json(self, code: int, obj, extra=None):
        body = (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode()
        self.send(code, body, JSON_TYPE, {"Cache-Control": "public, max-age=60" if code == 200 else "no-store", **(extra or {})})

    def redirect(self, code: int, path: str, query: str):
        target = path + ("?" + query if query else "")
        self.send_json(code, {"location": BASE_URL + target}, {"Location": target, "Cache-Control": "public, max-age=3600"})

    def do_GET(self):
        u = urlsplit(self.path)
        if len(self.path) > 512:
            return self.send_json(414, {"error": {"code": "uri_too_long", "message": "Request URI too long."}})
        if u.path in (PROJECT, PROJECT + "/fr"):
            return self.redirect(301, u.path + "/", u.query)
        old = legacy_redirect(u.path, parse_qs(u.query))
        if old:
            return self.redirect(308, old[0], urlencode(old[1]) if old[1] else "")
        f = FILES.get(u.path)
        if f:
            try:
                with open(os.path.join(WEB, f[0]), "rb") as fh:
                    body = fh.read()
            except OSError:
                return self.send_json(500, {"error": {"code": "internal_error", "message": "Internal error."}})
            extra = {"Cache-Control": "public, max-age=300"}
            if f[0].endswith(".html"):
                extra["Content-Security-Policy"] = CSP
            return self.send(200, body, f[1], extra)
        if not (u.path == API or u.path.startswith(API + "/")):
            return self.send_json(404, {"error": {"code": "not_found", "message": "Not found."}})
        try:
            code, obj = route(u.path[len(API):], parse_qs(u.query))
        except Exception as e:  # noqa: BLE001
            print(f"error on {u.path!r}: {e!r}", file=sys.stderr, flush=True)
            code, obj = 500, {"error": {"code": "internal_error", "message": "Internal error."}}
        self.send_json(code, obj)

    do_HEAD = do_GET

    def do_OPTIONS(self):
        self.send(204, b"", "text/plain", {"Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
                                            "Access-Control-Allow-Headers": "*", "Access-Control-Max-Age": "86400"})

    def reject(self):
        self.close_connection = True  # the request body was not read
        self.send_json(405, {"error": {"code": "method_not_allowed", "message": "Only GET, HEAD and OPTIONS are allowed."}},
                       {"Allow": "GET, HEAD, OPTIONS"})

    do_POST = do_PUT = do_DELETE = do_PATCH = reject


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64


def main():
    servers = [Server((h, PORT), Handler) for h in HOSTS]
    for s in servers[1:]:
        threading.Thread(target=s.serve_forever, daemon=True).start()
    print(f"deneigement-api {VERSION}: {', '.join(HOSTS)} port {PORT}, data {DATA_FILE}", flush=True)
    servers[0].serve_forever()


if __name__ == "__main__":
    main()
