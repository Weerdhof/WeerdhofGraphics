#!/usr/bin/env python3
"""
Server for the SHL Visuals Dashboard: static files plus a small JSON API.

Data sites (superhandballeague.com's sportsuite API for the men, shlw.nl for the women) are fetched into ONE
persisted store (DATA_DIR/sitedata.json) every 30 minutes and whenever a "Check" button asks for a refresh.
Everything else reads from that store:

    GET /api/results?comp=     played matches with scores     (?refresh=1 re-fetches the sites first)
    GET /api/schedule?comp=    full fixture list (played + upcoming)
    GET /api/standings?comp=   league table
    GET /api/stream-state|stream-matches|stream-config, PUT /api/stream-config   stream dashboard (stream.html)
    GET|PUT /api/narrowcasting, GET /api/weather   the narrowcasting screen (/narrowcasting) and its agenda editor (/narrowcasting/beheer)
    GET /api/movers?comp=&since=0  table before the latest matchday + position changes (since = matchdays back)
    GET|POST /api/standings-history?comp=  the table of every week (saved by itself after each check; POST action=save|delete), for the arrows on the Ranking
    GET /api/overview?comp=    results + upcoming for the home page and the ticker
    GET /api/sync-status       when each competition was last checked / last changed

Plus per-item persistence (/api/item, /api/photo, /api/items, /api/backup, /api/restore).

Exports (so images can be fetched with a plain download, without driving the browser):

    PUT  /api/export?name=X.webp   every Export button also stores its image here (DATA_DIR/exports)
    GET  /exports/X.webp           download a stored export
    GET  /api/exports              list of stored exports (newest first)
    GET  /api/preview?asset=results&comp=men&format=story
                                   small preview image of any asset, rendered with real data (cached ~20 min)
    POST /api/usage, GET /api/usage  log of what was opened/exported when (for the "Uitgelicht" section)
    GET /api/plan                    the planning of the "Uitgelicht" section: learned from the usage log (auto) or the fixed planning
    GET|POST /api/thumbnail        render a livestream thumbnail server-side with a headless browser (Playwright) from
                                   kind=shl|shlw|nextmen|nextwomen, home, away, date (YYYY-MM-DD or DD-MM), time,
                                   format=jpg|webp|png (jpg is the default for shl and shlw, webp for the others) (+ optional title, label, variant=highlights, homeLabel, awayLabel,
                                   homeName, awayName); answers with the image, or JSON with its URL when json=1.
    GET|POST /api/thumbnails       a whole round (kind=shl|shlw, round=12, or date=YYYY-MM-DD) of livestream thumbnails in one call:
                                   JSON with one url per match, or one zip with zip=1 (matches, dates and times come from the programme)
    GET /api/schedule?comp=        the fixtures also carry homeCode / awayCode (the thumbnail API's club codes)
    CORS: /api/thumbnail, /api/thumbnails and /exports/ answer browsers on https://admin.bytomorrow.nl (more: THUMB_CORS_ORIGINS)
    GET /api/thumbnail?help=1      the API describes itself (kinds, fields, club codes, notes for AI) as JSON;
                                   the same as a page: /api-docs; short pointer for AI: /llms.txt

Login (auth.py): accounts, sessions, per-client access and invitations. It switches on when an admin account exists, which is
created from the environment variables ADMIN_EMAIL and ADMIN_PASSWORD (at least 10 characters; ADMIN_PASSWORD_RESET=1 resets the
password of that admin once). The admin invites users at /gebruikers. Public: the thumbnail API, the narrowcasting screen,
stream and ticker pages, exports and read-only match data. Everything else needs a login (editors, item and photo storage, settings).

Usage:
    python3 server.py [port]

The port can also be supplied via the PORT environment variable (Railway sets it).
"""

import base64
import calendar
import hmac
import html
import json
import os
import queue
import re
import sys
import threading
import time
import urllib.parse
import urllib.request
from urllib.parse import parse_qs, unquote, urlparse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import auth

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "story-generator")
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else int(os.environ.get("PORT", 8760))
SOURCE_URL = "https://superhandballeague.com/competition-overview/"
SCORE_RE = re.compile(r"^(\d{1,3})\s*[-–]\s*(\d{1,3})$")

# Server-side save file. NOTE: Railway's filesystem is ephemeral by default —
# this survives restarts/crashes of the running container, but a fresh
# deploy (new container) starts with a clean disk. Good enough as a manual
# "also save this somewhere besides my own browser" button; not a database.
DATA_DIR = os.environ.get("DATA_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
SAVE_FILE = os.path.join(DATA_DIR, "saved_state.json")


WOMEN_BASE_URL = "https://shlw.nl"


def _fetch_html(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (WeerdhofGraphics)"})
    with urllib.request.urlopen(req, timeout=15) as res:
        return res.read().decode("utf-8", errors="replace")


def _clean(text):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", text))).strip()


def parse_women_results(page):
    """shlw.nl/results is plain server-rendered HTML: one <a class="match"> per
    played match with two team <span>s and two score <span>s."""
    results = []
    for block in re.findall(r'<a class="match".*?</a>', page, re.S):
        teams = re.search(r'<div class="teams">(.*?)</div>', block, re.S)
        score = re.search(r'<div class="score">(.*?)</div>', block, re.S)
        if not teams or not score:
            continue
        names = [_clean(t) for t in re.findall(r"<span[^>]*>(.*?)</span>", teams.group(1), re.S)]
        scores = [_clean(t) for t in re.findall(r"<span[^>]*>(.*?)</span>", score.group(1), re.S)]
        if len(names) != 2 or len(scores) != 2 or not all(x.isdigit() for x in scores):
            continue
        date = re.search(r'<div class="date">(.*?)</div>', block, re.S)
        results.append({
            "teamA": names[0], "teamB": names[1],
            "scoreA": int(scores[0]), "scoreB": int(scores[1]),
            "date": _clean(date.group(1)) if date else "",
        })
    return results


def parse_women_standings(page):
    rows = []
    for tr in re.findall(r"<tr>\s*<td class=\"ranking.*?</tr>", page, re.S):
        name = re.search(r'<span class="hide-for-small">(.*?)</span>', tr, re.S)
        cells = re.findall(r'<td class="text-center(?: points)?">(.*?)</td>', tr, re.S)
        if not name or len(cells) < 2:
            continue
        row = {"club": _clean(name.group(1)), "played": _clean(cells[0]), "points": _clean(cells[1])}
        if len(cells) >= 8:
            row.update({"w": _clean(cells[2]), "d": _clean(cells[3]), "l": _clean(cells[4]), "gf": _clean(cells[5]), "ga": _clean(cells[6]), "gd": _clean(cells[7])})
        form = re.findall(r'<span class="(win|draw|loss|lose)"', tr)
        if form:
            row["form"] = ["w" if f == "win" else "d" if f == "draw" else "l" for f in form]
        rows.append(row)
    return rows


def fetch_women_results():
    return parse_women_results(_fetch_html(WOMEN_BASE_URL + "/results"))


def fetch_women_standings():
    return parse_women_standings(_fetch_html(WOMEN_BASE_URL + "/standings"))


# ---------- Schedule (fixtures with date + time), used by the "Check schema" button ----------
NL_MONTHS = {"januari": 1, "februari": 2, "maart": 3, "april": 4, "mei": 5, "juni": 6, "juli": 7, "augustus": 8,
             "september": 9, "oktober": 10, "november": 11, "december": 12}
EN_MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12}
MEN_API = "https://api.superhandballeague.com/general/api/sportsuite"
MEN_COMPETITION_ID_FALLBACK = "42272"


def _fetch_json(url):
    return json.loads(_fetch_html(url))


def _men_competition_id():
    # the id sits in the page's own API calls (match-result/ALL/<id>)
    try:
        m = re.search(r"match-result/ALL/(\d+)", _fetch_html(SOURCE_URL))
        if m:
            return m.group(1)
    except Exception:
        pass
    return MEN_COMPETITION_ID_FALLBACK


def fetch_men_schedule():
    cid = _men_competition_id()
    fixtures = []
    for endpoint, played in (("match-result/ALL", True), ("match-program/ALL", False)):
        for x in _fetch_json(f"{MEN_API}/{endpoint}/{cid}").get("data", []):
            d = re.match(r"\s*\w*\s*(\d+)\s+([a-z]+)", (x.get("date") or "").lower())
            if not d or d.group(2) not in NL_MONTHS:
                continue
            fixtures.append({
                "home": x.get("home_team_short") or x.get("home_team") or "",
                "away": x.get("away_team_short") or x.get("away_team") or "",
                "day": int(d.group(1)), "month": NL_MONTHS[d.group(2)],
                "time": x.get("match_time") or "", "played": played, "round": x.get("round"),
            })
    # the results feed can list the same match twice (seen for round 2)
    seen, unique = set(), []
    for f in fixtures:
        key = (f["home"], f["away"], f["day"], f["month"])
        if key not in seen:
            seen.add(key)
            unique.append(f)
    return unique


def _en_day_month(text):
    m = re.search(r"(\d+)\s+([A-Za-z]{3})", text or "")
    if not m or m.group(2).lower() not in EN_MONTHS:
        return None, None
    return int(m.group(1)), EN_MONTHS[m.group(2).lower()]


def parse_women_matches(page):
    """shlw.nl/matches: upcoming fixtures with date, time and team names."""
    out = []
    for block in re.findall(r'<a class="match".*?</a>', page, re.S):
        date = re.search(r'<span class="date">(.*?)</span>', block, re.S)
        time = re.search(r'<span class="time">(.*?)</span>', block, re.S)
        names = [_clean(n) for n in re.findall(r'<span class="hide-for-small">(.*?)</span>', block, re.S)]
        if not date or len(names) != 2:
            continue
        day, month = _en_day_month(_clean(date.group(1)))
        if day is None:
            continue
        out.append({"home": names[0], "away": names[1], "day": day, "month": month,
                    "time": _clean(time.group(1)) if time else "", "played": False})
    return out


def fetch_women_schedule():
    upcoming = parse_women_matches(_fetch_html(WOMEN_BASE_URL + "/matches"))
    played = []
    for r in parse_women_results(_fetch_html(WOMEN_BASE_URL + "/results")):
        day, month = _en_day_month(r.get("date"))
        if day is None:
            continue
        # the results page has no kickoff time — the client keeps the existing one
        played.append({"home": r["teamA"], "away": r["teamB"], "day": day, "month": month, "time": "", "played": True})
    return played + upcoming


# ---------- Per-item storage (settings, typed data and the photo of each round/match/etc.) ----------
# One JSON file per item key plus an optional photo file, both named after a hash of the key.
# Survives restarts; for deploys the DATA_DIR must live on a Railway Volume.
import hashlib
import io
import shutil
import time
import zipfile
import unicodedata
from datetime import datetime, timedelta

ITEM_DIR = os.path.join(DATA_DIR, "items")
PHOTO_DIR = os.path.join(DATA_DIR, "photos")
EXPORT_DIR = os.path.join(DATA_DIR, "exports")
USAGE_FILE = os.path.join(DATA_DIR, "usage.json")
MAX_EXPORT_BYTES = 64 * 1024 * 1024
EXPORT_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ -]{0,119}\.(png|jpe?g|webp|zip|mp4|webm)$", re.I)
EXPORT_TYPES = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp", "zip": "application/zip",
                "mp4": "video/mp4", "webm": "video/webm"}
LOGO_DIR = os.path.join(DATA_DIR, "logos")
SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")
MAX_SETTINGS_BYTES = 1024 * 1024
MAX_LOGO_BYTES = 3 * 1024 * 1024
LOGO_ID_RE = re.compile(r"^[a-z0-9:_.-]{1,60}$")
MAX_ITEM_BYTES = 2 * 1024 * 1024
MAX_PHOTO_BYTES = 25 * 1024 * 1024
MAX_RESTORE_BYTES = 400 * 1024 * 1024
HASH_RE = re.compile(r"^[0-9a-f]{40}$")


def _key_hash(key):
    return hashlib.sha1(key.encode("utf-8")).hexdigest()


def _valid_key(key):
    return bool(key) and len(key) <= 200



# ---------- Site data: ONE store that everything reads from ----------
# A background job (every 30 min) and the "Check" buttons refresh this store from the data sites; the
# check buttons, the home overview, the ticker and the schedule sync all read from it instead of
# fetching the sites themselves. It is persisted, so it survives restarts and a site outage just
# means slightly older data (with the time it was fetched shown in the UI).
SITE_FILE = os.path.join(DATA_DIR, "sitedata.json")
MONITOR_INTERVAL = int(os.environ.get("MONITOR_INTERVAL", 1800))
site_lock = threading.RLock()
refresh_locks = {"men": threading.Lock(), "women": threading.Lock()}
site_data = {"men": {}, "women": {}}   # comp -> {results, upcoming, standings, fetchedAt, checkedAt, changedAt, changes, error}


def _season_order(day, month):
    return ((month - 8) % 12) * 100 + day   # season runs Aug..Jul


def _fetch_matches(comp):
    """-> (results, upcoming), both lists of {home, away, day, month, time, round, ord[, homeScore, awayScore]}."""
    results, upcoming = [], []
    if comp == "women":
        for r in parse_women_results(_fetch_html(WOMEN_BASE_URL + "/results")):
            day, month = _en_day_month(r.get("date"))
            if day is None:
                continue
            results.append({"home": r["teamA"], "away": r["teamB"], "homeScore": r["scoreA"], "awayScore": r["scoreB"],
                            "day": day, "month": month, "time": "", "round": None, "ord": _season_order(day, month)})
        for f in parse_women_matches(_fetch_html(WOMEN_BASE_URL + "/matches")):
            upcoming.append({"home": f["home"], "away": f["away"], "day": f["day"], "month": f["month"], "time": f["time"],
                             "round": None, "ord": _season_order(f["day"], f["month"])})
    else:
        cid = _men_competition_id()
        for endpoint, bucket in (("match-result/ALL", results), ("match-program/ALL", upcoming)):
            for x in _fetch_json(f"{MEN_API}/{endpoint}/{cid}").get("data", []):
                d = re.match(r"\s*\w*\s*(\d+)\s+([a-z]+)", (x.get("date") or "").lower())
                if not d or d.group(2) not in NL_MONTHS:
                    continue
                day, month = int(d.group(1)), NL_MONTHS[d.group(2)]
                item = {"home": x.get("home_team_short") or x.get("home_team") or "",
                        "away": x.get("away_team_short") or x.get("away_team") or "",
                        "day": day, "month": month, "time": x.get("match_time") or "",
                        "round": x.get("round"), "ord": _season_order(day, month)}
                if bucket is results:
                    item["homeScore"], item["awayScore"] = x.get("home_result"), x.get("away_result")
                bucket.append(item)
    seen, uniq = set(), []     # the results feed can list the same match twice
    for r in results:
        k = (r["home"], r["away"], r["day"], r["month"])
        if k not in seen:
            seen.add(k)
            uniq.append(r)
    return uniq, upcoming


def _fetch_standings(comp):
    """-> [{club, played, points}] in table order."""
    if comp == "women":
        return fetch_women_standings()
    cid = _men_competition_id()
    rows = sorted(_fetch_json(f"{MEN_API}/pool-standing/{cid}").get("data", []), key=lambda r: r.get("position") or 99)
    return [{"club": r.get("name") or "", "played": str(r.get("games", "")), "points": str(r.get("points", "")),
             "w": str(r.get("wins", "")), "d": str(r.get("draws", "")), "l": str(r.get("losses", ""))} for r in rows]


def _snapshot(d):
    return {
        "schedule": {f"{m['home']}|{m['away']}|{m['round']}": f"{m['day']}/{m['month']} {m['time']}" for m in d.get("upcoming", [])},
        "results": {f"{m['home']}|{m['away']}|{m['day']}/{m['month']}": f"{m.get('homeScore')}-{m.get('awayScore')}" for m in d.get("results", [])},
        "standings": {r["club"]: f"{r['played']}/{r['points']}" for r in d.get("standings", [])},
    }


def _diff_counts(old, new):
    out = {}
    for part in ("schedule", "results", "standings"):
        a, b = old.get(part, {}), new.get(part, {})
        out[part] = sum(1 for k in set(a) | set(b) if a.get(k) != b.get(k))
    return out


def _save_site():
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        tmp = SITE_FILE + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(site_data, fh)
        os.replace(tmp, SITE_FILE)
    except OSError:
        pass


def refresh_comp(comp):
    """Fetch everything for one competition into the store. Each part keeps its old value if its fetch fails."""
    with refresh_locks[comp]:
        now = int(time.time())
        with site_lock:
            old = dict(site_data.get(comp) or {})
        new, errors = dict(old), []
        try:
            new["results"], new["upcoming"] = _fetch_matches(comp)
            new["fetchedAt"] = now
        except Exception as err:
            errors.append(f"uitslagen/schema: {err}")
        try:
            new["standings"] = _fetch_standings(comp)
        except Exception as err:
            errors.append(f"stand: {err}")
        new["checkedAt"] = now
        if errors:
            new["error"] = "; ".join(errors)[:300]
        else:
            new.pop("error", None)
        if old.get("results") is not None or old.get("upcoming") is not None:
            counts = _diff_counts(_snapshot(old), _snapshot(new))
            if any(counts.values()):
                new["changedAt"] = now
                new["changes"] = counts
        with site_lock:
            site_data[comp] = new
            _save_site()
        return new


def get_comp_data(comp, force=False):
    """The stored data for a competition; fetches it first when forced, missing, or really stale."""
    with site_lock:
        d = site_data.get(comp) or {}
    stale = time.time() - d.get("fetchedAt", 0) > MONITOR_INTERVAL * 2
    if force or stale or (not d.get("results") and not d.get("upcoming")):
        d = refresh_comp(comp)
    if not d.get("results") and not d.get("upcoming"):
        raise RuntimeError(d.get("error") or "geen data beschikbaar")
    return d


_MONTH_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
_DAY_EN = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _en_date_label(m):
    """'Sat 3 Oct' — the format the site shows (the editor localizes it)."""
    today = datetime.now()
    start = today.year if today.month >= 8 else today.year - 1
    year = start if m["month"] >= 8 else start + 1
    try:
        wd = _DAY_EN[datetime(year, m["month"], m["day"]).weekday()]
    except ValueError:
        wd = ""
    return f"{wd} {m['day']} {_MONTH_EN[m['month'] - 1]}".strip()


# club name (as the feeds write it) -> club code, to join the results feed with the standings feed (their names differ)
CLUB_ALIASES = {
    "men": {"SAB": ["bocholt"], "IZE": ["izegem"], "EUP": ["eupen"], "HCS": ["sprimont"], "BEV": ["bevo"], "PEL": ["pelt"],
            "BWH": ["hercules", "whc"], "DFS": ["arnhem"], "HUP": ["hurry"], "HCV": ["vise"], "HVA": ["aalsmeer", "royalfloraholland"],
            "HUB": ["hubo"], "VOL": ["volendam"], "TAC": ["tachos", "mossel", "witte ster"]},
    "women": {"DSVD": ["dsvd", "aqqo"], "E&O": ["misker", "oosting"], "FOR": ["foreholte"], "KWI": ["kwiek"], "MHV": ["m.h.v"],
              "PSV": ["hypotheekvisie", "eindhoven"], "QUI": ["quintus"], "SEW": ["westfriesland"], "V&L": ["geonius"],
              "VEN": ["venlo", "cabooter"], "VOC": ["ruitenheer"], "VOL": ["volendam"], "VZV": ["juro"], "WPK": ["westlandia"]},
}


def _club_code(comp, name):
    n = unicodedata.normalize("NFD", name or "")
    n = "".join(ch for ch in n if not unicodedata.combining(ch)).lower()
    for code, words in CLUB_ALIASES[comp].items():
        if any(w in n for w in words):
            return code
    return None


def _group_matchdays(comp, results):
    """Results grouped into matchdays, oldest first: [(key, [results])]. Men: by round; women: by consecutive dates."""
    by_round = comp == "men" and all(r.get("round") is not None for r in results)
    groups = {}
    if by_round:
        for r in results:
            groups.setdefault(("r", r["round"]), []).append(r)
    else:
        cluster, last = 0, None
        for r in sorted(results, key=lambda x: x["ord"]):
            if last is not None and r["ord"] - last > 1:
                cluster += 1
            last = r["ord"]
            groups.setdefault(("d", cluster), []).append(r)
    return sorted(groups.items(), key=lambda kv: max(x["ord"] for x in kv[1]))


def compute_movers(comp, since=0, force=False):
    """The table before the chosen matchday and the position changes since then.
    The results are grouped into matchdays (men: by round, women: by consecutive dates); `since` counts back from the latest
    matchday (0 = latest). The earlier table = current table minus the results of that matchday and everything after it
    (win = 2 points, draw = 1)."""
    d = get_comp_data(comp, force=force)
    standings = d.get("standings") or []
    results = [r for r in d.get("results", []) if r.get("homeScore") is not None and r.get("awayScore") is not None]
    if not standings or not results:
        raise RuntimeError("geen stand of uitslagen beschikbaar")
    days = _group_matchdays(comp, results)
    clusters = []
    for idx, (key, items) in enumerate(days):
        a, b = min(items, key=lambda x: x["ord"]), max(items, key=lambda x: x["ord"])
        clusters.append({"id": idx, "round": key[1] if key[0] == "r" else None, "matches": len(items),
                         "from": {"day": a["day"], "month": a["month"]}, "to": {"day": b["day"], "month": b["month"]}})
    since = max(0, min(int(since or 0), len(clusters) - 1))
    sel = len(clusters) - 1 - since
    dropped = [r for i, (_k, items) in enumerate(days) if i >= sel for r in items]
    kept = [r for i, (_k, items) in enumerate(days) if i < sel for r in items]

    def num(v):
        try:
            return int(float(v))
        except (TypeError, ValueError):
            return 0

    cur = []
    for i, row in enumerate(standings):
        cur.append({"club": row["club"], "code": _club_code(comp, row["club"]), "pos": i + 1,
                    "points": num(row.get("points")), "played": num(row.get("played"))})
    pts, played, gd = {}, {}, {}
    for r in cur:
        pts[r["code"]], played[r["code"]] = r["points"], r["played"]
    for r in dropped:                                  # take the dropped matchdays back out of the table
        h, a = _club_code(comp, r["home"]), _club_code(comp, r["away"])
        hs, as_ = num(r["homeScore"]), num(r["awayScore"])
        for code, mine, theirs in ((h, hs, as_), (a, as_, hs)):
            if code in pts:
                pts[code] -= 2 if mine > theirs else 1 if mine == theirs else 0
                played[code] -= 1
    for r in kept:
        h, a = _club_code(comp, r["home"]), _club_code(comp, r["away"])
        hs, as_ = num(r["homeScore"]), num(r["awayScore"])
        gd[h] = gd.get(h, 0) + hs - as_
        gd[a] = gd.get(a, 0) + as_ - hs
    # Tie-break on goal difference only when that reproduces the site's current order; otherwise teams level on points keep
    # their current relative order (no position change is claimed that the data cannot support).
    gd_all = {}
    for r in results:
        h, a = _club_code(comp, r["home"]), _club_code(comp, r["away"])
        hs, as_ = num(r["homeScore"]), num(r["awayScore"])
        gd_all[h] = gd_all.get(h, 0) + hs - as_
        gd_all[a] = gd_all.get(a, 0) + as_ - hs
    gd_rule = [r["code"] for r in sorted(cur, key=lambda r: (-r["points"], -gd_all.get(r["code"], 0), r["pos"]))] == [r["code"] for r in cur]
    order = sorted(cur, key=lambda r: (-pts.get(r["code"], 0), -gd.get(r["code"], 0) if gd_rule else 0, r["pos"]))
    prev_pos = {r["code"]: i + 1 for i, r in enumerate(order)}
    rows = []
    for r in cur:
        pp = prev_pos.get(r["code"]) if r["code"] else None
        rows.append({**r, "prevPos": pp, "delta": (pp - r["pos"]) if pp else 0,
                     "prevPoints": pts.get(r["code"]), "prevPlayed": played.get(r["code"])})
    return {"comp": comp, "clusters": clusters, "selected": sel, "since": since, "goalDiffRule": gd_rule, "rows": rows,
            "fetchedAt": d.get("fetchedAt")}


# ---------------------------------------------------------------------------
# The standings per week. Every week's table is kept (the week = the ISO week of the latest played match, so a Monday
# still belongs to the weekend before), the Ranking graphics use it for the up/down arrows. Saved automatically after
# every check of the sites, and on request; the first time the weeks before are worked out from the results.
# ---------------------------------------------------------------------------
HISTORY_FILE = os.path.join(DATA_DIR, "standings_history.json")
history_lock = threading.Lock()
HISTORY_KEEP = 80


def _history_load():
    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            h = json.load(f)
        return h if isinstance(h, dict) else {}
    except (OSError, ValueError):
        return {}


def _history_save(h):
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = HISTORY_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(h, f)
    os.replace(tmp, HISTORY_FILE)


def _iso_week(day):
    iso = day.isocalendar()
    return "%d-W%02d" % (iso[0], iso[1])


def _match_date(m):
    try:
        return datetime(_season_year(m["month"]), m["month"], m["day"]).date()
    except (ValueError, KeyError, TypeError):
        return None


def _int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def _standing_rows(comp, d):
    rows = []
    for i, row in enumerate(d.get("standings") or []):
        code = _club_code(comp, row.get("club"))
        if code:
            rows.append({"code": code, "club": row.get("club"), "pos": i + 1, "played": _int(row.get("played")), "points": _int(row.get("points"))})
    return rows


def snapshot_standings(comp, d=None, manual=False):
    """Stores the current table under the week of the latest played match (replacing that week's earlier save)."""
    d = d or get_comp_data(comp)
    rows = _standing_rows(comp, d)
    played = [x for x in (_match_date(m) for m in d.get("results", []) if m.get("homeScore") is not None) if x]
    if not rows or not played:
        return None
    last = max(played)
    week = _iso_week(last)
    with history_lock:
        h = _history_load()
        weeks = h.setdefault(comp, {})
        cur = weeks.get(week)
        if cur and cur.get("rows") == rows and not (manual and not cur.get("manual")):
            return cur
        snap = {"week": week, "asOf": last.isoformat(), "savedAt": int(time.time()), "manual": bool(manual or (cur and cur.get("manual"))), "rows": rows}
        weeks[week] = snap
        for old in sorted(weeks)[:-HISTORY_KEEP]:
            weeks.pop(old, None)
        _history_save(h)
        return snap


def _backfill_history(comp):
    """Works out the tables of the weeks before from the results (once per competition), so there is something to compare with."""
    with history_lock:
        h = _history_load()
        if h.get("_backfilled", {}).get(comp):
            return
    added = {}
    try:
        for since in range(0, 6):
            mv = compute_movers(comp, since)
            sel = mv["selected"]
            if sel < 1:
                break
            prev_cluster = mv["clusters"][sel - 1]
            day = _match_date({"day": prev_cluster["to"]["day"], "month": prev_cluster["to"]["month"]})
            if not day:
                continue
            order = sorted([r for r in mv["rows"] if r.get("prevPos")], key=lambda r: r["prevPos"])
            rows = [{"code": r["code"], "club": r["club"], "pos": r["prevPos"], "played": r["prevPlayed"], "points": r["prevPoints"]} for r in order if r.get("code")]
            if rows:
                added.setdefault(_iso_week(day), {"week": _iso_week(day), "asOf": day.isoformat(), "savedAt": int(time.time()), "manual": False, "reconstructed": True, "rows": rows})
    except Exception:
        pass
    with history_lock:
        h = _history_load()
        weeks = h.setdefault(comp, {})
        for wk, snap in added.items():
            weeks.setdefault(wk, snap)
        h.setdefault("_backfilled", {})[comp] = True
        _history_save(h)


def standings_history(comp):
    try:
        snapshot_standings(comp)
    except Exception:
        pass
    _backfill_history(comp)
    with history_lock:
        weeks = _history_load().get(comp, {})
    return [weeks[k] for k in sorted(weeks, reverse=True)]


# ---------------------------------------------------------------------------
# Stream dashboard (stream.html): a full-screen page for a live stream that shows, relative to the kick-off of a match,
# the other results, the standings, a big title and then nothing (clean). Men only. The planning is stored here (stream.json).
# (In handball there is no kick-off: it is the throw-off. Variable names still say kickoff.)
# ---------------------------------------------------------------------------
STREAM_FILE = os.path.join(DATA_DIR, "stream.json")
STREAM_SCENES = ("round", "results", "h2h", "standings", "title", "form", "schedule", "clean")
STREAM_DEFAULT = {
    "match": {"mode": "auto", "comp": "men", "home": "", "away": "", "day": 0, "month": 0},   # auto: the next match to start (men only)
    "segments": [{"from": 30, "scene": "round"}, {"from": 22, "scene": "h2h"}, {"from": 15, "scene": "standings"},
                 {"from": 5, "scene": "title"}, {"from": 3, "scene": "clean"}],
    # option: the title all the way from `start` to `end` minutes before the start, cycling through `scenes` every `every` minutes
    # (`seconds` per slide); after `end` the steps above (title, then clean) apply as usual
    "cycle": {"on": False, "start": 30, "end": 5, "every": 5, "seconds": 30, "scenes": ["round", "h2h", "standings"]},
    "rotate": 12,          # seconds per page when a scene has more than fits
    "graceMin": 20,        # auto mode keeps a match selected this long after its kick-off
    "theme": "transparent",  # transparent (graphics over the live picture) | solid (with a background colour)
}


def _clean_stream_config(raw):
    raw = raw if isinstance(raw, dict) else {}
    d = json.loads(json.dumps(STREAM_DEFAULT))
    m = raw.get("match") if isinstance(raw.get("match"), dict) else {}
    d["match"]["mode"] = "manual" if m.get("mode") == "manual" else "auto"
    d["match"]["comp"] = "men"        # the stream dashboard is for the men's competition only
    for k in ("home", "away"):
        d["match"][k] = re.sub(r"[^A-Za-z0-9&.\- ]", "", str(m.get(k) or ""))[:40]
    for k, lo, hi in (("day", 0, 31), ("month", 0, 12)):
        try:
            d["match"][k] = max(lo, min(hi, int(m.get(k) or 0)))
        except (TypeError, ValueError):
            pass
    segs = []
    for x in (raw.get("segments") if isinstance(raw.get("segments"), list) else d["segments"])[:10]:
        if isinstance(x, dict) and x.get("scene") in STREAM_SCENES:
            try:
                segs.append({"from": max(0, min(240, int(x.get("from")))), "scene": x["scene"]})
            except (TypeError, ValueError):
                pass
    if segs:
        d["segments"] = sorted(segs, key=lambda x: -x["from"])
    cy = raw.get("cycle") if isinstance(raw.get("cycle"), dict) else {}
    dc = d["cycle"]
    dc["on"] = cy.get("on") is True
    for k, lo, hi in (("start", 2, 240), ("end", 0, 239), ("every", 1, 60), ("seconds", 5, 120)):
        try:
            dc[k] = max(lo, min(hi, int(cy.get(k, dc[k]))))
        except (TypeError, ValueError):
            pass
    dc["end"] = min(dc["end"], dc["start"] - 1)
    sc = [x for x in (cy.get("scenes") if isinstance(cy.get("scenes"), list) else dc["scenes"]) if x in STREAM_SCENES and x not in ("clean", "title")]
    dc["scenes"] = sc[:6] or ["round", "h2h", "standings"]
    for k, lo, hi in (("rotate", 4, 60), ("graceMin", 0, 180)):
        try:
            d[k] = max(lo, min(hi, int(raw.get(k, d[k]))))
        except (TypeError, ValueError):
            pass
    d["theme"] = raw.get("theme") if raw.get("theme") in ("solid", "transparent") else d["theme"]
    return d


def stream_config():
    try:
        with open(STREAM_FILE, "r", encoding="utf-8") as f:
            return _clean_stream_config(json.load(f))
    except (OSError, ValueError):
        return _clean_stream_config({})


def _ams_now_parts(ts):
    try:
        from zoneinfo import ZoneInfo
        return datetime.fromtimestamp(ts, ZoneInfo("Europe/Amsterdam"))
    except Exception:
        return datetime.fromtimestamp(ts)


def _kickoff_epoch(day, month, hhmm, now=None):
    """Unix time of a kick-off given as day, month and 'HH:MM' in Dutch local time (the year is inferred)."""
    mt = re.match(r"^(\d{1,2})[:.](\d{2})", hhmm or "")
    if not mt or not day or not month:
        return None
    now = now or time.time()
    year = _ams_now_parts(now).year
    for y in (year, year + 1, year - 1):
        try:
            naive = datetime(y, month, day, int(mt.group(1)), int(mt.group(2)))
        except ValueError:
            continue
        try:
            from zoneinfo import ZoneInfo
            ts = naive.replace(tzinfo=ZoneInfo("Europe/Amsterdam")).timestamp()
        except Exception:
            ts = naive.timestamp()
        if abs(ts - now) < 200 * 86400:
            return ts
    return None


def _clean_club(name):
    return re.sub(r"\s+(HS|DS)\d+\s*$", "", name or "").strip()


def stream_matches(comps=("men",)):
    """Upcoming matches (and the ones that started less than a day ago) of the men's competition, by start time."""
    out, now = [], time.time()
    for comp in comps:
        try:
            d = get_comp_data(comp)
        except Exception:
            continue
        for m in d.get("upcoming", []):
            ko = _kickoff_epoch(m.get("day"), m.get("month"), m.get("time"), now)
            out.append({"comp": comp, "home": _clean_club(m["home"]), "away": _clean_club(m["away"]),
                        "homeCode": _club_code(comp, m["home"]), "awayCode": _club_code(comp, m["away"]),
                        "day": m["day"], "month": m["month"], "time": m.get("time") or "", "round": m.get("round"),
                        "kickoff": ko, "ord": m.get("ord", 0)})
    out = [m for m in out if m["kickoff"] is None or m["kickoff"] > now - 86400]
    out.sort(key=lambda m: (m["kickoff"] if m["kickoff"] is not None else 9e12, m["ord"]))
    return out


def _pick_match(cfg, query):
    """The match the stream is about: ?comp=&home=&away= wins, then a manual choice, else the next kick-off."""
    now = time.time()
    mm = dict(cfg["match"])
    if query.get("home") and query.get("away"):
        mm = {"mode": "manual", "comp": "men", "home": query["home"][0], "away": query["away"][0], "day": 0, "month": 0}
    if mm["mode"] == "manual":
        cands = [m for m in stream_matches()
                 if m["homeCode"] == mm["home"] and m["awayCode"] == mm["away"] or (m["home"] == mm["home"] and m["away"] == mm["away"])]
        if mm.get("day"):
            cands = [m for m in cands if m["day"] == mm["day"] and (not mm.get("month") or m["month"] == mm["month"])]
        return cands[0] if cands else None
    grace = cfg["graceMin"] * 60
    for m in stream_matches():
        if m["kickoff"] is not None and m["kickoff"] + grace >= now:
            return m
    return None


def stream_state(query):
    cfg = stream_config()
    match = _pick_match(cfg, query)
    state = {"now": int(time.time() * 1000), "config": cfg, "match": match}
    if not match:
        return state
    comp = match["comp"]
    d = get_comp_data(comp)
    results = [r for r in d.get("results", []) if r.get("homeScore") is not None and r.get("awayScore") is not None]
    days = _group_matchdays(comp, results)
    latest = days[-1][1] if days else []
    label = None
    if days:
        a, b = min(latest, key=lambda x: x["ord"]), max(latest, key=lambda x: x["ord"])
        label = {"round": days[-1][0][1] if days[-1][0][0] == "r" else None, "from": {"day": a["day"], "month": a["month"]}, "to": {"day": b["day"], "month": b["month"]}}

    def res_row(r):
        return {"home": _clean_club(r["home"]), "away": _clean_club(r["away"]), "homeCode": _club_code(comp, r["home"]),
                "awayCode": _club_code(comp, r["away"]), "homeScore": r["homeScore"], "awayScore": r["awayScore"], "day": r["day"], "month": r["month"]}

    state["matchday"] = label
    state["results"] = [res_row(r) for r in sorted(latest, key=lambda x: x["ord"])]
    form = {}
    for r in sorted(results, key=lambda x: x["ord"]):                      # last 5 results per club, oldest first
        for code, mine, theirs in ((_club_code(comp, r["home"]), r["homeScore"], r["awayScore"]), (_club_code(comp, r["away"]), r["awayScore"], r["homeScore"])):
            if code:
                form.setdefault(code, []).append({"res": "W" if mine > theirs else "D" if mine == theirs else "L", "gf": mine, "ga": theirs,
                                                  "opp": _club_code(comp, r["away"] if code == _club_code(comp, r["home"]) else r["home"])})
    state["form"] = {k: v[-5:] for k, v in form.items()}
    state["standings"] = [dict(x, code=_club_code(comp, x["club"]), name=_clean_club(x["club"]), pos=i + 1)
                          for i, x in enumerate(d.get("standings") or [])]
    day = [m for m in stream_matches((comp,)) if m["day"] == match["day"] and m["month"] == match["month"]]
    state["schedule"] = day

    # the whole round of this match: played ones with their score, the rest with the kick-off time
    def rm(m, played):
        return {"home": _clean_club(m["home"]), "away": _clean_club(m["away"]), "homeCode": _club_code(comp, m["home"]),
                "awayCode": _club_code(comp, m["away"]), "day": m["day"], "month": m["month"], "time": m.get("time") or "",
                "played": played, "homeScore": m.get("homeScore") if played else None, "awayScore": m.get("awayScore") if played else None,
                "ord": m.get("ord", 0), "round": m.get("round")}
    pool = [rm(m, True) for m in d.get("results", []) if m.get("homeScore") is not None] + [rm(m, False) for m in d.get("upcoming", [])]
    me_ord = _season_order(match["day"], match["month"])
    if comp == "men" and match.get("round") is not None:
        rnd = [m for m in pool if m["round"] == match["round"]]
    else:
        near, last = [], None
        for m in sorted(pool, key=lambda x: x["ord"]):
            if last is None or m["ord"] - last > 1:
                near.append([])
            near[-1].append(m)
            last = m["ord"]
        rnd = next((g for g in near if any(x["ord"] == me_ord for x in g)), [])
    rnd.sort(key=lambda x: (x["ord"], x["time"] or "99:99"))
    for m in rnd:
        m["me"] = m["homeCode"] == match["homeCode"] and m["awayCode"] == match["awayCode"]
    state["round"] = {"round": match.get("round"), "matches": rnd}

    # previous meeting of the two clubs this season (most recent first)
    meet = None
    for r in sorted(results, key=lambda x: -x["ord"]):
        pair = {_club_code(comp, r["home"]), _club_code(comp, r["away"])}
        if pair == {match["homeCode"], match["awayCode"]}:
            meet = res_row(r)
            break
    state["meeting"] = meet
    return state


def legacy_results(d):
    return [{"teamA": m["home"], "teamB": m["away"], "scoreA": m["homeScore"], "scoreB": m["awayScore"], "date": _en_date_label(m)}
            for m in d.get("results", []) if m.get("homeScore") is not None]


def club_code(comp, name):
    """The club code of the thumbnail API (the same as the tag codes in admin) for a team name from the feeds."""
    return _club_code(comp, name)


def _season_year(month):
    now = datetime.now()
    start = now.year if now.month >= 8 else now.year - 1
    return start if month >= 8 else start + 1


def legacy_schedule(d, comp=None):
    out = []
    for played, items in ((True, d.get("results", [])), (False, d.get("upcoming", []))):
        for m in items:
            f = {"home": m["home"], "away": m["away"], "day": m["day"], "month": m["month"], "time": m["time"], "played": played}
            if comp:
                f["homeCode"], f["awayCode"] = club_code(comp, m["home"]), club_code(comp, m["away"])
            if m.get("round") is not None:
                f["round"] = m["round"]
            out.append(f)
    return out


def public_sync_status():
    with site_lock:
        return {"interval": MONITOR_INTERVAL,
                "status": {c: {k: v for k, v in d.items() if k in ("checkedAt", "fetchedAt", "changedAt", "changes", "error")}
                           for c, d in site_data.items()}}


def _monitor_loop():
    try:
        with open(SITE_FILE) as fh:
            loaded = json.load(fh)
        for c in ("men", "women"):
            site_data[c] = loaded.get(c, {})
    except (OSError, ValueError):
        pass
    time.sleep(5)
    while True:
        for comp in ("men", "women"):
            try:
                refresh_comp(comp)
                snapshot_standings(comp)
            except Exception:
                pass
        # then get today's planned assets ready (preview + pre-filled data) in the background
        threading.Thread(target=lambda: (time.sleep(2), warm_previews()), daemon=True).start()
        time.sleep(MONITOR_INTERVAL)



# ---------------------------------------------------------------------------
# Server-side thumbnail rendering. The drawing code lives in the browser (canvas), so a real headless browser
# (Playwright, already in the Docker image) opens the app once, keeps it open, and calls window.ThumbAPI.render(...).
# One worker thread owns the browser (Playwright's sync API is bound to its thread); requests queue up behind it.
# Locally, set THUMB_BROWSER_CHANNEL=chrome to use the installed Google Chrome instead of Playwright's own Chromium.
# ---------------------------------------------------------------------------
class RendererBusy(Exception):
    pass


class RendererUnavailable(Exception):
    pass


class ThumbError(Exception):
    """A problem with the request (unknown club, bad date, ...): shown to the caller as a 400."""


# Sites that may call /api/thumbnail from the browser (CORS). Comma separated, * wildcards allowed; add more with the
# THUMB_CORS_ORIGINS environment variable (e.g. the LiveDirector address).
CORS_ORIGINS = [o.strip() for o in ("https://admin.bytomorrow.nl," + os.environ.get("THUMB_CORS_ORIGINS", "")).split(",") if o.strip()]


def cors_allowed(origin):
    import fnmatch
    return any(fnmatch.fnmatchcase(origin.lower(), o.lower()) for o in CORS_ORIGINS)


# The browser of the renderer is closed after this many seconds without work (THUMB_IDLE_SECONDS=0 keeps it open).
THUMB_IDLE_SECONDS = float(os.environ.get("THUMB_IDLE_SECONDS", 120)) or None


class ThumbRenderer:
    MAX_PENDING = 6

    def __init__(self):
        self.jobs = queue.Queue()
        self.lock = threading.Lock()
        self.pending = 0
        self.thread = None
        self.unavailable = None

    def render(self, params, timeout=120, op="thumb"):
        if self.unavailable:
            raise RendererUnavailable(self.unavailable)
        with self.lock:
            if self.pending >= self.MAX_PENDING:
                raise RendererBusy("te druk: probeer het over een paar seconden opnieuw")
            self.pending += 1
            if self.thread is None:
                self.thread = threading.Thread(target=self._run, daemon=True)
                self.thread.start()
        job = {"params": params, "op": op, "done": threading.Event(), "result": None, "error": None}
        self.jobs.put(job)
        try:
            if not job["done"].wait(timeout):
                raise RendererUnavailable("renderen duurde te lang")
        finally:
            with self.lock:
                self.pending -= 1
        if job["error"]:
            raise job["error"]
        return job["result"]

    def _open(self):
        from playwright.sync_api import sync_playwright
        pw = sync_playwright().start()
        kw = {"args": ["--no-sandbox", "--disable-dev-shm-usage"]}
        if os.environ.get("THUMB_BROWSER_CHANNEL"):
            kw["channel"] = os.environ["THUMB_BROWSER_CHANNEL"]
        browser = pw.chromium.launch(**kw)
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.set_extra_http_headers({"X-BT-Internal": auth.INTERNAL_KEY})      # the login does not apply to our own renderer
        page.goto(f"http://127.0.0.1:{PORT}/?thumbapi=1", wait_until="load", timeout=60000)
        page.wait_for_function("window.ThumbAPI !== undefined", timeout=60000)
        page.evaluate("() => window.ThumbAPI.ready")
        return pw, browser, page

    @staticmethod
    def _close(pw, browser):
        for closer in (lambda: browser and browser.close(), lambda: pw and pw.stop()):
            try:
                closer()
            except Exception:
                pass

    def _run(self):
        pw = browser = page = None
        while True:
            try:
                job = self.jobs.get(timeout=THUMB_IDLE_SECONDS if page is not None else None)
            except queue.Empty:
                # nothing to render for a while: give the memory back (Chromium with the app open takes 500+ MB);
                # the next request starts it again, which costs a few seconds
                self._close(pw, browser)
                pw = browser = page = None
                continue
            try:
                if page is None:
                    try:
                        pw, browser, page = self._open()
                    except ImportError:
                        self.unavailable = "Playwright is niet geïnstalleerd op deze server"
                        raise RendererUnavailable(self.unavailable)
                    except Exception as err:
                        self._close(pw, browser)
                        pw = browser = page = None
                        raise RendererUnavailable(f"browser starten mislukt: {err}")
                if job["op"] == "describe":
                    job["result"] = page.evaluate("() => window.ThumbAPI.describe()")
                elif job["op"] == "asset":
                    # an asset preview drives the editor itself: start from a fresh page every time
                    page.goto(f"http://127.0.0.1:{PORT}/?thumbapi=1", wait_until="load", timeout=60000)
                    page.wait_for_function("window.AssetAPI !== undefined", timeout=60000)
                    job["result"] = page.evaluate("p => window.AssetAPI.render(p)", job["params"])
                else:
                    job["result"] = page.evaluate("p => window.ThumbAPI.render(p)", job["params"])
            except RendererUnavailable as err:
                job["error"] = err
            except Exception as err:
                msg = str(err)
                m = re.search(r"(?:ThumbAPI|AssetAPI): ([^\n]*)", msg)
                if m:
                    job["error"] = ThumbError(m.group(1).strip())
                else:
                    job["error"] = RuntimeError(msg.splitlines()[0][:300] if msg else "renderen mislukt")
                    self._close(pw, browser)       # start from a clean browser next time
                    pw = browser = page = None
            finally:
                job["done"].set()


RENDERER = ThumbRenderer()
THUMB_DOC = None   # the API description, rendered once by the browser and kept


# ---------------------------------------------------------------------------
# "Uitgelicht": previews of the assets in the weekly planning, and a log of what is used when.
# ---------------------------------------------------------------------------
PREVIEW_ASSETS = {"movers", "results", "schedule", "ranking", "match", "matchresult", "prediction", "headtohead", "playerweek", "topscorer", "nowlive"}
PREVIEW_TTL = 20 * 60
preview_cache = {}               # (asset, comp, format) -> (time, webp bytes)
preview_locks = {}
preview_locks_guard = threading.Lock()
# weekday (0 = Monday) -> the assets of that day's planning; warmed up in the background so a click shows data at once
WEEK_PLAN = {
    5: [("results", "story"), ("prediction", "story")],
    6: [("matchresult", "story"), ("ranking", "story")],
    0: [("results", "post"), ("results", "story")],
    1: [("playerweek", "post"), ("ranking", "post")],
    2: [("schedule", "story"), ("schedule", "post")],
    3: [("match", "story"), ("headtohead", "story")],
    4: [("match", "story"), ("headtohead", "story")],
}


def get_preview(asset, comp, fmt, fresh=False):
    key = (asset, comp, fmt)
    with preview_locks_guard:
        lock = preview_locks.setdefault(key, threading.Lock())
    with lock:
        hit = preview_cache.get(key)
        if hit and not fresh and time.time() - hit[0] < PREVIEW_TTL:
            return hit[1], int(time.time() - hit[0])
        result = RENDERER.render({"asset": asset, "comp": comp, "format": fmt}, timeout=90, op="asset")
        data = base64.b64decode(result["dataUrl"].split(",", 1)[1])
        preview_cache[key] = (time.time(), data)
        return data, 0


DAY_WEEKDAYS = {"za": [5], "zo": [6], "ma": [0], "di": [1], "wo": [2], "dovr": [3, 4]}
PLAN_MIN_DAYS = 2            # an asset must have been used on at least this many different days of that weekday group to count
PLAN_HALF_LIFE_DAYS = 28.0   # recent use counts more than old use
PLAN_WINDOW_DAYS = 120
USE_WEIGHT = {"open": 1.0, "export": 3.0}


def _day_key(wd):
    for key, wds in DAY_WEEKDAYS.items():
        if wd in wds:
            return key
    return None


def _dash_settings():
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            return json.load(f).get("dash") or {}
    except (OSError, ValueError, TypeError):
        return {}


def _manual_plan():
    """Per day group the [asset, format] list from the settings page (dash.plan), else the built-in WEEK_PLAN."""
    saved = _dash_settings().get("plan") or {}
    plan = {}
    for key, wds in DAY_WEEKDAYS.items():
        items = []
        if isinstance(saved.get(key), list):
            items = [(a, f) for a, f in (tuple(x) for x in saved[key] if isinstance(x, (list, tuple)) and len(x) == 2)
                     if a in PREVIEW_ASSETS and f in ("story", "post", "")]
        plan[key] = items or list(WEEK_PLAN.get(wds[0], []))
    return plan


def _local_day(ts):
    """(date, weekday) of a unix time in Dutch local time."""
    try:
        from zoneinfo import ZoneInfo
        d = datetime.fromtimestamp(ts, ZoneInfo("Europe/Amsterdam"))
    except Exception:
        d = datetime.fromtimestamp(ts)
    return d.date(), d.weekday()


def learned_plan(now=None):
    """What is really used per weekday group, from the usage log: {key: [{asset, format, score, days}] best first}.
    One day counts once per asset (an export outweighs an open); recent days count more than old ones."""
    now = now or time.time()
    best = {}                                  # (key, asset, fmt, date) -> weight of that day
    for e in _usage_read():
        t, asset, action = e.get("t"), e.get("asset"), e.get("action", "open")
        if not isinstance(t, (int, float)) or asset not in PREVIEW_ASSETS or e.get("comp") not in ("men", "women"):
            continue
        w = USE_WEIGHT.get(action)
        age = (now - t) / 86400.0
        if not w or age > PLAN_WINDOW_DAYS or age < 0:
            continue
        day, wd = _local_day(t)
        key = _day_key(wd)
        fmt = e.get("format") if e.get("format") in ("story", "post") else "story"
        k = (key, asset, fmt, day)
        best[k] = max(best.get(k, 0.0), w * 0.5 ** (age / PLAN_HALF_LIFE_DAYS))
    agg = {}
    for (key, asset, fmt, _day), score in best.items():
        a = agg.setdefault((key, asset, fmt), {"score": 0.0, "days": 0})
        a["score"] += score
        a["days"] += 1
    out = {key: [] for key in DAY_WEEKDAYS}
    for (key, asset, fmt), a in agg.items():
        out[key].append({"asset": asset, "format": fmt, "score": round(a["score"], 2), "days": a["days"]})
    for key in out:
        out[key].sort(key=lambda x: (-x["score"], x["asset"]))
    return out


def effective_plan():
    """The planning shown on the dashboard: in 'auto' mode the two most used assets of that weekday (when each has been
    used on at least PLAN_MIN_DAYS days), completed from the fixed planning; in 'manual' mode only the fixed planning."""
    mode = "manual" if _dash_settings().get("planMode") == "manual" else "auto"
    manual, learned = _manual_plan(), learned_plan()
    plan = {}
    for key in DAY_WEEKDAYS:
        picks = []
        if mode == "auto":
            picks = [{"asset": x["asset"], "format": x["format"], "source": "usage", "score": x["score"], "days": x["days"]}
                     for x in learned[key] if x["days"] >= PLAN_MIN_DAYS][:2]
        for asset, fmt in manual[key]:
            if len(picks) >= 2:
                break
            if not any(p["asset"] == asset and p["format"] == (fmt or "story") for p in picks):
                picks.append({"asset": asset, "format": fmt or "story", "source": "fixed"})
        plan[key] = picks
    return {"mode": mode, "plan": plan, "learned": learned, "minDays": PLAN_MIN_DAYS}


def _plan_for_today():
    """Today's [asset, format] list (the effective planning)."""
    key = _day_key(datetime.now().weekday())
    return [(p["asset"], p["format"]) for p in effective_plan()["plan"].get(key, [])]


def warm_previews():
    """Render today's planned assets (both competitions) so the preview and the pre-filled data are ready."""
    if RENDERER.unavailable or RENDERER.pending:
        return
    for asset, fmt in _plan_for_today():
        for comp in ("men", "women"):
            try:
                get_preview(asset, comp, fmt)
            except Exception:
                pass


usage_lock = threading.Lock()
photo_changed = {}               # 'comp:asset:format' -> time of the last photo change (upload, move, removal): the preview is stale after it


def _usage_read():
    try:
        with open(USAGE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def usage_add(entry):
    with usage_lock:
        log = _usage_read()
        log.append(entry)
        log = log[-3000:]
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            tmp = USAGE_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(log, f)
            os.replace(tmp, USAGE_FILE)
        except OSError:
            pass


def usage_summary(limit=40):
    log = _usage_read()
    last, counts = {}, {}
    for e in log:
        k = f"{e.get('comp')}:{e.get('asset')}:{e.get('format') or ''}"
        last.setdefault(k, {})[e.get("action", "open")] = e.get("t")
        counts[k] = counts.get(k, 0) + 1
    return {"recent": log[-limit:][::-1], "last": last, "counts": counts, "photo": dict(photo_changed)}


def _safe_export_name(name):
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name or "")
    return name if EXPORT_NAME_RE.match(name) else None


# ---------------------------------------------------------------------------
# Narrowcasting (narrowcasting.html on a screen): the agenda is filled in by hand on /narrowcasting/beheer and stored here
# (narrowcasting.json); the weather comes from Open-Meteo, fetched by the server (the TV's browser then needs no
# certificates or CORS) and kept for 15 minutes.
# ---------------------------------------------------------------------------
NARROW_FILE = os.path.join(DATA_DIR, "narrowcasting.json")
NARROW_PILLARS = ("productie", "jump", "marketing", "content", "standaard", "navy", "lvl", "shl", "shlw", "hnl", "hhd", "hhh", "nbb", "hnltv", "zwem", "kwpn", "tvv", "futsal", "sibv")
WEATHER_PLACE = {"name": "Veenendaal", "lat": 52.0267, "lon": 5.5583}
_weather = {"at": 0, "data": None}


NARROW_COMPS = ("shl", "shlw", "lvlm", "lvlw", "hnltv")
NARROW_THEMES = ("navy", "blauw", "lichtblauw", "productie", "jump", "marketing", "content", "wit")      # the colour schemes of the guest and meeting slides
NARROW_SLIDES = ("agenda", "featured", "streams_men", "stand_men", "streams_women", "stand_women", "matches", "quote", "slogan", "news1", "news2", "platforms", "instagram", "countdown", "weather", "logo")
NARROW_SPORTS = ("basketbal", "volleybal", "handbal", "voetbal", "tennis", "padel", "hockey", "zwemmen", "hardlopen", "wielrennen", "turnen",
                 "vechtsport", "honkbal", "rugby", "golf", "schaatsen", "skien", "fitness", "roeien", "zeilen", "esports", "finish")


def _clean_narrow(raw):
    raw = raw if isinstance(raw, dict) else {}
    items = []
    def valid_date(v):
        try:
            datetime.strptime(str(v or ""), "%Y-%m-%d")
            return str(v)
        except ValueError:
            return ""
    def hhmm(v):
        v = str(v or "")
        return v if re.match(r"^([01]\d|2[0-3]):[0-5]\d$", v) else ""
    for x in (raw.get("items") if isinstance(raw.get("items"), list) else [])[:300]:
        if not isinstance(x, dict):
            continue
        date = valid_date(x.get("date"))
        if not date:
            continue
        end_date = valid_date(x.get("endDate"))
        if end_date <= date:
            end_date = ""
        all_day = x.get("allDay") is True
        pillars = x.get("pillars") if isinstance(x.get("pillars"), list) else ([x.get("pillar")] if x.get("pillar") else [])
        pillars = [p for i, p in enumerate(pillars) if p in NARROW_PILLARS and p not in pillars[:i]][:4] or ["standaard"]
        items.append({
            "id": re.sub(r"[^A-Za-z0-9_-]", "", str(x.get("id") or ""))[:24] or "i%d" % int(time.time() * 1000 + len(items)),
            "date": date, "endDate": end_date, "time": "" if all_day else hhmm(x.get("time")), "end": "" if all_day else hhmm(x.get("end")),
            "title": str(x.get("title") or "").strip()[:80], "place": str(x.get("place") or "").strip()[:60],
            "pillars": pillars, "sport": x.get("sport") if x.get("sport") in NARROW_SPORTS else "",
            "featured": x.get("featured") is True, "jump": x.get("jump") is not False, "allDay": all_day,
        })
    items.sort(key=lambda i: (i["date"], i["time"] or "00:00", i["title"]))
    show_raw = raw.get("show") if isinstance(raw.get("show"), dict) else {}
    show = {k: show_raw.get(k) is not False for k in NARROW_COMPS}          # which competitions the programme slide shows (default: all)
    mt = raw.get("meeting") if isinstance(raw.get("meeting"), dict) else {}
    def num(v, lo, hi, d):
        try:
            return max(lo, min(hi, int(v)))
        except (TypeError, ValueError):
            return d
    meeting = {"mode": mt.get("mode") if mt.get("mode") in ("slogan", "welcome", "vrijmibo") else "off", "client": str(mt.get("client") or "").strip()[:40],   # meeting mode: the screen shows one slide only
               "bg": num(mt.get("bg"), 0, 10 ** 15, 0), "dim": num(mt.get("dim"), 0, 90, 45),
               "theme": mt.get("theme") if mt.get("theme") in NARROW_THEMES else "navy"}      # bg: version of the background photo of the welcome slide (0 = none), dim: how much darker
    sl_raw = raw.get("slides") if isinstance(raw.get("slides"), dict) else {}
    slides = {k: sl_raw.get(k) is not False for k in NARROW_SLIDES}          # which slides take part in the rotation (default: all)
    hidden = [str(h)[:200] for h in (raw.get("hidden") if isinstance(raw.get("hidden"), list) else [])[:600] if isinstance(h, str)]   # fetched matches that have been deleted from the agenda
    meetings = []                                                           # planned meetings: the screen goes into guest mode by itself from start to end
    today_s = _ams_now_parts(time.time()).strftime("%Y-%m-%d")
    for x in (raw.get("meetings") if isinstance(raw.get("meetings"), list) else [])[:80]:
        if not isinstance(x, dict):
            continue
        date, st, en = valid_date(x.get("date")), hhmm(x.get("start")), hhmm(x.get("end"))
        if not date or not st or date < today_s:
            continue
        if not en or en <= st:
            en = "%02d:%s" % (min(23, int(st[:2]) + 1), st[3:]) if int(st[:2]) < 23 else "23:59"
        meetings.append({"id": re.sub(r"[^A-Za-z0-9_-]", "", str(x.get("id") or ""))[:24] or "g%d" % int(time.time() * 1000 + len(meetings)),
                         "client": str(x.get("client") or "").strip()[:40], "date": date, "start": st, "end": en,
                         "mode": x.get("mode") if x.get("mode") in ("meeting", "welcome", "slogan") else "meeting",
                         "showEnd": x.get("showEnd") is not False, "theme": x.get("theme") if x.get("theme") in NARROW_THEMES else "navy",
                         "label": str(x.get("label") or "").strip()[:24]})              # the word on the slide instead of "Meeting"                  # the end time on the screen can be left out
    meetings.sort(key=lambda m: (m["date"], m["start"], m["client"]))
    vm = raw.get("vrijmibo") if isinstance(raw.get("vrijmibo"), dict) else {}
    vrijmibo = {"enabled": vm.get("enabled") is not False, "start": hhmm(vm.get("start")) or "16:00", "end": hhmm(vm.get("end")) or "18:00",
                "closed": valid_date(vm.get("closed"))}                          # closed: the day on which the vrijmibo was closed by hand      # Friday afternoon drinks: the screen shows only that slide
    if vrijmibo["end"] <= vrijmibo["start"]:
        vrijmibo["end"] = "23:59"
    ig_raw = raw.get("instagram") if isinstance(raw.get("instagram"), dict) else {}
    instagram = {k: (str(ig_raw.get(k) or "").strip() if _ig_feed_ok(str(ig_raw.get(k) or "").strip()) else "") for k in IG_LABELS}          # Behold feed URL per account
    return {"items": items, "show": show, "meeting": meeting, "slides": slides, "hidden": hidden, "instagram": instagram, "meetings": meetings, "vrijmibo": vrijmibo}


def next_meeting(data):
    """The next planned meeting that starts within an hour and a half (the screen shows it as a pop-up, bottom left), or None."""
    now = _ams_now_parts(time.time()).replace(tzinfo=None)
    best = None
    for m in data.get("meetings", []):
        if m["mode"] not in ("meeting", "welcome"):
            continue
        try:
            start = datetime.strptime(m["date"] + " " + m["start"], "%Y-%m-%d %H:%M")
        except ValueError:
            continue
        if now < start <= now + timedelta(minutes=90) and (best is None or start < best[0]):
            best = (start, m)
    if not best:
        return None
    m = best[1]
    return {"client": m["client"], "label": m.get("label", ""), "date": m["date"], "start": m["start"], "mode": m["mode"]}


def vrijmibo_on(data, now):
    """Friday afternoon drinks: on Fridays from the start time (16:00) until the end time, unless something is planned around the start (a planned
    meeting that overlaps the half hour before and after it, or an appointment of the agenda in that time): then there is no vrijmibo that day."""
    vm = data.get("vrijmibo") or {}
    if not vm.get("enabled") or now.weekday() != 4:
        return False
    day, hm = now.strftime("%Y-%m-%d"), now.strftime("%H:%M")
    if vm.get("closed") == day:
        return False
    if not (vm["start"] <= hm < vm["end"]):
        return False
    try:
        st = datetime.strptime(day + " " + vm["start"], "%Y-%m-%d %H:%M")
    except ValueError:
        return False
    lo, hi = st - timedelta(minutes=30), st + timedelta(minutes=30)
    for m in data.get("meetings", []):
        try:
            a = datetime.strptime(m["date"] + " " + m["start"], "%Y-%m-%d %H:%M"); b = datetime.strptime(m["date"] + " " + m["end"], "%Y-%m-%d %H:%M")
        except ValueError:
            continue
        if m["date"] == day and a < hi and b > lo:
            return False
    for it in data.get("items", []):
        if it.get("date") != day or not it.get("time"):
            continue
        try:
            a = datetime.strptime(day + " " + it["time"], "%Y-%m-%d %H:%M")
        except ValueError:
            continue
        if lo <= a < hi:
            return False
    return True


def effective_meeting(data):
    """What the screen shows now: the guest mode that was switched on by hand, else a planned meeting (10 minutes before the start the "soon" notice,
    from the start until the end the meeting itself), else nothing."""
    mt = data["meeting"]
    if mt["mode"] == "vrijmibo":
        return dict(mt, theme="marketing", start=(data.get("vrijmibo") or {}).get("start", "16:00"))
    if mt["mode"] != "off":
        return mt
    now = _ams_now_parts(time.time()).replace(tzinfo=None)
    for m in data.get("meetings", []):
        try:
            start = datetime.strptime(m["date"] + " " + m["start"], "%Y-%m-%d %H:%M")
            end = datetime.strptime(m["date"] + " " + m["end"], "%Y-%m-%d %H:%M")
        except ValueError:
            continue
        base = {"client": m["client"], "bg": mt["bg"], "dim": mt["dim"], "planned": m["id"], "date": m["date"], "start": m["start"], "end": m["end"], "showEnd": m.get("showEnd", True), "theme": m.get("theme", "navy"), "label": m.get("label", "")}
        if start <= now < end:
            return dict(base, mode=m["mode"])
        if m["mode"] in ("meeting", "welcome") and start - timedelta(minutes=10) <= now < start:
            return dict(base, mode="soon", kind=m["mode"])
    if vrijmibo_on(data, now):
        return {"mode": "vrijmibo", "client": "", "bg": 0, "dim": mt["dim"], "theme": "marketing", "start": data["vrijmibo"]["start"]}
    return mt


def narrow_data():
    try:
        with open(NARROW_FILE, "r", encoding="utf-8") as f:
            data = _clean_narrow(json.load(f))
    except (OSError, ValueError):
        data = _clean_narrow({})
    for k, v in IG_DEFAULT_FEEDS.items():                  # an account without its own feed URL uses the built-in one
        if not data["instagram"].get(k):
            data["instagram"][k] = v
    return data


def _season_date(day, month, today):
    """The date (YYYY-MM-DD) of a fixture given as day + month: the year is the one that puts it closest after today."""
    for y in (today.year, today.year + 1, today.year - 1):
        try:
            d = datetime(y, month, day).date()
        except ValueError:
            continue
        if -120 <= (d - today).days <= 245:
            return d.isoformat()
    return ""


def _clean_team(name):
    return re.sub(r"\s+[HD]S\d+$", "", str(name or "")).strip()


def narrow_comp(comp):
    """SHL / SHLW for the screen: the table, the latest results (with club codes for the crests) and the next 7 matches."""
    d = get_comp_data(comp)
    today = _ams_now_parts(time.time()).date()
    results = [r for r in d.get("results", []) if r.get("homeScore") is not None and r.get("awayScore") is not None]
    days = _group_matchdays(comp, results)
    latest = days[-1][1] if days else []
    rnd = days[-1][0][1] if days and days[-1][0][0] == "r" else None
    if len(latest) < 5:                      # a thin matchday (women): show the last 7 results instead
        latest, rnd = sorted(results, key=lambda x: x["ord"])[-7:], None
    res = [{"home": _clean_club(r["home"]), "away": _clean_club(r["away"]), "homeCode": _club_code(comp, r["home"]), "awayCode": _club_code(comp, r["away"]),
            "homeScore": r["homeScore"], "awayScore": r["awayScore"], "day": r["day"], "month": r["month"]} for r in sorted(latest, key=lambda x: x["ord"])]
    st = [dict(x, code=_club_code(comp, x["club"]), name=_clean_club(x["club"]), pos=i + 1) for i, x in enumerate(d.get("standings") or [])]
    try:                                     # the arrows: places gained (+) or lost (-) since the table of the week before (the saved weeks)
        hist = standings_history(comp)
        base = next((h for h in hist if h["week"] != hist[0]["week"]), None) if hist else None
        if base:
            prev = {r["code"]: r["pos"] for r in base["rows"]}
            for row in st:
                if prev.get(row["code"]):
                    row["move"] = prev[row["code"]] - row["pos"]
    except Exception:
        pass
    nxt = []
    for m in sorted(d.get("upcoming", []), key=lambda x: (x.get("ord", 0), x.get("time") or "99:99")):
        date = _season_date(int(m.get("day") or 0), int(m.get("month") or 0), today)
        if date and date >= today.isoformat():
            nxt.append({"home": _clean_club(m["home"]), "away": _clean_club(m["away"]), "homeCode": _club_code(comp, m["home"]),
                        "awayCode": _club_code(comp, m["away"]), "date": date, "time": str(m.get("time") or "")[:5]})
        if len(nxt) == 7:
            break
    return {"standings": st, "results": res, "round": rnd, "next": nxt}


_hnl = {"at": 0, "events": []}


def hnl_events():
    """The livestream agenda of handbalnl.tv: the page carries all its events as JSON (day, time, title, club). Kept for 2 hours."""
    now = time.time()
    if _hnl["events"] and now - _hnl["at"] < 7200:
        return _hnl["events"]
    try:
        req = urllib.request.Request("https://handbalnl.tv/agenda", headers={"User-Agent": "Mozilla/5.0 (ByTomorrow narrowcasting)"})
        with urllib.request.urlopen(req, timeout=20) as res:
            page = res.read().decode("utf-8", "replace")
        m = re.search(r'<script type="application/json" data-agenda-events>(.*?)</script>', page, re.S)
        _hnl["events"] = json.loads(m.group(1)) if m else _hnl["events"]
        _hnl["at"] = now
    except Exception:
        _hnl["at"] = now - 6900           # keep the last events and try again in 5 minutes
    return _hnl["events"]


def _flat(name):
    return re.sub(r"[^a-z0-9]", "", html.unescape(str(name or "")).lower())


_nm = {"at": 0, "data": None}


NOS_FEED = "https://feeds.nos.nl/nossportalgemeen"
_news = {"at": 0, "items": []}
_news_img = {}


def nos_news():
    """The latest sports news of the NOS feed: title, a short summary, the image and when it was published. Kept for 10 minutes."""
    now = time.time()
    if _news["items"] and now - _news["at"] < 600:
        return _news["items"]
    try:
        import xml.etree.ElementTree as ET
        from email.utils import parsedate_to_datetime
        req = urllib.request.Request(NOS_FEED, headers={"User-Agent": "Mozilla/5.0 (ByTomorrow narrowcasting)"})
        with urllib.request.urlopen(req, timeout=20) as res:
            root = ET.fromstring(res.read())
        out = []
        for it in root.iter("item"):
            title = (it.findtext("title") or "").strip()
            desc = re.sub(r"<h2>.*?</h2>", " ", it.findtext("description") or "", flags=re.S)
            para = re.search(r"<p>(.*?)</p>", desc, re.S)
            text = html.unescape(re.sub(r"<[^>]+>", " ", para.group(1) if para else re.sub(r"<[^>]+>", " ", desc)))
            text = re.sub(r"\s+", " ", text).strip()
            if len(text) > 300:                    # never cut mid-sentence: whole sentences up to 300 characters (at least the first)
                sents, text = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'])", text), ""
                for sn in sents:
                    if text and len(text) + 1 + len(sn) > 300:
                        break
                    text = (text + " " + sn).strip()
            enc = it.find("enclosure")
            image = enc.get("url") if enc is not None else ""
            try:
                dt = parsedate_to_datetime(it.findtext("pubDate") or "")
                local = _ams_now_parts(dt.timestamp()).replace(tzinfo=None)
                pub = int(calendar.timegm(local.timetuple()) * 1000)
            except Exception:
                pub = 0
            if title:
                out.append({"title": title, "summary": text, "image": "/api/narrowcasting-img?u=" + urllib.parse.quote(image, safe="") if image else "", "pubWall": pub})
            if len(out) >= 6:
                break
        if out:
            _news["items"], _news["at"] = out, now
    except Exception:
        _news["at"] = now - 300                    # keep the last news and try again in 5 minutes
    return _news["items"]


# ---- platform wall: a snippet of the homepage of every ByTomorrow platform, made fresh once a day ----
PLATFORMS = (
    ("shl", "Super Handball League TV", "https://superhandballeague.tv", "Alle livestreams van de 14 clubs uit de SHL, plus een samenvatting per wedstrijd."),
    ("handbalnl", "HandbalNL TV", "https://handbalnl.tv", "Handbal live en terugkijken: competities, video's en de agenda."),
    ("lvl", "Lotto Volley League TV", "https://watch.lottovolleyleague.be", "De Lotto Volley League live: wedstrijden, highlights en agenda."),
    ("tvv", "Tijd voor Volleyball", "https://tijdvoorvolleybal.nl", "Hier beleef je volleybal het best: wedstrijden en video's."),
    ("sportinbeeld", "Sport in Beeld", "https://sportinbeeld.tv", "Het videoplatform voor sport in jouw regio: live, highlights en samenvattingen."),
    ("knltb", "KNLTB TV", "https://knltb.tv", "Live tennis en padel, instructievideo's en documentaires."),
    ("zwemsport", "Zwemsport TV", "https://zwemsport.tv", "Zwemevenementen live en on demand."),
    ("kwpn", "KWPN TV", "https://kwpn.tv", "KWPN-kampioenschappen en evenementen live bekijken."),
    ("willem2", "Willem II Plus", "https://plus.willem-ii.nl", "Interviews, highlights en meer van Willem II."),
    ("hoofdklasse", "Hoofdklasse Coach", "https://coach.hoofdklasse.com", "Coachplatform voor de Hoofdklasse hockey: wedstrijden en content terugkijken."),
)
PLATFORMS_MANUAL = ("hoofdklasse",)               # behind a login: no screenshot by the server, picture and logo are put by hand in story-generator/assets/platforms/<key>.jpg and <key>-logo.png
PLATFORM_DIR = os.path.join(DATA_DIR, "platforms")
PLATFORM_HOUR = 8                                  # the snippets are made fresh every morning around 08:00 (Dutch time)
_plat_last_manual = [0]
_plat_lock = threading.Lock()

# click "refuse" on a cookie wall, then hide whatever consent window or dark layer is left
_PLAT_CLEAN_JS = """() => {
  var cb = document.querySelector('#CybotCookiebotDialogBodyButtonDecline, #CybotCookiebotDialogBodyLevelButtonLevelOptinDeclineAll');
  if (cb) { try { cb.click(); } catch (e) {} }
  ['CybotCookiebotDialog', 'CybotCookiebotDialogBodyUnderlay', 'CookiebotWidget', 'cmpwrapper', 'cmpbox', 'cmpbox2', 'cmpbox3'].forEach(function (id) { var e = document.getElementById(id); if (e) e.style.display = 'none'; });
  var re = /^(weiger|alles weigeren|alleen noodzakelijk|noodzakelijk|reject|decline|deny|refuse)/i, bs = [].slice.call(document.querySelectorAll('button,a,[role=button],input[type=button]')), i, t;
  for (i = 0; i < bs.length; i++) { t = (bs[i].innerText || bs[i].value || '').trim(); if (re.test(t)) { try { bs[i].click(); } catch (e) {} break; } }
  var vw = innerWidth, vh = innerHeight;
  [].slice.call(document.querySelectorAll('body *')).forEach(function (e) {
    var cs = getComputedStyle(e); if (cs.position !== 'fixed') return;
    var r = e.getBoundingClientRect(), txt = e.innerText || '';
    if ((/cookie|toestemming|consent/i.test(txt) && txt.length < 4000 && r.height > 20) || (r.width >= vw * .9 && r.height >= vh * .9 && txt.trim().length < 5)) e.style.display = 'none';
  });
  [].slice.call(document.querySelectorAll('.cc-window,.cc-banner,.cc-grower')).forEach(function (e) { e.style.display = 'none'; });
  [].slice.call(document.querySelectorAll('div,section,aside,p')).forEach(function (e) {
    var t = e.innerText || '', r = e.getBoundingClientRect();
    if (/cookievoorkeuren|cookie preferences|cookies accepteren|accepteer cookies/i.test(t) && t.length < 700 && r.height < 320 && r.height > 20) e.style.display = 'none';
  });
  document.body.style.overflow = 'auto'; document.documentElement.style.overflow = 'auto';
}"""


# a style that keeps the usual consent windows hidden from the first moment, also when they show up late
_PLAT_HIDE_SCRIPT = """document.addEventListener('DOMContentLoaded', function () {
  var st = document.createElement('style');
  st.textContent = '#cmpwrapper,#cmpbox,.cmpwrapper,#CybotCookiebotDialog,#CybotCookiebotDialogBodyUnderlay,#CookiebotWidget,.cc-window,.cc-banner{display:none!important;visibility:hidden!important}';
  document.head.appendChild(st);
});"""


# bring a slider back to its first slide
_PLAT_FIRST_JS = """() => {
  var q = ['.glide__bullet:first-child', '.slick-dots li:first-child button', '.swiper-pagination-bullet:first-child', '.carousel-indicators li:first-child', '[data-slide-to="0"]', '[data-glide-dir="=0"]'], i, e;
  for (i = 0; i < q.length; i++) { e = document.querySelector(q[i]); if (e) { try { e.click(); } catch (x) {} } }
}"""

_PLAT_ICONS_JS = """() => [].map.call(document.querySelectorAll('link[rel*=icon]'), function (l) {
  var m = /(\\d+)x(\\d+)/.exec(l.getAttribute('sizes') || ''); return { href: l.href, size: m ? +m[1] : (/apple-touch/.test(l.getAttribute('rel')) ? 180 : 0) };
})"""


def _plat_save_logo(page, key):
    """Keep the biggest icon of the site as the logo of the platform."""
    try:
        icons = sorted(page.evaluate(_PLAT_ICONS_JS), key=lambda i: -i["size"])
        for ic in icons[:3]:
            res = page.context.request.get(ic["href"], timeout=15000)
            ctype = (res.headers.get("content-type") or "").split(";")[0].strip()
            ext = {"image/png": "png", "image/x-icon": "ico", "image/vnd.microsoft.icon": "ico", "image/svg+xml": "svg", "image/jpeg": "jpg", "image/webp": "webp"}.get(ctype)
            if res.ok and ext and len(res.body()) > 200:
                for old in _LOGO_TYPES:
                    p = os.path.join(PLATFORM_DIR, key + "-logo." + old)
                    if old != ext and os.path.exists(p):
                        os.remove(p)
                with open(os.path.join(PLATFORM_DIR, key + "-logo." + ext), "wb") as f:
                    f.write(res.body())
                return
    except Exception as err:
        sys.stderr.write("platform logo %s failed: %s\n" % (key, err))


def _plat_meta():
    try:
        with open(os.path.join(PLATFORM_DIR, "meta.json"), "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _plat_due(made):
    """True when a snippet made at `made` is older than the last 08:00 (Dutch time) that has passed."""
    now = _ams_now_parts(time.time())
    last8 = now.replace(hour=PLATFORM_HOUR, minute=0, second=0, microsecond=0)
    if now < last8:
        last8 -= timedelta(days=1)
    return not made or _ams_now_parts(made) < last8


def platform_refresh(force=False):
    """Take a screenshot of the homepage of every platform that is missing or older than the last 08:00 (or all of them when forced)."""
    if not _plat_lock.acquire(False):
        return
    pw = browser = None
    try:
        os.makedirs(PLATFORM_DIR, exist_ok=True)
        meta = _plat_meta()
        todo = [p for p in PLATFORMS if p[0] not in PLATFORMS_MANUAL and (force or _plat_due(meta.get(p[0], 0)))]
        if not todo:
            return
        from playwright.sync_api import sync_playwright
        pw = sync_playwright().start()
        kw = {"args": ["--no-sandbox", "--disable-dev-shm-usage"]}
        if os.environ.get("THUMB_BROWSER_CHANNEL"):
            kw["channel"] = os.environ["THUMB_BROWSER_CHANNEL"]
        browser = pw.chromium.launch(**kw)
        for key, name, url, _desc in todo:
            page = None
            try:
                page = browser.new_page(viewport={"width": 1440, "height": 900})
                page.add_init_script(_PLAT_HIDE_SCRIPT)
                page.goto(url, wait_until="load", timeout=45000)
                for _ in range(2):
                    page.wait_for_timeout(4500)
                    page.evaluate(_PLAT_CLEAN_JS)
                page.evaluate(_PLAT_FIRST_JS)                      # a slider back on its first slide
                page.wait_for_timeout(1300)
                _plat_save_logo(page, key)
                page.screenshot(path=os.path.join(PLATFORM_DIR, key + ".jpg"), type="jpeg", quality=74)
                meta[key] = int(time.time())
                with open(os.path.join(PLATFORM_DIR, "meta.json"), "w", encoding="utf-8") as f:
                    json.dump(meta, f)
            except Exception as err:
                sys.stderr.write("platform snippet %s failed: %s\n" % (key, err))
            finally:
                try:
                    page and page.close()
                except Exception:
                    pass
    except Exception as err:
        sys.stderr.write("platform refresh failed: %s\n" % err)
    finally:
        for closer in (lambda: browser and browser.close(), lambda: pw and pw.stop()):
            try:
                closer()
            except Exception:
                pass
        _plat_lock.release()


def _platform_loop():
    time.sleep(30)
    while True:
        platform_refresh()
        time.sleep(600)                            # every 10 minutes: is there a snippet older than the last 08:00?


def _plat_file(key):
    """(path, version) of the picture of a platform, or None when there is none yet."""
    if key in PLATFORMS_MANUAL:
        path = os.path.join(STATIC_DIR, "assets", "platforms", key + ".jpg")
        return (path, int(os.path.getmtime(path))) if os.path.exists(path) else None
    path = os.path.join(PLATFORM_DIR, key + ".jpg")
    meta = _plat_meta()
    return (path, meta[key]) if key in meta and os.path.exists(path) else None


_LOGO_TYPES = {"png": "image/png", "ico": "image/x-icon", "svg": "image/svg+xml", "jpg": "image/jpeg", "webp": "image/webp"}


def _plat_logo(key):
    """(path, content type) of the logo (the biggest icon of the site), or None."""
    base = os.path.join(STATIC_DIR, "assets", "platforms") if key in PLATFORMS_MANUAL else PLATFORM_DIR
    for ext, ctype in _LOGO_TYPES.items():
        path = os.path.join(base, key + "-logo." + ext)
        if os.path.exists(path):
            return path, ctype
    return None


def platform_list():
    out = []
    for k, n, u, d in PLATFORMS:
        f = _plat_file(k)
        if f:
            lg = _plat_logo(k)
            out.append({"key": k, "name": n, "url": u.replace("https://", ""), "desc": d, "img": "/api/narrowcasting-platform?k=%s&v=%d" % (k, f[1]),
                        "logo": "/api/narrowcasting-platform?k=%s&logo=1&v=%d" % (k, f[1]) if lg else ""})
    return out


# ---- Instagram: the latest post or reel of the SHL and SHL Women accounts, through a Behold JSON feed, checked every 2 hours ----
IG_DEFAULT_FEEDS = {"shl": "https://feeds.behold.so/9vn0wJbK5r7PDeAVFDHa", "shlw": "https://feeds.behold.so/BmQnoQoHyYdTQqUghcl2"}
IG_LABELS = {"shl": "SHL", "shlw": "SHL Women"}
IG_DIR = os.path.join(DATA_DIR, "instagram")
IG_EVERY = 2 * 3600
IG_HOSTS = ("behold.pictures", "behold.so", "cdninstagram.com", "fbcdn.net")      # the media is only fetched from these hosts
_ig_lock = threading.Lock()
_ig_state = {}
_ig_last_manual = [0]
_next_at = [0]                                              # when the beheer page last asked the screens for the next slide (they poll it)


def _ig_feed_ok(url):
    return bool(re.match(r"^https://feeds\.behold\.so/[A-Za-z0-9_-]+$", url or "")) or (os.environ.get("IG_ALLOW_ANY_FEED") and str(url).startswith("http"))


def ig_feeds():
    feeds = dict(IG_DEFAULT_FEEDS)
    for k, v in (narrow_data().get("instagram") or {}).items():
        if v:
            feeds[k] = v
    return {k: v for k, v in feeds.items() if k in IG_LABELS and _ig_feed_ok(v)}


def _ig_short(caption):
    """First paragraph of the caption without hashtags and links; whole sentences up to 220 characters."""
    text = (caption or "").strip().split("\n\n")[0]
    text = re.sub(r"#\w+", "", text)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > 220:
        sents, text = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'])", text), ""
        for sn in sents:
            if text and len(text) + 1 + len(sn) > 220:
                break
            text = (text + " " + sn).strip()
    return text


def _ig_get(url, limit=40 * 1024 * 1024):
    host = urlparse(url).hostname or ""
    if urlparse(url).scheme != "https" or not any(host == h or host.endswith("." + h) for h in IG_HOSTS):
        if not os.environ.get("IG_ALLOW_ANY_FEED"):
            raise ValueError("host niet toegestaan: " + host)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (ByTomorrow narrowcasting)"})
    with urllib.request.urlopen(req, timeout=60) as res:
        data = res.read(limit + 1)
        if len(data) > limit:
            raise ValueError("bestand te groot")
        return data, (res.headers.get("Content-Type") or "").split(";")[0].strip()


_IG_EXT = {"image/jpeg": "jpg", "image/webp": "webp", "image/png": "png", "video/mp4": "mp4"}


def _ig_save(key, name, url):
    data, ctype = _ig_get(url)
    ext = _IG_EXT.get(ctype)
    if not ext:
        raise ValueError("onbekend type: " + ctype)
    for old in set(_IG_EXT.values()):
        p = os.path.join(IG_DIR, "%s-%s.%s" % (key, name, old))
        if old != ext and os.path.exists(p):
            os.remove(p)
    with open(os.path.join(IG_DIR, "%s-%s.%s" % (key, name, ext)), "wb") as f:
        f.write(data)
    return ext


def ig_refresh(force=False):
    if not _ig_lock.acquire(False):
        return
    try:
        os.makedirs(IG_DIR, exist_ok=True)
        feeds = ig_feeds()
        for key in list(_ig_state):
            if key not in feeds:
                _ig_state.pop(key, None)
        for key, url in feeds.items():
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (ByTomorrow narrowcasting)"})
                with urllib.request.urlopen(req, timeout=30) as res:
                    feed = json.loads(res.read().decode("utf-8"))
                posts = sorted([p for p in feed.get("posts", []) if isinstance(p, dict)], key=lambda p: p.get("timestamp") or "", reverse=True)
                if not posts:
                    continue
                p = posts[0]
                kids = p.get("children") or []
                sizes = p.get("sizes") or (kids[0].get("sizes") if kids else {}) or {}
                still = (sizes.get("large") or sizes.get("medium") or sizes.get("full") or {}).get("mediaUrl") or p.get("thumbnailUrl") or ""
                video = p.get("mediaType") == "VIDEO"
                old = _ig_state.get(key) or {}
                have = old.get("id") == p.get("id") and not force and os.path.exists(os.path.join(IG_DIR, "%s-media.%s" % (key, old.get("media_ext", "x"))))
                st = dict(old) if have else {}
                if not have:
                    st["media_ext"] = _ig_save(key, "media", p["mediaUrl"] if video else still)
                    st["poster_ext"] = _ig_save(key, "poster", still) if video and still else ""
                st.update({"id": p.get("id"), "type": "video" if video else "image", "reel": video and "/reel/" in (p.get("permalink") or ""),
                           "caption": _ig_short(p.get("prunedCaption") or p.get("caption")), "timestamp": p.get("timestamp") or "",
                           "permalink": p.get("permalink") or "", "username": feed.get("username") or "", "at": int(time.time())})
                if feed.get("profilePictureUrl") and not (have and st.get("avatar_ext")):
                    try:
                        st["avatar_ext"] = _ig_save(key, "avatar", feed["profilePictureUrl"])
                    except Exception:
                        st["avatar_ext"] = ""
                _ig_state[key] = st
            except Exception as err:
                sys.stderr.write("instagram %s failed: %s\n" % (key, err))
        with open(os.path.join(IG_DIR, "state.json"), "w", encoding="utf-8") as f:
            json.dump(_ig_state, f)
    finally:
        _ig_lock.release()


def _ig_load():
    try:
        with open(os.path.join(IG_DIR, "state.json"), "r", encoding="utf-8") as f:
            _ig_state.update(json.load(f))
    except (OSError, ValueError):
        pass


def _ig_loop():
    _ig_load()
    time.sleep(40)
    while True:
        ig_refresh()
        time.sleep(IG_EVERY)


def ig_items():
    out = []
    for key in ("shl", "shlw"):
        st = _ig_state.get(key)
        if not st or not _ig_file(key, "media"):
            continue
        try:
            dt = datetime.strptime(st["timestamp"], "%Y-%m-%dT%H:%M:%S%z")
            local = _ams_now_parts(dt.timestamp()).replace(tzinfo=None)
            pub = int(calendar.timegm(local.timetuple()) * 1000)
        except Exception:
            pub = 0
        v = "&v=" + str(st.get("id", ""))
        out.append({"key": key, "label": IG_LABELS[key], "username": st.get("username", ""), "type": st["type"], "reel": bool(st.get("reel")), "caption": st.get("caption", ""),
                    "pubWall": pub, "media": "/api/narrowcasting-ig?k=%s&f=media%s" % (key, v),
                    "poster": ("/api/narrowcasting-ig?k=%s&f=poster%s" % (key, v)) if _ig_file(key, "poster") else "",
                    "avatar": ("/api/narrowcasting-ig?k=%s&f=avatar%s" % (key, v)) if _ig_file(key, "avatar") else ""})
    return out


def _ig_file(key, name):
    st = _ig_state.get(key) or {}
    ext = st.get(name + "_ext")
    path = os.path.join(IG_DIR, "%s-%s.%s" % (key, name, ext)) if ext else ""
    return path if path and os.path.exists(path) else None


def news_image(url):
    """An image of the news, through the server (the TV needs no other hosts); only from the image server of the NOS, kept for an hour."""
    p = urlparse(url)
    if p.scheme != "https" or p.hostname != "images.cdn.nos.nl":
        return None
    hit = _news_img.get(url)
    if hit and time.time() - hit[0] < 3600:
        return hit[1], hit[2]
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (ByTomorrow narrowcasting)"})
    with urllib.request.urlopen(req, timeout=20) as res:
        data, ctype = res.read(), res.headers.get("Content-Type", "image/webp")
    if len(_news_img) > 24:
        _news_img.pop(next(iter(_news_img)))
    _news_img[url] = (time.time(), data, ctype)
    return data, ctype


def narrow_matches_cached():
    """narrow_matches() with a minute of memory: the screens and the previews on the beheer page all ask for it."""
    now = time.time()
    if _nm["data"] is None or now - _nm["at"] > 60:
        _nm["data"], _nm["at"] = narrow_matches(), now
    return _nm["data"]


def narrow_matches():
    """The next matches of SHL, SHLW and the Lotto Volley League (men and women) for the programme slide."""
    today = _ams_now_parts(time.time()).date()
    out = []
    for comp, key in (("men", "shl"), ("women", "shlw")):
        try:
            for m in get_comp_data(comp).get("upcoming", []):
                date = _season_date(int(m.get("day") or 0), int(m.get("month") or 0), today)
                if date and date >= today.isoformat():
                    out.append({"comp": key, "home": _clean_team(m.get("home")), "away": _clean_team(m.get("away")), "date": date, "time": str(m.get("time") or "")[:5]})
        except Exception:
            pass
    rows = None
    try:                                             # a programme that was read in on the LVL thumbnails page wins over the file that ships with the app
        with open(os.path.join(ITEM_DIR, _key_hash("lvl:schedule") + ".json"), "r", encoding="utf-8") as f:
            rows = (json.load(f).get("data") or {}).get("rows")
    except (OSError, ValueError, AttributeError):
        rows = None
    if not rows:
        try:
            import csv
            with open(os.path.join(STATIC_DIR, "assets", "lvl", "schedule.csv"), "r", encoding="utf-8-sig", newline="") as f:
                rows = list(csv.DictReader(f))
        except OSError:
            rows = []
    for r in rows or []:
        try:
            name, when = str(r.get("Naam") or ""), str(r.get("TijdText") or "")
            tag = re.match(r"^\[(LVL[MW])\]\s*", name)
            body = name[tag.end():] if tag else name
            teams = re.split(r"\s+[\u2013\u2014-]\s+", body, maxsplit=1)
            mt = re.match(r"^(\d{1,2})/(\d{1,2})(?:\s*-\s*(\d{1,2}[:.]\d{2}))?", when)
            if not mt or len(teams) != 2:
                continue
            date = _season_date(int(mt.group(1)), int(mt.group(2)), today)
            if date and date >= today.isoformat():
                out.append({"comp": "lvlw" if (tag and tag.group(1) == "LVLW") else "lvlm", "home": teams[0].strip(), "away": teams[1].strip(), "date": date,
                            "time": (mt.group(3) or "").replace(".", ":").rjust(5, "0") if mt.group(3) else ""})
        except Exception:
            continue
    # the livestream agenda of HandbalNL TV, without what is already in the SHL / SHLW / LVL schedules (the same match, the same day)
    try:
        known = {}
        for m in out:
            known.setdefault(m["date"], []).append((_flat(m["home"]), _flat(m["away"])))
        seen, last = set(), (today + timedelta(days=21)).isoformat()
        for e in hnl_events():
            day, title = str(e.get("day") or ""), re.sub(r"\s+", " ", html.unescape(str(e.get("title") or ""))).strip(" !")
            if not title or day < today.isoformat() or day > last:
                continue
            flat = _flat(title)
            if any(a and b and a in flat and b in flat for a, b in known.get(day, [])) or (day, flat) in seen:
                continue
            seen.add((day, flat))
            out.append({"comp": "hnltv", "home": title, "away": "", "date": day, "time": str(e.get("time") or "")[:5]})
    except Exception:
        pass
    out.sort(key=lambda m: (m["date"], m["time"] or "00:00", m["home"]))
    counts, res = {}, []
    for m in out:
        counts[m["comp"]] = counts.get(m["comp"], 0) + 1
        if counts[m["comp"]] <= 40:
            res.append(m)
    return {"matches": res}


def get_weather():
    """Weather for the place of the screen (Open-Meteo, no key), trimmed to what the screen shows."""
    now = time.time()
    if _weather["data"] and now - _weather["at"] < 300:
        return _weather["data"]
    url = ("https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s&timezone=Europe%%2FAmsterdam&forecast_days=4"
           "&current=temperature_2m,apparent_temperature,weather_code,wind_speed_10m,is_day"
           "&minutely_15=precipitation&forecast_minutely_15=16&hourly=temperature_2m,weather_code,precipitation_probability&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max") % (WEATHER_PLACE["lat"], WEATHER_PLACE["lon"])
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "ByTomorrow-narrowcasting"})
        with urllib.request.urlopen(req, timeout=15) as res:
            j = json.loads(res.read().decode("utf-8"))
        c, d, hr = j["current"], j["daily"], j["hourly"]
        cur_hour = c["time"][:13]
        start = next((i for i, t in enumerate(hr["time"]) if t[:13] >= cur_hour), 0) + 1
        hours = [{"time": hr["time"][i][11:16], "temp": round(hr["temperature_2m"][i]), "code": hr["weather_code"][i], "rain": hr["precipitation_probability"][i]}
                 for i in range(start, min(len(hr["time"]), start + 12), 2)]
        # rain in the next hours, in blocks of 15 minutes: the moment it starts (or stops), as Dutch wall-clock time in milliseconds, so
        # the screen can count down on its own clock between two fetches
        rain = {"state": "unknown"}
        try:
            nl = _ams_now_parts(now).replace(tzinfo=None)
            m15 = j.get("minutely_15") or {}
            blocks = [(datetime.strptime(t, "%Y-%m-%dT%H:%M"), p or 0) for t, p in zip(m15.get("time", []), m15.get("precipitation", []))]
            blocks = [(t, p) for t, p in blocks if (t - nl).total_seconds() > -900]             # from the block that contains now
            wall = lambda t: int(calendar.timegm(t.timetuple()) * 1000)
            if blocks:
                if blocks[0][1] >= 0.1 and blocks[0][0] <= nl:
                    dry = next((t for t, p in blocks if t > nl and p < 0.1), None)
                    rain = {"state": "now", "dryWall": wall(dry) if dry else None}
                else:
                    wet = next((t for t, p in blocks if p >= 0.1), None)
                    rain = {"state": "soon", "startWall": wall(wet)} if wet else {"state": "dry"}
        except Exception:
            rain = {"state": "unknown"}
        data = {"place": WEATHER_PLACE["name"], "fetchedAt": int(now), "rainSoon": rain,
                "now": {"temp": round(c["temperature_2m"]), "feels": round(c["apparent_temperature"]), "code": c["weather_code"],
                        "wind": round(c["wind_speed_10m"]), "day": bool(c.get("is_day", 1))},
                "hours": hours, "rain": d["precipitation_probability_max"][0],
                "days": [{"date": d["time"][i], "code": d["weather_code"][i], "max": round(d["temperature_2m_max"][i]),
                          "min": round(d["temperature_2m_min"][i]), "rain": d["precipitation_probability_max"][i]} for i in range(len(d["time"]))]}
        _weather["data"], _weather["at"] = data, now
    except Exception:
        if not _weather["data"]:
            raise
        _weather["at"] = now - 600       # keep showing the last weather and try again in 5 minutes
    return _weather["data"]


# Pretty links into the single-page app: /shl, /shl/schedule, /shlw/results, /handbalnl/next-men, /lvl/thumbnails-men,
# /socials/wedstrijd, /settings. They all serve index.html; the page reads the path and opens that view.
SPA_ROOTS = {"shl", "shlw", "handbalnl", "lvl", "socials", "knltb", "settings"}
SPA_ASSET_DIRS = {"api", "assets", "fonts", "socials", "exports", "data"}


def spa_rewrite(raw_path):
    """Returns the path to serve for a request path: index.html for an app route, the plain file for a relative URL the
    page asked for from inside a route (/shl/script.js, /socials/socials/templates.js), the same path otherwise."""
    u = urlparse(raw_path)
    segs = [unquote(x) for x in u.path.split("/") if x]
    if segs == ["api-docs"]:
        return "/api-docs.html"
    if segs == ["login"]:
        return "/login.html" + (("?" + u.query) if u.query else "")
    if segs == ["gebruikers"]:
        return "/users.html"
    if segs and segs[0] == "designresources":                      # admin-only design resources: /designresources, /designresources/jump, /designresources/bytomorrow
        rest = segs[1:]
        if not rest:
            return "/designresources/index.html"
        if len(rest) == 1 and "." not in rest[0]:
            return "/designresources/" + ("jump" if rest[0] == "jump-go-live" else rest[0]) + ".html"   # /designresources/jump-go-live (and /jump) is jump.html
        return "/designresources/" + "/".join(rest)               # relative files of those pages (files/byt/logos/...)
    if segs and segs[0] == "narrowcasting" and len(segs) <= 2 and (len(segs) == 1 or segs[1] == "beheer"):
        return ("/narrowcasting.html" if len(segs) == 1 else "/narrowcasting-beheer.html") + (("?" + u.query) if u.query else "")
    if not segs or segs[0] not in SPA_ROOTS:
        return raw_path
    tail = ("?" + u.query) if u.query else ""
    if os.path.isfile(os.path.join(STATIC_DIR, *segs)):          # a real file, e.g. /socials/templates.js
        return raw_path
    rest = segs[1:]
    if rest and (rest[0] in SPA_ASSET_DIRS or "." in rest[-1]):  # relative URLs of the page, resolved against the route
        return "/" + "/".join(rest) + tail
    return "/index.html" + tail


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=STATIC_DIR, **kwargs)

    def do_HEAD(self):
        orig = self.path
        self.path = spa_rewrite(self.path)
        if not self._auth_gate(orig):
            return
        super().do_HEAD()

    def do_GET(self):
        orig = self.path
        self.path = spa_rewrite(self.path)
        if not self._auth_gate(orig):
            return
        if self.path.startswith("/api/auth/"):
            self.handle_auth()
        elif self.path.startswith("/api/admin/"):
            self.handle_admin()
        elif self.path.startswith("/api/results"):
            self.handle_results()
        elif self.path.startswith("/api/standings-history"):
            self.handle_standings_history()
        elif self.path.startswith("/api/standings"):
            self.handle_standings()
        elif self.path.startswith("/api/movers"):
            self.handle_movers()
        elif self.path.startswith("/api/stream-state"):
            self.handle_stream_state()
        elif self.path.startswith("/api/stream-matches"):
            self.handle_stream_matches()
        elif self.path.startswith("/api/stream-config"):
            self._json(200, stream_config())
        elif self.path.startswith("/api/narrowcasting-news"):
            try:
                self._nocache_json(200, {"items": nos_news()})
            except Exception as err:
                self._json(502, {"error": str(err)})
        elif self.path.split("?")[0] == "/api/narrowcasting-instagram":
            self._nocache_json(200, {"items": ig_items()})
        elif self.path.split("?")[0] == "/api/narrowcasting-ig":
            q = parse_qs(urlparse(self.path).query)
            key, name = q.get("k", [""])[0], q.get("f", [""])[0]
            path = _ig_file(key, name) if key in IG_LABELS and name in ("media", "poster", "avatar") else None
            if not path:
                return self.send_error(404)
            self._send_range_file(path, {"jpg": "image/jpeg", "webp": "image/webp", "png": "image/png", "mp4": "video/mp4"}.get(path.rsplit(".", 1)[-1], "application/octet-stream"))
        elif self.path.split("?")[0] == "/api/narrowcasting-platforms":
            self._nocache_json(200, {"items": platform_list()})
        elif self.path.split("?")[0] == "/api/narrowcasting-platform":
            key = parse_qs(urlparse(self.path).query).get("k", [""])[0]
            known = key in [p[0] for p in PLATFORMS]
            got = (_plat_logo(key) if parse_qs(urlparse(self.path).query).get("logo") else _plat_file(key)) if known else None
            if not got:
                return self.send_error(404)
            with open(got[0], "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", got[1] if isinstance(got[1], str) else "image/jpeg")
            self.send_header("Cache-Control", "public, max-age=3600")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif self.path.startswith("/api/narrowcasting-img"):
            try:
                got = news_image(parse_qs(urlparse(self.path).query).get("u", [""])[0])
                if not got:
                    return self.send_error(404)
                self.send_response(200)
                self.send_header("Content-Type", got[1])
                self.send_header("Cache-Control", "public, max-age=3600")
                self.send_header("Content-Length", str(len(got[0])))
                self.end_headers()
                self.wfile.write(got[0])
            except Exception:
                self.send_error(502)
        elif self.path.startswith("/api/narrowcasting-meeting"):          # tiny and polled every 2 seconds: the screen switches to meeting mode at once
            nd = narrow_data()
            self._nocache_json(200, {"meeting": effective_meeting(nd), "nextAt": _next_at[0], "upcoming": next_meeting(nd)})
        elif self.path.startswith("/api/narrowcasting-matches"):
            try:
                self._nocache_json(200, narrow_matches_cached())
            except Exception as err:
                self._json(502, {"error": str(err)})
        elif self.path.startswith("/api/narrowcasting-shl"):
            try:
                comp = "women" if parse_qs(urlparse(self.path).query).get("comp", [""])[0] == "women" else "men"
                self._nocache_json(200, narrow_comp(comp))
            except Exception as err:
                self._json(502, {"error": str(err)})
        elif self.path.startswith("/api/narrowcasting"):
            d = narrow_data()
            d["wall"] = int(calendar.timegm(_ams_now_parts(time.time()).timetuple()) * 1000)   # the Dutch wall clock, for screens with a wrong clock
            d["effective"] = effective_meeting(d)                  # the beheer page edits d["meeting"]; the screen shows this one
            d["upcoming"] = next_meeting(d)
            self._nocache_json(200, d)
        elif self.path.startswith("/api/weather"):
            try:
                self._nocache_json(200, get_weather())
            except Exception as err:
                self._json(502, {"error": str(err)})
        elif self.path.startswith("/api/schedule"):
            self.handle_schedule()
        elif self.path.startswith("/api/save"):
            self.handle_load_state()
        elif self.path.startswith("/api/overview"):
            self.handle_overview()
        elif self.path.startswith("/api/sync-status"):
            self.handle_sync_status()
        elif self.path.startswith("/api/settings"):
            self.handle_settings_get()
        elif self.path.startswith("/api/logo"):
            self.handle_logo_get()
        elif self.path.startswith("/api/exports"):
            self.handle_exports_list()
        elif self.path.startswith("/api/preview"):
            self.handle_preview()
        elif self.path.startswith("/api/plan"):
            self._send_json(200, effective_plan())
        elif self.path.startswith("/api/usage"):
            self._send_json(200, usage_summary(int((parse_qs(urlparse(self.path).query).get("limit", ["40"])[0] or 40))))
        elif self.path.startswith("/api/thumbnails"):
            self.handle_thumbnails()
        elif self.path.startswith("/api/thumbnail"):
            self.handle_thumbnail()
        elif self.path.startswith("/exports/"):
            self.handle_export_get()
        elif self.path.startswith("/api/items"):
            self.handle_items_list()
        elif self.path.startswith("/api/item"):
            self.handle_item_get()
        elif self.path.startswith("/api/photo"):
            self.handle_photo_get()
        elif self.path.startswith("/api/backup"):
            self.handle_backup()
        else:
            super().do_GET()

    def do_POST(self):
        if not self._auth_gate(self.path):
            return
        if self.path.startswith("/api/auth/"):
            self.handle_auth()
        elif self.path.startswith("/api/admin/"):
            self.handle_admin()
        elif self.path.startswith("/api/save"):
            self.handle_save_state()
        elif self.path.startswith("/api/restore"):
            self.handle_restore()
        elif self.path.startswith("/api/photo"):
            self.handle_photo_put()
        elif self.path.startswith("/api/item"):
            self.handle_item_put()
        elif self.path.startswith("/api/standings-history"):
            self.handle_standings_history()
        elif self.path.startswith("/api/thumbnails"):
            self.handle_thumbnails()
        elif self.path.startswith("/api/thumbnail"):
            self.handle_thumbnail()
        elif self.path.startswith("/api/usage"):
            self.handle_usage_post()
        elif self.path.split("?")[0] == "/api/narrowcasting-vrijmibo-close":
            data = narrow_data()                                   # the "Vrijmibo sluiten" button on the screen: back to the normal slides, and not again today
            data["vrijmibo"]["closed"] = _ams_now_parts(time.time()).strftime("%Y-%m-%d")
            if data["meeting"]["mode"] == "vrijmibo":
                data["meeting"]["mode"] = "off"
            os.makedirs(DATA_DIR, exist_ok=True)
            tmp = NARROW_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(_clean_narrow(data), f)
            os.replace(tmp, NARROW_FILE)
            self._json(200, {"effective": effective_meeting(narrow_data())})
        elif self.path.split("?")[0] == "/api/narrowcasting-next":
            _next_at[0] = int(time.time() * 1000)
            self._json(200, {"nextAt": _next_at[0]})
        elif self.path.split("?")[0] == "/api/narrowcasting-instagram/refresh":
            if time.time() - _ig_last_manual[0] < 60 or _ig_lock.locked():
                return self._json(429, {"error": "net ververst of bezig, probeer het over een minuut opnieuw"})
            _ig_last_manual[0] = time.time()
            threading.Thread(target=ig_refresh, args=(True,), daemon=True).start()
            self._json(202, {"started": True})
        elif self.path.split("?")[0] == "/api/narrowcasting-platforms/refresh":
            if time.time() - _plat_last_manual[0] < 300 or _plat_lock.locked():
                return self._json(429, {"error": "net ververst of bezig, probeer het over een paar minuten opnieuw"})
            _plat_last_manual[0] = time.time()
            threading.Thread(target=platform_refresh, args=(True,), daemon=True).start()
            self._json(202, {"started": True})
        else:
            self.send_error(404)

    def do_PUT(self):
        if not self._auth_gate(self.path):
            return
        if self.path.startswith("/api/export"):
            self.handle_export_put()
        elif self.path.startswith("/api/stream-config"):
            self.handle_stream_config_put()
        elif self.path.startswith("/api/narrowcasting"):
            self.handle_narrow_put()
        elif self.path.startswith("/api/settings"):
            self.handle_settings_put()
        elif self.path.startswith("/api/logo"):
            self.handle_logo_put()
        elif self.path.startswith("/api/item"):
            self.handle_item_put()
        elif self.path.startswith("/api/photo"):
            self.handle_photo_put()
        else:
            self.send_error(404)

    def do_DELETE(self):
        if not self._auth_gate(self.path):
            return
        if self.path.startswith("/api/admin/"):
            self.handle_admin()
        elif self.path.startswith("/api/logo"):
            self.handle_logo_delete()
        elif self.path.startswith("/api/photo"):
            self.handle_photo_delete()
        elif self.path.startswith("/api/item"):
            self.handle_item_delete()
        else:
            self.send_error(404)



    # --- previews + usage ---
    def handle_preview(self):
        q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
        asset, comp, fmt = q.get("asset", ""), q.get("comp", "men"), q.get("format", "")
        if asset not in PREVIEW_ASSETS or comp not in ("men", "women") or fmt not in ("", "story", "post"):
            return self._send_json(400, {"error": "asset, comp (men|women) of format (story|post) ongeldig"})
        try:
            data, age = get_preview(asset, comp, fmt, fresh=q.get("fresh") == "1")
        except ThumbError as err:
            return self._send_json(400, {"error": str(err)})
        except RendererBusy as err:
            return self._send_json(429, {"error": str(err)})
        except RendererUnavailable as err:
            return self._send_json(501, {"error": str(err)})
        except Exception as err:
            return self._send_json(500, {"error": str(err)})
        self.send_response(200)
        self.send_header("Content-Type", "image/webp")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Preview-Age", str(age))
        self.end_headers()
        self.wfile.write(data)

    def handle_usage_post(self):
        try:
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length).decode("utf-8")) if 0 < length < 5000 else {}
            clean = lambda v: re.sub(r"[^a-z0-9_-]", "", str(v or "").lower())[:30]
            asset, comp = clean(body.get("asset")), clean(body.get("comp"))
            if not asset or comp not in ("men", "women", "hnl", "th"):
                return self._send_json(400, {"error": "asset en comp nodig"})
            action = clean(body.get("action")) or "open"
            if action == "photo":
                # not a usage entry: the photo of this asset changed, so its cached preview is out of date
                fmt = clean(body.get("format"))
                photo_changed[f"{comp}:{asset}:{fmt}"] = int(time.time())
                preview_cache.pop((asset, comp, fmt), None)
                return self._send_json(200, {"ok": True})
            usage_add({"t": int(time.time()), "asset": asset, "comp": comp, "format": clean(body.get("format")), "action": action})
            self._send_json(200, {"ok": True})
        except ValueError:
            self._send_json(400, {"error": "ongeldige JSON"})

    # --- exports (stored images) ---
    def _public_base(self):
        proto = (self.headers.get("X-Forwarded-Proto") or "http").split(",")[0].strip()
        host = self.headers.get("X-Forwarded-Host") or self.headers.get("Host") or f"localhost:{PORT}"
        return f"{proto}://{host}"

    def _store_export(self, name, data):
        os.makedirs(EXPORT_DIR, exist_ok=True)
        tmp = os.path.join(EXPORT_DIR, name + ".tmp")
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, os.path.join(EXPORT_DIR, name))
        return {"name": name, "path": "/exports/" + name, "url": self._public_base() + "/exports/" + name, "bytes": len(data)}

    def handle_export_put(self):
        name = _safe_export_name(parse_qs(urlparse(self.path).query).get("name", [""])[0])
        if not name:
            return self._send_json(400, {"error": "name ontbreekt of is ongeldig (png, jpg, webp, zip, mp4 of webm)"})
        try:
            length = int(self.headers.get("Content-Length", 0))
            if length <= 0 or length > MAX_EXPORT_BYTES:
                return self._send_json(413, {"error": "bestand te groot of leeg"})
            self._send_json(200, self._store_export(name, self.rfile.read(length)))
        except Exception as err:
            self._send_json(400, {"error": str(err)})

    def handle_export_get(self):
        name = _safe_export_name(unquote(urlparse(self.path).path[len("/exports/"):]))
        path = os.path.join(EXPORT_DIR, name) if name else None
        if not path or not os.path.isfile(path):
            return self._send_json(404, {"error": "niet gevonden"})
        with open(path, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", EXPORT_TYPES.get(name.rsplit(".", 1)[-1].lower(), "application/octet-stream"))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Disposition", f'inline; filename="{name}"')
        self.end_headers()
        self.wfile.write(data)

    def handle_exports_list(self):
        base = self._public_base()
        rows = []
        try:
            for name in os.listdir(EXPORT_DIR):
                p = os.path.join(EXPORT_DIR, name)
                if os.path.isfile(p) and EXPORT_NAME_RE.match(name):
                    st = os.stat(p)
                    rows.append({"name": name, "path": "/exports/" + name, "url": base + "/exports/" + name, "bytes": st.st_size, "modified": int(st.st_mtime)})
        except OSError:
            pass
        rows.sort(key=lambda r: r["modified"], reverse=True)
        self._send_json(200, {"exports": rows[:300]})

    # --- server-side thumbnail rendering ---
    def handle_thumbnail(self):
        params = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
        if self.command == "POST":
            try:
                length = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(length).decode("utf-8")) if 0 < length < 100_000 else {}
                if isinstance(body, dict):
                    params.update({k: v for k, v in body.items() if isinstance(v, (str, int, float))})
            except ValueError:
                return self._send_json(400, {"error": "ongeldige JSON"})
        if self.command == "GET" and ("help" in params or not params):
            # the self-describing API: kinds, fields, club codes and a note for AI (cached, built from the live club lists)
            global THUMB_DOC
            try:
                if THUMB_DOC is None:
                    THUMB_DOC = RENDERER.render({}, op="describe")
                return self._send_json(200, THUMB_DOC)
            except RendererBusy as err:
                return self._send_json(429, {"error": str(err)})
            except Exception as err:
                return self._send_json(501, {"error": "uitleg niet beschikbaar: " + str(err), "see": "/api-docs"})
        want_json = str(params.pop("json", "")).lower() in ("1", "true", "yes")
        params = {k: str(v) for k, v in params.items() if len(str(v)) <= 200}
        if params.get("kind") in ("shl", "shlw") and not params.get("format"):
            params["format"] = "jpg"        # admin uses .jpg for these; the other kinds stay webp
        try:
            result = RENDERER.render(params)
        except ThumbError as err:
            return self._send_json(400, {"error": str(err)})
        except RendererBusy as err:
            return self._send_json(429, {"error": str(err)})
        except RendererUnavailable as err:
            return self._send_json(501, {"error": str(err)})
        except Exception as err:
            return self._send_json(500, {"error": str(err)})
        try:
            data = base64.b64decode(result["dataUrl"].split(",", 1)[1])
            name = _safe_export_name(result.get("fileName")) or ("thumbnail-%d.%s" % (int(time.time()), result.get("format", "webp")))
            saved = self._store_export(name, data)
        except Exception as err:
            return self._send_json(500, {"error": "opslaan mislukt: " + str(err)})
        if want_json:
            return self._send_json(200, {**saved, "format": "jpg" if result.get("format") == "jpeg" else result.get("format"), "data": result.get("data")})
        self.send_response(200)
        self.send_header("Content-Type", EXPORT_TYPES.get(name.rsplit(".", 1)[-1].lower(), "application/octet-stream"))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Disposition", f'inline; filename="{name}"')
        self.send_header("X-Export-Url", saved["url"])
        self.end_headers()
        self.wfile.write(data)


    def handle_thumbnails(self):
        """A whole round (or one day) of livestream thumbnails in one call: POST/GET /api/thumbnails
        { kind: shl|shlw, round: 12 | date: 2026-11-14, format, zip=1, title, variant, label }.
        The matches, dates and times come from the programme (/api/schedule), so nothing has to be typed in."""
        params = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
        if self.command == "POST":
            try:
                length = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(length).decode("utf-8")) if 0 < length < 100_000 else {}
                if isinstance(body, dict):
                    params.update({k: v for k, v in body.items() if isinstance(v, (str, int, float, bool))})
            except ValueError:
                return self._send_json(400, {"error": "ongeldige JSON"})
        kind = str(params.get("kind", "shl"))
        if kind not in ("shl", "shlw"):
            return self._send_json(400, {"error": "kind moet shl of shlw zijn (een hele ronde kan alleen voor de livestream-thumbnails van de SHL)"})
        comp = "men" if kind == "shl" else "women"
        try:
            d = get_comp_data(comp)
        except Exception as err:
            return self._send_json(502, {"error": "programma niet beschikbaar: " + str(err)})
        fixtures = [dict(m, played=played) for played, items in ((True, d.get("results", [])), (False, d.get("upcoming", []))) for m in items]
        rounds = sorted({m["round"] for m in fixtures if m.get("round") is not None})
        dates = sorted({"%04d-%02d-%02d" % (_season_year(m["month"]), m["month"], m["day"]) for m in fixtures if not m["played"]})
        hint = {"rounds": rounds} if rounds else {"rounds": [], "note": "dit programma heeft geen rondenummers: gebruik date", "upcomingDates": dates}
        want_round, want_date = str(params.get("round", "")).strip(), str(params.get("date", "")).strip()
        if not want_round and not want_date:
            return self._send_json(400, {"error": "geef round (bv. 12) of date (YYYY-MM-DD of DD-MM) mee", **hint})
        picked = fixtures
        if want_round:
            if not want_round.isdigit():
                return self._send_json(400, {"error": "round moet een getal zijn", **hint})
            picked = [m for m in picked if m.get("round") == int(want_round)]
        if want_date:
            mt = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", want_date) or re.match(r"^(\d{1,2})[-/.](\d{1,2})$", want_date)
            if not mt:
                return self._send_json(400, {"error": "date: gebruik YYYY-MM-DD of DD-MM"})
            day, month = (int(mt.group(3)), int(mt.group(2))) if len(mt.group(1)) == 4 else (int(mt.group(1)), int(mt.group(2)))
            picked = [m for m in picked if m["day"] == day and m["month"] == month]
        if not picked:
            return self._send_json(404, {"error": "geen wedstrijden gevonden voor deze ronde/datum", **hint})
        want_json_fmt = params.get("format") or "jpg"
        extra = {k: str(params[k]) for k in ("title", "label", "variant", "homeLabel", "awayLabel") if params.get(k)}
        items, errors, files = [], [], []
        base = self._public_base()
        for m in sorted(picked, key=lambda x: (x["month"], x["day"], x.get("time") or "")):
            p = {"kind": kind, "home": m["home"], "away": m["away"], "date": "%d-%d" % (m["day"], m["month"]), "time": m.get("time") or "",
                 "format": want_json_fmt, **extra}
            try:
                for attempt in range(40):             # one at a time: wait while the renderer is busy with other calls
                    try:
                        result = RENDERER.render(p)
                        break
                    except RendererBusy:
                        time.sleep(1.5)
                else:
                    raise RendererBusy("te druk")
                data = base64.b64decode(result["dataUrl"].split(",", 1)[1])
                name = _safe_export_name(result.get("fileName")) or ("thumbnail-%d.%s" % (int(time.time()), result.get("format", "jpg")))
                saved = self._store_export(name, data)
                files.append((name, data))
                items.append({"home": m["home"], "away": m["away"], "homeCode": club_code(comp, m["home"]), "awayCode": club_code(comp, m["away"]),
                              "date": "%04d-%02d-%02d" % (_season_year(m["month"]), m["month"], m["day"]), "time": m.get("time"), "round": m.get("round"),
                              "name": name, "path": saved["path"], "url": saved["url"], "bytes": saved["bytes"]})
            except Exception as err:
                errors.append({"home": m["home"], "away": m["away"], "error": str(err)})
        if str(params.get("zip", "")).lower() in ("1", "true", "yes") and files:
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
                for name, data in files:
                    z.writestr(name, data)
            zname = "%s_round-%s.zip" % (kind.upper(), want_round or want_date.replace("/", "-"))
            body = buf.getvalue()
            self.send_response(200)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Disposition", f'attachment; filename="{_safe_export_name(zname) or "thumbnails.zip"}"')
            self.end_headers()
            self.wfile.write(body)
            return
        self._send_json(200 if items else 502, {"kind": kind, "round": int(want_round) if want_round else None, "count": len(items), "format": "jpg" if want_json_fmt in ("jpg", "jpeg") else want_json_fmt, "items": items, "errors": errors})

    # --- login ---
    def _auth_user(self):
        key = self.headers.get("X-BT-Internal")
        if key and hmac.compare_digest(key, auth.INTERNAL_KEY):
            return {"id": "internal", "role": "admin", "access": list(auth.RIGHTS), "email": "intern", "name": "intern"}
        return auth.user_from_token(auth.parse_cookie(self.headers.get("Cookie")))

    def _client_ip(self):
        fwd = (self.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
        return fwd or self.client_address[0]

    def _secure(self):
        return (self.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip() == "https"

    def _auth_gate(self, orig_path):
        """False (and the answer is sent) when this request needs a login or a right the visitor does not have."""
        if not auth.enabled():
            return True
        req = auth.rule(self.command, self.path)
        if req is None:
            return True
        user = self._auth_user()
        if auth.allowed(user, req):
            self.user = user
            return True
        page = self.command in ("GET", "HEAD") and not self.path.startswith("/api/") and "text/html" in (self.headers.get("Accept") or "")
        if user is None:
            if page:
                self.send_response(302)
                self.send_header("Location", "/login?next=" + urllib.parse.quote(orig_path, safe="/?=&"))
                self.send_header("Content-Length", "0")
                self.end_headers()
            else:
                self._send_json(401, {"error": "Log eerst in.", "login": "/login"})
            return False
        if page:
            body = ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>Geen toegang</title>"
                    "<body style='font:16px system-ui;background:#060228;color:#fff;display:grid;place-items:center;min-height:100vh;margin:0'>"
                    "<div style='max-width:420px;padding:24px'><h1 style='font-size:22px'>Geen toegang</h1><p style='color:#9da2d4'>Met dit account heb je geen toegang tot deze pagina. "
                    "Vraag de admin om het aan te zetten.</p><p><a style='color:#ff9a6b' href='/'>Terug naar het dashboard</a></p></div></body>").encode("utf-8")
            self.send_response(403)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self._send_json(403, {"error": "Geen toegang tot dit onderdeel."})
        return False

    def _read_json(self, limit=20_000):
        try:
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length).decode("utf-8")) if 0 < length <= limit else {}
            return body if isinstance(body, dict) else {}
        except ValueError:
            return {}

    def _send_json_cookie(self, status, payload, cookie=None):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(body)

    def handle_auth(self):
        sub = urlparse(self.path).path[len("/api/auth/"):].strip("/")
        q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
        try:
            if sub == "me" and self.command == "GET":
                u = self._auth_user()
                return self._send_json_cookie(200, {"enabled": auth.enabled(), "user": auth.public_user(u) if u else None, **({} if auth.enabled() else {"reason": auth.why_off()})})
            if sub == "invite" and self.command == "GET":
                u = auth.invite_info(q.get("token", ""))
                if not u:
                    return self._send_json_cookie(404, {"error": "Deze uitnodiging is niet (meer) geldig. Vraag de admin om een nieuwe link."})
                return self._send_json_cookie(200, {"email": u["email"], "name": u.get("name", "")})
            if self.command != "POST":
                return self._send_json_cookie(405, {"error": "methode niet toegestaan"})
            body = self._read_json()
            if sub == "login":
                token, u = auth.login(body.get("email"), body.get("password"), self._client_ip())
                return self._send_json_cookie(200, {"user": auth.public_user(u)}, auth.cookie_header(token, self._secure()))
            if sub == "logout":
                auth.end_session(auth.parse_cookie(self.headers.get("Cookie")))
                return self._send_json_cookie(200, {"ok": True}, auth.cookie_header("", self._secure(), clear=True))
            if sub == "accept":
                token, u = auth.accept_invite(body.get("token", ""), body.get("password", ""), body.get("name", ""))
                return self._send_json_cookie(200, {"user": auth.public_user(u)}, auth.cookie_header(token, self._secure()))
            if sub == "password":
                u = self._auth_user()
                if not u or u.get("id") == "internal":
                    return self._send_json_cookie(401, {"error": "Log eerst in."})
                auth.change_password(u, body.get("current", ""), body.get("password", ""))
                return self._send_json_cookie(200, {"ok": True})
            return self._send_json_cookie(404, {"error": "onbekend"})
        except ValueError as err:
            code = 429 if "Te veel pogingen" in str(err) else 400
            return self._send_json_cookie(code, {"error": str(err)})

    def handle_admin(self):
        """/api/admin/users (GET list, POST create), /api/admin/users/<id> (POST change or re-invite, DELETE)."""
        parts = [x for x in urlparse(self.path).path[len("/api/admin/"):].split("/") if x]
        if not auth.enabled():
            return self._send_json_cookie(403, {"error": "De inlog staat nog uit: zet ADMIN_EMAIL en ADMIN_PASSWORD in Railway."})
        me = getattr(self, "user", None) or {}
        invite_url = lambda token: self._public_base() + "/login?invite=" + token
        try:
            if parts == ["users"] and self.command == "GET":
                return self._send_json_cookie(200, {"users": auth.list_users(), "rights": list(auth.RIGHTS), "me": me.get("id")})
            if parts == ["users"] and self.command == "POST":
                b = self._read_json()
                u, token = auth.create_user(b.get("email"), b.get("name"), b.get("access"), b.get("role", "user"), b.get("expires", 0))
                return self._send_json_cookie(200, {"user": auth.public_user(u), "inviteUrl": invite_url(token)})
            if len(parts) == 2 and parts[0] == "users" and self.command == "POST":
                b = self._read_json()
                if b.get("reinvite"):
                    u, token = auth.reinvite(parts[1])
                    return self._send_json_cookie(200, {"inviteUrl": invite_url(token)})
                auth.update_user(parts[1], b, me.get("id"))
                return self._send_json_cookie(200, {"users": auth.list_users()})
            if len(parts) == 2 and parts[0] == "users" and self.command == "DELETE":
                auth.delete_user(parts[1], me.get("id"))
                return self._send_json_cookie(200, {"users": auth.list_users()})
            return self._send_json_cookie(404, {"error": "onbekend"})
        except ValueError as err:
            return self._send_json_cookie(400, {"error": str(err)})

    # --- per-item storage ---
    def _query_key(self):
        key = parse_qs(urlparse(self.path).query).get("key", [""])[0]
        return key if _valid_key(key) else None

    def _send_json(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def handle_item_get(self):
        key = self._query_key()
        if not key:
            return self._send_json(400, {"error": "bad key"})
        path = os.path.join(ITEM_DIR, _key_hash(key) + ".json")
        try:
            with open(path, "r", encoding="utf-8") as f:
                self._send_json(200, json.load(f))
        except FileNotFoundError:
            self._send_json(200, {})
        except Exception as err:
            self._send_json(500, {"error": str(err)})

    def handle_item_put(self):
        key = self._query_key()
        if not key:
            return self._send_json(400, {"error": "bad key"})
        try:
            length = int(self.headers.get("Content-Length", 0))
            if length > MAX_ITEM_BYTES:
                return self._send_json(413, {"error": "item too large"})
            payload = json.loads(self.rfile.read(length))
            if isinstance(payload, dict):
                payload["_key"] = key
                payload["_savedAt"] = int(time.time())
            os.makedirs(ITEM_DIR, exist_ok=True)
            tmp = os.path.join(ITEM_DIR, _key_hash(key) + ".tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f)
            os.replace(tmp, os.path.join(ITEM_DIR, _key_hash(key) + ".json"))
            self._send_json(200, {"ok": True})
        except Exception as err:
            self._send_json(400, {"error": str(err)})

    def handle_items_list(self):
        """Everything stored: one row per item hash (JSON record and/or photo), plus disk usage."""
        rows = {}
        def row(h):
            return rows.setdefault(h, {"hash": h, "key": "", "savedAt": 0, "bytes": 0, "photoBytes": 0})
        for folder, ext, field in ((ITEM_DIR, ".json", "bytes"), (PHOTO_DIR, ".bin", "photoBytes")):
            if not os.path.isdir(folder):
                continue
            for name in os.listdir(folder):
                h = name[:-len(ext)]
                if not name.endswith(ext) or not HASH_RE.match(h):
                    continue
                path = os.path.join(folder, name)
                r = row(h)
                r[field] = os.path.getsize(path)
                r["savedAt"] = max(r["savedAt"], int(os.path.getmtime(path)))
                if ext == ".json":
                    try:
                        with open(path, "r", encoding="utf-8") as f:
                            data = json.load(f)
                        r["key"] = data.get("_key", "")
                        r["savedAt"] = data.get("_savedAt", r["savedAt"])
                    except Exception:
                        pass
        items = sorted(rows.values(), key=lambda x: x["savedAt"], reverse=True)
        usage = {"items": len(items), "bytes": sum(i["bytes"] + i["photoBytes"] for i in items)}
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            du = shutil.disk_usage(DATA_DIR)
            usage["diskTotal"], usage["diskFree"] = du.total, du.free
        except Exception:
            pass
        self._send_json(200, {"items": items, "usage": usage})

    def handle_item_delete(self):
        qs = parse_qs(urlparse(self.path).query)
        h = qs.get("hash", [""])[0]
        if not HASH_RE.match(h):
            key = qs.get("key", [""])[0]
            if not _valid_key(key):
                return self._send_json(400, {"error": "bad key"})
            h = _key_hash(key)
        for folder, ext in ((ITEM_DIR, ".json"), (PHOTO_DIR, ".bin"), (PHOTO_DIR, ".type")):
            try:
                os.remove(os.path.join(folder, h + ext))
            except FileNotFoundError:
                pass
        self._send_json(200, {"ok": True})

    def handle_backup(self):
        """A zip with every stored item and photo, the settings, the usage log and the stored export images."""
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
            for folder, prefix in ((ITEM_DIR, "items"), (PHOTO_DIR, "photos"), (LOGO_DIR, "logos")):
                if os.path.isdir(folder):
                    for name in sorted(os.listdir(folder)):
                        if name.endswith(".tmp"):
                            continue
                        z.write(os.path.join(folder, name), f"{prefix}/{name}")
            if os.path.isfile(SETTINGS_FILE):
                z.write(SETTINGS_FILE, "settings.json")
            if os.path.isfile(USAGE_FILE):           # what was used when
                z.write(USAGE_FILE, "usage.json")
            if os.path.isdir(EXPORT_DIR):            # stored export images (zips/videos are left out: they can be recreated)
                for name in sorted(os.listdir(EXPORT_DIR)):
                    if re.search(r"\.(png|jpe?g|webp)$", name, re.I) and EXPORT_NAME_RE.match(name):
                        z.write(os.path.join(EXPORT_DIR, name), f"exports/{name}")
        data = buf.getvalue()
        self.send_response(200)
        self.send_header("Content-Type", "application/zip")
        self.send_header("Content-Disposition", f'attachment; filename="shl-backup-{datetime.now():%Y%m%d-%H%M}.zip"')
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def handle_restore(self):
        """Merge a backup zip back in (overwrites items/photos with the same key)."""
        try:
            length = int(self.headers.get("Content-Length", 0))
            if length <= 0 or length > MAX_RESTORE_BYTES:
                return self._send_json(413, {"error": "backup too large"})
            z = zipfile.ZipFile(io.BytesIO(self.rfile.read(length)))
            restored = 0
            for info in z.infolist():
                if info.filename == "settings.json" and info.file_size <= MAX_SETTINGS_BYTES:
                    os.makedirs(DATA_DIR, exist_ok=True)
                    with z.open(info) as src, open(SETTINGS_FILE, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    restored += 1
                    continue
                if info.filename == "usage.json" and info.file_size <= 5_000_000:
                    # merge with the log that is already there (no duplicates, newest 3000 kept)
                    try:
                        incoming = json.loads(z.read(info).decode("utf-8"))
                    except ValueError:
                        incoming = []
                    if isinstance(incoming, list):
                        with usage_lock:
                            merged = {}
                            for e in _usage_read() + [x for x in incoming if isinstance(x, dict)]:
                                merged[(e.get("t"), e.get("asset"), e.get("comp"), e.get("format"), e.get("action"))] = e
                            log = sorted(merged.values(), key=lambda e: e.get("t") or 0)[-3000:]
                            os.makedirs(DATA_DIR, exist_ok=True)
                            with open(USAGE_FILE, "w", encoding="utf-8") as f:
                                json.dump(log, f)
                        restored += 1
                    continue
                em = re.match(r"^exports/(.+)$", info.filename)
                if em:
                    ename = _safe_export_name(em.group(1))
                    if ename and info.file_size <= MAX_EXPORT_BYTES:
                        os.makedirs(EXPORT_DIR, exist_ok=True)
                        with z.open(info) as src, open(os.path.join(EXPORT_DIR, ename), "wb") as dst:
                            shutil.copyfileobj(src, dst)
                        restored += 1
                    continue
                m = re.match(r"^(items|photos|logos)/([0-9a-f]{40})\.(json|bin|type)$", info.filename)
                if not m or (m.group(1) == "items") != (m.group(3) == "json"):
                    continue
                folder = {"items": ITEM_DIR, "photos": PHOTO_DIR, "logos": LOGO_DIR}[m.group(1)]
                os.makedirs(folder, exist_ok=True)
                with z.open(info) as src, open(os.path.join(folder, f"{m.group(2)}.{m.group(3)}"), "wb") as dst:
                    shutil.copyfileobj(src, dst)
                restored += 1
            self._send_json(200, {"ok": True, "restored": restored})
        except zipfile.BadZipFile:
            self._send_json(400, {"error": "not a zip file"})
        except Exception as err:
            self._send_json(400, {"error": str(err)})

    # --- settings (default names, texts, logo overrides) ---
    def handle_settings_get(self):
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            data = {}
        self._send_json(200, data)

    def handle_settings_put(self):
        try:
            length = int(self.headers.get("Content-Length", 0))
            if length <= 0 or length > MAX_SETTINGS_BYTES:
                return self._send_json(413, {"error": "settings too large"})
            data = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(data, dict):
                return self._send_json(400, {"error": "settings must be an object"})
            os.makedirs(DATA_DIR, exist_ok=True)
            tmp = SETTINGS_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f)
            os.replace(tmp, SETTINGS_FILE)
            self._send_json(200, {"ok": True})
        except Exception as err:
            self._send_json(400, {"error": str(err)})

    def _logo_base(self):
        lid = parse_qs(urlparse(self.path).query).get("id", [""])[0]
        if not LOGO_ID_RE.match(lid):
            return None
        return os.path.join(LOGO_DIR, _key_hash(lid))

    def handle_logo_get(self):
        base = self._logo_base()
        if not base:
            return self.send_error(400)
        try:
            with open(base + ".bin", "rb") as f:
                data = f.read()
            ctype = "image/jpeg"
            try:
                with open(base + ".type", "r", encoding="utf-8") as f:
                    ctype = f.read().strip() or ctype
            except FileNotFoundError:
                pass
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except FileNotFoundError:
            self.send_error(404)

    def handle_logo_put(self):
        base = self._logo_base()
        if not base:
            return self._send_json(400, {"error": "bad id"})
        try:
            length = int(self.headers.get("Content-Length", 0))
            if length <= 0 or length > MAX_LOGO_BYTES:
                return self._send_json(413, {"error": "logo too large"})
            data = self.rfile.read(length)
            os.makedirs(LOGO_DIR, exist_ok=True)
            with open(base + ".bin", "wb") as f:
                f.write(data)
            ctype = (self.headers.get("Content-Type") or "image/jpeg").split(";")[0]
            if not ctype.startswith("image/"):
                ctype = "image/jpeg"
            with open(base + ".type", "w", encoding="utf-8") as f:
                f.write(ctype)
            self._send_json(200, {"ok": True})
        except Exception as err:
            self._send_json(400, {"error": str(err)})

    def handle_logo_delete(self):
        base = self._logo_base()
        if not base:
            return self._send_json(400, {"error": "bad id"})
        for ext in (".bin", ".type"):
            try:
                os.remove(base + ext)
            except FileNotFoundError:
                pass
        self._send_json(200, {"ok": True})

    def handle_photo_get(self):
        key = self._query_key()
        if not key:
            return self.send_error(400)
        base = os.path.join(PHOTO_DIR, _key_hash(key))
        try:
            with open(base + ".bin", "rb") as f:
                data = f.read()
            ctype = "image/jpeg"
            try:
                with open(base + ".type", "r", encoding="utf-8") as f:
                    ctype = f.read().strip() or ctype
            except FileNotFoundError:
                pass
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except FileNotFoundError:
            self.send_error(404)

    def handle_photo_put(self):
        key = self._query_key()
        if not key:
            return self._send_json(400, {"error": "bad key"})
        try:
            length = int(self.headers.get("Content-Length", 0))
            if length <= 0 or length > MAX_PHOTO_BYTES:
                return self._send_json(413, {"error": "photo too large"})
            data = self.rfile.read(length)
            os.makedirs(PHOTO_DIR, exist_ok=True)
            base = os.path.join(PHOTO_DIR, _key_hash(key))
            with open(base + ".bin", "wb") as f:
                f.write(data)
            ctype = (self.headers.get("Content-Type") or "image/jpeg").split(";")[0]
            if not ctype.startswith("image/"):
                ctype = "image/jpeg"
            with open(base + ".type", "w", encoding="utf-8") as f:
                f.write(ctype)
            self._send_json(200, {"ok": True})
        except Exception as err:
            self._send_json(400, {"error": str(err)})

    def handle_photo_delete(self):
        key = self._query_key()
        if not key:
            return self._send_json(400, {"error": "bad key"})
        base = os.path.join(PHOTO_DIR, _key_hash(key))
        for ext in (".bin", ".type"):
            try:
                os.remove(base + ext)
            except FileNotFoundError:
                pass
        self._send_json(200, {"ok": True})


    def wants_women(self):
        return parse_qs(urlparse(self.path).query).get("comp", [""])[0] == "women"

    def handle_save_state(self):
        try:
            length = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(length)
            payload = json.loads(raw)
            os.makedirs(DATA_DIR, exist_ok=True)
            with open(SAVE_FILE, "w", encoding="utf-8") as f:
                json.dump(payload, f)
            body = json.dumps({"ok": True}).encode("utf-8")
            self.send_response(200)
        except Exception as err:
            body = json.dumps({"error": str(err)}).encode("utf-8")
            self.send_response(400)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def handle_load_state(self):
        try:
            with open(SAVE_FILE, "r", encoding="utf-8") as f:
                body = f.read().encode("utf-8")
            self.send_response(200)
        except FileNotFoundError:
            body = json.dumps({}).encode("utf-8")
            self.send_response(200)
        except Exception as err:
            body = json.dumps({"error": str(err)}).encode("utf-8")
            self.send_response(500)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _comp_data(self):
        """Stored data for ?comp=; ?refresh=1 re-fetches from the sites first."""
        qs = parse_qs(urlparse(self.path).query)
        comp = "women" if qs.get("comp", [""])[0] == "women" else "men"
        return get_comp_data(comp, force=bool(qs.get("refresh", [""])[0]))

    def handle_overview(self):
        try:
            d = self._comp_data()
            self._json(200, {"results": d.get("results", []), "upcoming": d.get("upcoming", []), "fetchedAt": d.get("fetchedAt")})
        except Exception as err:
            self._json(502, {"error": str(err)})

    def handle_sync_status(self):
        qs = parse_qs(urlparse(self.path).query)
        comp = qs.get("comp", [""])[0]
        if qs.get("refresh", [""])[0] and comp in ("men", "women"):
            refresh_comp(comp)
        self._json(200, public_sync_status())

    def handle_stream_state(self):
        try:
            self._json(200, stream_state(parse_qs(urlparse(self.path).query)))
        except Exception as err:
            self._json(502, {"error": str(err)})

    def handle_stream_matches(self):
        try:
            self._json(200, {"matches": stream_matches(), "config": stream_config()})
        except Exception as err:
            self._json(502, {"error": str(err)})

    def _nocache_json(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_range_file(self, path, ctype):
        """A file with support for Range requests (a video player asks for pieces)."""
        size = os.path.getsize(path)
        start, end, code = 0, size - 1, 200
        mt = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range", "") or "")
        if mt and (mt.group(1) or mt.group(2)):
            if mt.group(1):
                start = int(mt.group(1))
                end = int(mt.group(2)) if mt.group(2) else size - 1
            else:
                start = max(0, size - int(mt.group(2)))
            end = min(end, size - 1)
            if start > end:
                self.send_response(416)
                self.send_header("Content-Range", "bytes */%d" % size)
                self.end_headers()
                return
            code = 206
        with open(path, "rb") as f:
            f.seek(start)
            data = f.read(end - start + 1)
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "public, max-age=3600")
        if code == 206:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def handle_narrow_put(self):
        try:
            length = int(self.headers.get("Content-Length", 0))
            if length <= 0 or length > 200000:
                return self._send_json(413, {"error": "te groot"})
            data = _clean_narrow(json.loads(self.rfile.read(length).decode("utf-8")))
            ig_changed = data.get("instagram") != narrow_data().get("instagram")
            os.makedirs(DATA_DIR, exist_ok=True)
            tmp = NARROW_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f)
            os.replace(tmp, NARROW_FILE)
            if ig_changed:
                threading.Thread(target=ig_refresh, args=(True,), daemon=True).start()          # new feed URLs: fetch right away
            self._send_json(200, data)
        except Exception as err:
            self._send_json(400, {"error": str(err)})

    def handle_stream_config_put(self):
        try:
            length = int(self.headers.get("Content-Length", 0))
            if length <= 0 or length > 20000:
                return self._send_json(413, {"error": "te groot"})
            cfg = _clean_stream_config(json.loads(self.rfile.read(length).decode("utf-8")))
            os.makedirs(DATA_DIR, exist_ok=True)
            tmp = STREAM_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(cfg, f)
            os.replace(tmp, STREAM_FILE)
            self._send_json(200, cfg)
        except Exception as err:
            self._send_json(400, {"error": str(err)})

    def handle_standings_history(self):
        """GET /api/standings-history?comp=men|women : the saved weekly tables, newest first.
        POST { comp, action: "save" | "delete", week? } : save the current table now (under its week), or delete a week."""
        params = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
        if self.command == "POST":
            try:
                length = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(length).decode("utf-8")) if 0 < length < 10_000 else {}
                if isinstance(body, dict):
                    params.update({k: v for k, v in body.items() if isinstance(v, (str, int, float))})
            except ValueError:
                return self._json(400, {"error": "ongeldige JSON"})
        comp = "women" if str(params.get("comp", "")) == "women" else "men"
        try:
            action = str(params.get("action", ""))
            if self.command == "POST" and action == "save":
                if not snapshot_standings(comp, get_comp_data(comp, force=True), manual=True):
                    return self._json(409, {"error": "geen stand of uitslagen beschikbaar om op te slaan"})
            elif self.command == "POST" and action == "delete":
                week = str(params.get("week", ""))
                with history_lock:
                    h = _history_load()
                    h.get(comp, {}).pop(week, None)
                    _history_save(h)
            self._json(200, {"comp": comp, "snapshots": standings_history(comp)})
        except Exception as err:
            self._json(502, {"error": str(err)})

    def handle_movers(self):
        try:
            qs = parse_qs(urlparse(self.path).query)
            comp = "women" if qs.get("comp", [""])[0] == "women" else "men"
            self._json(200, compute_movers(comp, qs.get("since", ["0"])[0], force=bool(qs.get("refresh", [""])[0])))
        except Exception as err:
            self._json(502, {"error": str(err)})

    def handle_results(self):
        try:
            d = self._comp_data()
            self._json(200, {"results": legacy_results(d), "fetchedAt": d.get("fetchedAt")})
        except Exception as err:
            self._json(502, {"error": str(err)})

    def handle_schedule(self):
        try:
            d = self._comp_data()
            comp = "women" if parse_qs(urlparse(self.path).query).get("comp", [""])[0] == "women" else "men"
            self._json(200, {"fixtures": legacy_schedule(d, comp), "fetchedAt": d.get("fetchedAt")})
        except Exception as err:
            self._json(502, {"error": str(err)})

    def handle_standings(self):
        try:
            d = self._comp_data()
            self._json(200, {"standings": d.get("standings", []), "fetchedAt": d.get("fetchedAt")})
        except Exception as err:
            self._json(502, {"error": str(err)})

    def end_headers(self):
        # Always revalidate: otherwise a browser keeps running an older script.js/CSV after a deploy.
        self.send_header("Cache-Control", "no-cache, must-revalidate")
        hdrs = getattr(self, "headers", None)           # missing when the request line itself was malformed
        origin = hdrs.get("Origin") if hdrs else None
        if origin and self.path.startswith(("/api/thumbnail", "/exports/")) and cors_allowed(origin):
            # the thumbnail API may be called straight from the browser by the allowed sites (admin, LiveDirector)
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Access-Control-Expose-Headers", "X-Export-Url, Content-Disposition")
            self.send_header("Access-Control-Max-Age", "86400")
        super().end_headers()

    def do_OPTIONS(self):   # CORS preflight (a POST with a JSON body asks first)
        self.send_response(204)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, format, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), format % args))


if __name__ == "__main__":
    auth.init(DATA_DIR)
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"Serving {STATIC_DIR} on port {PORT}")
    threading.Thread(target=_monitor_loop, daemon=True).start()
    threading.Thread(target=_platform_loop, daemon=True).start()
    threading.Thread(target=_ig_loop, daemon=True).start()
    server.serve_forever()
