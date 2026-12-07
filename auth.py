"""
Login for the ByTomorrow Graphics server: accounts, sessions, per-client access and invitations.

- Accounts live in DATA_DIR/users.json (passwords as salted PBKDF2 hashes, invitation tokens and sessions as SHA-256 hashes).
- The admin account comes from the environment (ADMIN_EMAIL + ADMIN_PASSWORD), so the password is never in the code and nobody
  can claim the admin account by being the first visitor. Other users are invited by the admin with a link.
- The login only switches on once an admin account exists, so a deploy without those variables keeps working as before.
- What stays public (the thumbnail API, the narrowcasting screen, the stream dashboards, exports, read-only match data) and what
  needs a login or a specific right is decided in rule().

Access rights ("access") of a user: a list of
    men, women, hnl, lvl, knltb, byt        the clients (SHL, SHLW, HandbalNL, Lotto Volley League, KNLTB, Socials)
    narrowcasting                           the narrowcasting management page
    settings                                Settings and the stream-dashboard setup
Admins can do everything and manage the accounts.
"""

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from urllib.parse import unquote, urlparse

CLIENTS = ("men", "women", "hnl", "lvl", "knltb", "byt")
RIGHTS = CLIENTS + ("narrowcasting", "settings")
SESSION_DAYS = 30
INVITE_DAYS = 7
MIN_PASSWORD = 10
COOKIE = "bt_session"
PBKDF2_ROUNDS = 310_000

_lock = threading.RLock()
_dir = None
_users_file = None
_sessions_file = None
_state = {"users": {}, "sessions": {}}
INTERNAL_KEY = secrets.token_urlsafe(32)      # sent by our own headless browser (thumbnail renderer) so it is not asked to log in


# ---------------------------------------------------------------------------
# storage
# ---------------------------------------------------------------------------
def _sha(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def _hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), PBKDF2_ROUNDS).hex()
    return salt, h


def _check_password(user, password):
    if not user or not user.get("hash"):
        return False
    _, h = _hash_password(password, user["salt"])
    return hmac.compare_digest(h, user["hash"])


def _save():
    os.makedirs(_dir, exist_ok=True)
    for path, data in ((_users_file, {"users": _state["users"]}), (_sessions_file, {"sessions": _state["sessions"]})):
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)


def init(data_dir):
    """Loads the accounts and creates the admin from ADMIN_EMAIL / ADMIN_PASSWORD when it does not exist yet."""
    global _dir, _users_file, _sessions_file
    _dir = data_dir
    _users_file = os.path.join(data_dir, "users.json")
    _sessions_file = os.path.join(data_dir, "sessions.json")
    for path, key in ((_users_file, "users"), (_sessions_file, "sessions")):
        try:
            with open(path, "r", encoding="utf-8") as f:
                _state[key] = json.load(f).get(key, {})
        except (OSError, ValueError):
            _state[key] = {}
    email, password = (os.environ.get("ADMIN_EMAIL") or "").strip().lower(), os.environ.get("ADMIN_PASSWORD") or ""
    _state["why"] = ("ADMIN_EMAIL ontbreekt of is leeg" if not email else "ADMIN_PASSWORD ontbreekt of is leeg" if not password
                     else f"ADMIN_PASSWORD is korter dan {MIN_PASSWORD} tekens" if len(password) < MIN_PASSWORD else "")
    if email and password:
        if len(password) < MIN_PASSWORD:
            print(f"auth: ADMIN_PASSWORD is shorter than {MIN_PASSWORD} characters; the admin account is not created")
        else:
            with _lock:
                u = _find_email(email)
                if u is None:
                    salt, h = _hash_password(password)
                    uid = secrets.token_hex(6)
                    _state["users"][uid] = {"id": uid, "email": email, "name": "Admin", "role": "admin", "access": list(RIGHTS), "salt": salt, "hash": h,
                                            "created": int(time.time()), "lastLogin": 0, "disabled": False, "invite": None}
                    _save()
                    print(f"auth: admin account {email} created")
                elif os.environ.get("ADMIN_PASSWORD_RESET") == "1":
                    u["salt"], u["hash"] = _hash_password(password)
                    u["role"], u["disabled"] = "admin", False
                    _state["sessions"] = {k: v for k, v in _state["sessions"].items() if v.get("uid") != u["id"]}
                    _save()
                    print(f"auth: password of admin {email} reset from ADMIN_PASSWORD (remove ADMIN_PASSWORD_RESET afterwards)")
    print("auth: login is " + ("ON" if enabled() else "OFF (set ADMIN_EMAIL and ADMIN_PASSWORD to switch it on)"))


def _find_email(email):
    email = (email or "").strip().lower()
    for u in _state["users"].values():
        if u["email"] == email:
            return u
    return None


def why_off():
    """Why the login is off (shown to the visitor, so the admin can see what is missing in Railway)."""
    return _state.get("why") or ("nog geen admin-account" if not enabled() else "")


def enabled():
    with _lock:
        return any(u["role"] == "admin" and not u.get("disabled") and u.get("hash") for u in _state["users"].values())


def public_user(u):
    return {"id": u["id"], "email": u["email"], "name": u.get("name") or u["email"], "role": u["role"],
            "access": list(RIGHTS) if u["role"] == "admin" else [a for a in u.get("access", []) if a in RIGHTS]}


# ---------------------------------------------------------------------------
# sessions
# ---------------------------------------------------------------------------
def new_session(uid):
    token = secrets.token_urlsafe(32)
    with _lock:
        now = int(time.time())
        _state["sessions"] = {k: v for k, v in _state["sessions"].items() if v["exp"] > now}      # drop the expired ones
        _state["sessions"][_sha(token)] = {"uid": uid, "exp": now + SESSION_DAYS * 86400}
        _state["users"][uid]["lastLogin"] = now
        _save()
    return token


def end_session(token):
    with _lock:
        if _state["sessions"].pop(_sha(token or ""), None) is not None:
            _save()


def _kill_sessions(uid):
    _state["sessions"] = {k: v for k, v in _state["sessions"].items() if v.get("uid") != uid}


def parse_cookie(header):
    for part in (header or "").split(";"):
        k, _, v = part.strip().partition("=")
        if k == COOKIE:
            return v
    return ""


def _expired(u):
    """An account can have an end date ("expires", epoch seconds); admins never expire."""
    e = u.get("expires") or 0
    return bool(e) and u.get("role") != "admin" and e < time.time()


def _clean_expires(v):
    try:
        v = int(v or 0)
    except (TypeError, ValueError):
        raise ValueError("Dat is geen geldige einddatum.")
    if v < 0:
        raise ValueError("Dat is geen geldige einddatum.")
    return v


def user_from_token(token):
    if not token:
        return None
    with _lock:
        s = _state["sessions"].get(_sha(token))
        if not s or s["exp"] < time.time():
            return None
        u = _state["users"].get(s["uid"])
        return u if u and not u.get("disabled") and not _expired(u) else None


def cookie_header(token, secure, clear=False):
    attrs = [f"{COOKIE}={'' if clear else token}", "Path=/", "HttpOnly", "SameSite=Lax", f"Max-Age={0 if clear else SESSION_DAYS * 86400}"]
    if secure:
        attrs.append("Secure")
    return "; ".join(attrs)


# ---------------------------------------------------------------------------
# login attempts (a small brake on guessing)
# ---------------------------------------------------------------------------
_fails = {}


def throttled(key):
    now = time.time()
    with _lock:
        n = [t for t in _fails.get(key, []) if now - t < 600]
        _fails[key] = n
        return len(n) >= 8


def note_fail(key):
    with _lock:
        _fails.setdefault(key, []).append(time.time())


def clear_fails(key):
    with _lock:
        _fails.pop(key, None)


# ---------------------------------------------------------------------------
# actions
# ---------------------------------------------------------------------------
def login(email, password, ip):
    """Returns (token, user) or raises ValueError with a message for the visitor."""
    key = f"{ip}|{(email or '').strip().lower()}"
    if throttled(key):
        raise ValueError("Te veel pogingen. Probeer het over een paar minuten opnieuw.")
    with _lock:
        u = _find_email(email)
        ok = u is not None and not u.get("disabled") and _check_password(u, password or "")
        if u is None:                      # equal work for unknown accounts, so the time does not give them away
            _hash_password(password or "x")
    if not ok:
        note_fail(key)
        raise ValueError("E-mailadres of wachtwoord klopt niet.")
    clear_fails(key)
    if _expired(u):
        raise ValueError("Dit account is verlopen. Vraag de admin om het te verlengen.")
    return new_session(u["id"]), u


def _clean_access(access):
    return [a for a in (access or []) if a in RIGHTS]


def _new_invite(u):
    token = secrets.token_urlsafe(24)
    u["invite"] = {"hash": _sha(token), "exp": int(time.time()) + INVITE_DAYS * 86400}
    return token


def create_user(email, name, access, role="user", expires=0):
    email = (email or "").strip().lower()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise ValueError("Dat is geen geldig e-mailadres.")
    with _lock:
        if _find_email(email):
            raise ValueError("Er is al een account met dit e-mailadres.")
        uid = secrets.token_hex(6)
        u = {"id": uid, "email": email, "name": (name or "").strip()[:80] or email.split("@")[0], "role": "admin" if role == "admin" else "user",
             "access": _clean_access(access), "salt": "", "hash": "", "created": int(time.time()), "lastLogin": 0, "disabled": False, "invite": None,
             "expires": 0 if role == "admin" else _clean_expires(expires)}
        token = _new_invite(u)
        _state["users"][uid] = u
        _save()
        return u, token


def reinvite(uid):
    with _lock:
        u = _state["users"].get(uid)
        if not u:
            raise ValueError("Onbekende gebruiker.")
        token = _new_invite(u)
        _save()
        return u, token


def _admins_left(excluding=None):
    return [u for u in _state["users"].values() if u["role"] == "admin" and not u.get("disabled") and u["id"] != excluding]


def update_user(uid, patch, acting_id):
    with _lock:
        u = _state["users"].get(uid)
        if not u:
            raise ValueError("Onbekende gebruiker.")
        if "name" in patch:
            u["name"] = str(patch["name"]).strip()[:80] or u["name"]
        if "access" in patch:
            u["access"] = _clean_access(patch["access"])
        if "role" in patch:
            role = "admin" if patch["role"] == "admin" else "user"
            if role != "admin" and u["role"] == "admin" and not _admins_left(uid):
                raise ValueError("Er moet minstens één admin overblijven.")
            u["role"] = role
        if "expires" in patch:
            if u["role"] == "admin":
                raise ValueError("Een admin-account kan niet verlopen.")
            u["expires"] = _clean_expires(patch["expires"])
        if "disabled" in patch:
            dis = bool(patch["disabled"])
            if dis and u["role"] == "admin" and not _admins_left(uid):
                raise ValueError("De laatste admin kan niet worden uitgezet.")
            if dis and uid == acting_id:
                raise ValueError("Je kunt jezelf niet uitzetten.")
            u["disabled"] = dis
            if dis:
                _kill_sessions(uid)
        _save()
        return u


def delete_user(uid, acting_id):
    with _lock:
        u = _state["users"].get(uid)
        if not u:
            raise ValueError("Onbekende gebruiker.")
        if uid == acting_id:
            raise ValueError("Je kunt jezelf niet verwijderen.")
        if u["role"] == "admin" and not _admins_left(uid):
            raise ValueError("De laatste admin kan niet worden verwijderd.")
        del _state["users"][uid]
        _kill_sessions(uid)
        _save()


def list_users():
    with _lock:
        now = time.time()
        out = []
        for u in sorted(_state["users"].values(), key=lambda x: (x["role"] != "admin", x["email"])):
            inv = u.get("invite")
            out.append({**public_user(u), "disabled": bool(u.get("disabled")), "lastLogin": u.get("lastLogin", 0), "created": u.get("created", 0),
                        "pending": bool(inv) and not u.get("hash"), "inviteExpired": bool(inv) and inv["exp"] < now,
                        "expires": u.get("expires", 0), "expired": _expired(u)})
        return out


def invite_info(token):
    h = _sha(token or "")
    with _lock:
        for u in _state["users"].values():
            inv = u.get("invite")
            if inv and hmac.compare_digest(inv["hash"], h) and inv["exp"] > time.time():
                return u
    return None


def accept_invite(token, password, name):
    if len(password or "") < MIN_PASSWORD:
        raise ValueError(f"Kies een wachtwoord van minstens {MIN_PASSWORD} tekens.")
    with _lock:
        u = invite_info(token)
        if not u:
            raise ValueError("Deze uitnodiging is niet (meer) geldig. Vraag de admin om een nieuwe link.")
        u["salt"], u["hash"] = _hash_password(password)
        u["invite"] = None
        if (name or "").strip():
            u["name"] = name.strip()[:80]
        _kill_sessions(u["id"])
        _save()
        return new_session(u["id"]), u


def change_password(u, current, password):
    if len(password or "") < MIN_PASSWORD:
        raise ValueError(f"Kies een wachtwoord van minstens {MIN_PASSWORD} tekens.")
    with _lock:
        if not _check_password(u, current or ""):
            raise ValueError("Je huidige wachtwoord klopt niet.")
        u["salt"], u["hash"] = _hash_password(password)
        _save()


# ---------------------------------------------------------------------------
# what needs a login
# ---------------------------------------------------------------------------
# keys of stored items and photos start with the client they belong to
_TH_CLIENT = {"shl": "men", "shlmail": "men", "shlrank": "men", "shlh2h": "men", "potm": "men", "shlw": "women", "nextmen": "hnl", "nextwomen": "hnl",
              "lvlm": "lvl", "lvlw": "lvl", "lvlmail": "lvl", "lvlwatch": "lvl"}


def client_of_key(key):
    p = (key or "").split(":")
    if not p or not p[0]:
        return None
    if p[0] in ("men", "women", "hnl", "lvl", "byt", "knltb"):
        return p[0]
    if p[0] == "nk":
        return "knltb"
    if p[0] == "th" and len(p) > 1:
        return _TH_CLIENT.get(p[1])
    if p[0] == "asset" and len(p) > 1 and p[1] in ("men", "women"):
        return p[1]
    return None


_PUBLIC_GET = ("/api/results", "/api/schedule", "/api/standings", "/api/movers", "/api/overview", "/api/sync-status", "/api/stream-state",
               "/api/stream-matches", "/api/stream-config", "/api/narrowcasting", "/api/weather", "/api/settings", "/api/logo", "/api/thumbnail")
_APP_PAGES = {"/", "/index.html"}
_PAGE_RIGHT = {"/narrowcasting-beheer.html": "narrowcasting", "/stream-setup.html": "settings"}


def rule(method, path):
    """What a request needs: None (public), "login", "admin", ("right", name) or ("key", item key)."""
    u = urlparse(path)
    p = u.path
    if p.startswith("/api/"):
        if p.startswith("/api/auth/"):
            return None
        if p.startswith("/api/admin/"):
            return "admin"
        if p.startswith("/api/thumbnail"):
            return None                                                  # the thumbnail API (admin, LiveDirector) stays open
        if method in ("GET", "HEAD", "OPTIONS"):
            if p.startswith(_PUBLIC_GET):
                return None
            if p.startswith(("/api/item", "/api/photo")):
                q = dict(x.split("=", 1) for x in u.query.split("&") if "=" in x)
                return ("key", unquote(q.get("key", ""))) if p.startswith("/api/photo") or p == "/api/item" else ("right", "settings")
            if p.startswith("/api/backup"):
                return "admin"
            return "login"
        # writes
        if p == "/api/narrowcasting-vrijmibo-close":
            return None                                                  # the button on the screen itself
        if p.startswith("/api/narrowcasting"):
            return ("right", "narrowcasting")
        if p.startswith(("/api/stream-config", "/api/settings", "/api/logo")):
            return ("right", "settings")
        if p.startswith("/api/restore"):
            return "admin"
        if p.startswith("/api/standings-history"):
            return "login"
        if p.startswith(("/api/item", "/api/photo")) and not p.startswith("/api/items"):
            q = dict(x.split("=", 1) for x in u.query.split("&") if "=" in x)
            return ("key", unquote(q.get("key", "")))
        if p.startswith("/api/items"):
            return ("right", "settings")
        return "login"
    if p.startswith("/exports/"):
        return None
    if p == "/users.html" or p.startswith("/designresources"):
        return "admin"                                                   # users page and the design resources (pages and their files)
    if p in _PAGE_RIGHT:
        return ("right", _PAGE_RIGHT[p])
    if p in _APP_PAGES:
        return "login"
    return None                                                          # static files (scripts, styles, images, fonts) and the open pages


def allowed(user, req):
    """Is this user allowed to do what rule() asked for?"""
    if req is None:
        return True
    if user is None:
        return False
    if user["role"] == "admin":
        return True
    if req == "login":
        return True
    if req == "admin":
        return False
    kind, val = req
    access = user.get("access", [])
    if kind == "right":
        return val in access
    if kind == "key":
        c = client_of_key(val)
        return c is None or c in access
    return False
