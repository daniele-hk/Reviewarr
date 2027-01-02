"""0.7.4: each user's own AI keys (Anthropic, OpenAI, Gemini, an OpenAI compatible server).

- The key is a secret like every other one: encrypted by secretbox in `secrets` as "aikey:<provider>:<user>", never sent
  back to the browser, registered for log redaction. Model and address are plain values in the user's prefs.
- Requests made with a user's key go through util.urlopen with own_origins: the admin's integrations (Plex, Radarr,
  the admin's own OpenAI compatible server...) never count for them, so a user can never reach the admin's local
  network by typing one of those addresses. A home server (private, Tailscale or plain http address) is used only
  after an admin allowed that host and port for that user (approved(), table ai_hosts), checked at every request.
- No user name or password in the address.
"""
import ipaddress
import threading
import time
import urllib.parse

from .db import change_prefs, db, get_prefs
from .netguard import is_public, origin
from .secretbox import get_secret, set_secret
from .util import now

PROVIDERS = ("anthropic", "openai", "gemini", "compatible")
MAX_URL = 300
ASK = "ask"                      # the chosen key was removed: "Generate here" waits for another choice
READS_PER_MINUTE = 10            # model lists and tests per user: Reviewarr is not a free proxy
DRAFTS_PER_MINUTE = 6            # "Generate here" per user, whatever the key
_reads = {}
_lock = threading.Lock()


def _secret(owner, provider):
    return "aikey:%s:%s" % (provider, (owner or "").lower())


def secret_names(owner):
    return [_secret(owner, p) for p in PROVIDERS]


def _conf(owner):
    raw = get_prefs(owner).get("ai_keys")
    return raw if isinstance(raw, dict) else {}


def _entry(owner, provider):
    e = _conf(owner).get(provider)
    e = e if isinstance(e, dict) else {}
    return {"model": str(e.get("model") or "")[:150], "url": str(e.get("url") or "")[:MAX_URL]}


# ---------------------------------------------------------------- a server on the home network (admin's approval)
# Reviewarr connects from the admin's network: a private, Tailscale (100.64.0.0/10) or plain http address always
# points there. Such an address is used for a user only after an admin allowed exactly that host and port for that
# user (table ai_hosts). An admin's own address needs no request: allowed while their role is admin (read at each use).
HOME_NETS = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "fc00::/7"))


def _is_admin(owner):
    from .auth import get_user
    return (get_user(owner) or {}).get("role") == "admin"


def approved(owner):
    """The (host, port) origins this user's own AI server may use on the home network, read now."""
    if not owner:
        return frozenset()
    with db() as c:
        rows = c.execute("SELECT host, port FROM ai_hosts WHERE owner = ? AND state = 'allowed'", (owner,)).fetchall()
    out = {(h, int(p)) for h, p in rows}
    if _is_admin(owner):
        url = stored_url(owner)
        if url and home_origin(url)[1]:
            out.add(origin(url))
    return frozenset(out)


def home_origin(url):
    """(problem, origin): origin when the address needs an admin's approval (plain http, or a private or Tailscale
    address), problem when it can never be used. No DNS here: a name in an https:// address is checked by netguard
    when Reviewarr connects, and refused there if it leads to the local network."""
    if not url:
        return "Enter the address first.", None
    if len(url) > MAX_URL or any(c.isspace() for c in url):
        return "That address does not look valid.", None
    try:
        u = urllib.parse.urlparse(url)
        u.port   # noqa: B018 (raises on a bad port)
    except ValueError:
        return "That address does not look valid.", None
    if u.scheme not in ("http", "https") or not u.hostname:
        return "The address must start with https:// (or http:// for a server on your home network)", None
    if u.username or u.password:
        return "Put the key in the Key field, not in the address.", None
    if u.query or u.fragment or "?" in url or "#" in url:   # an empty one too: what is added at the end would be lost in it
        return "Use the base address only, for example https://openrouter.ai/api/v1", None
    try:
        ip = ipaddress.ip_address(u.hostname.strip("[]"))
    except ValueError:
        ip = None
    if ip is not None and not is_public(ip):
        if not any(ip.version == n.version and ip in n for n in HOME_NETS):   # loopback, link-local, metadata...
            return "That address cannot be used.", None
        return None, origin(url)
    if u.scheme == "http":
        if ip is not None:
            return "Use an https:// address. Plain http is allowed only for a server on your home network.", None
        # a name: Reviewarr would look it up in the admin's DNS. A home server is asked for by its IP address only.
        return "For a server on your home network use its IP address, for example http://192.168.1.20:11434/v1", None
    return None, None


def url_problem(url, allowed=frozenset()):
    """A message when this address cannot be used now (allowed: the origins approved for that user), else None."""
    problem, home = home_origin(url)
    if problem:
        return problem
    if home and home not in allowed:
        return "An admin must allow %s:%d for you before Reviewarr connects to it." % home
    return None


def check_url(owner, url):
    """url_problem for this user (their approved origins count, nobody else's)."""
    return url_problem(url, approved(owner))


def host_state(owner, home):
    if not home:
        return None
    with db() as c:
        r = c.execute("SELECT state, decided, decided_by FROM ai_hosts WHERE owner = ? AND host = ? AND port = ?",
                      (owner, home[0], home[1])).fetchone()
    return {"state": r[0], "decided": r[1], "by": r[2]} if r else None


def ask_admins(owner, home):
    """A waiting request for this host and port (once: a refused one stays refused until an admin changes it)."""
    from .logs import log
    from .notify import event
    with db() as c:
        # 0.9.8: one waiting request for each user, the last one: the address it replaces and its notices go
        if c.execute("SELECT 1 FROM ai_hosts WHERE owner = ? AND host = ? AND port = ?", (owner, home[0], home[1])).fetchone() is None:
            c.execute("DELETE FROM ai_hosts WHERE owner = ? AND state = 'waiting'", (owner,))
            start = "ai-host:%s:" % owner.lower()
            c.execute("DELETE FROM notices WHERE substr(dkey, 1, ?) = ? AND read = 0", (len(start), start))
        cur = c.execute("INSERT OR IGNORE INTO ai_hosts (owner, host, port, state, asked) VALUES (?, ?, ?, 'waiting', ?)",
                        (owner, home[0], home[1], now()))
        c.commit()
        if not cur.rowcount:
            return False
        admins = [r[0] for r in c.execute("SELECT username FROM users WHERE role = 'admin'")]
    log("security", "%s asks to use an AI server on the home network: %s:%d" % (owner, home[0], home[1]), "warn")
    for a in admins:
        event(a, "ai-host", "%s asks to use an AI server on your network" % owner, "%s:%d" % home,
              "#/settings/users", "ai-host:%s:%s:%d:%s" % (owner.lower(), home[0], home[1], now()))   # 0.8.10: bell and channels
    return True


def hosts():
    """Every request, for Settings › Users (admins)."""
    with db() as c:
        rows = c.execute("SELECT owner, host, port, state, asked, decided, decided_by FROM ai_hosts "
                         "ORDER BY state = 'allowed', asked DESC").fetchall()
    return [dict(zip(("owner", "host", "port", "state", "asked", "decided", "by"), r)) for r in rows]


def decide(owner, host, port, allow, by):
    """Allow, refuse or revoke one request that exists. Returns False when there is no such request."""
    from .logs import log
    from .notify import add_notice
    state = "allowed" if allow else "refused"
    with db() as c:
        cur = c.execute("UPDATE ai_hosts SET state = ?, decided = ?, decided_by = ? WHERE owner = ? AND host = ? AND port = ?",
                        (state, now(), by, owner, host, port))
        c.commit()
    if not cur.rowcount:
        return False
    log("security", "AI server %s:%d %s for %s" % (host, port, "allowed" if allow else "not allowed", owner), "warn" if allow else "info")
    text = ("Your AI server %s:%d was allowed. Pick a model in Settings › Review assistant." if allow
            else "Your AI server %s:%d is not allowed. Ask an admin, or use a public https:// address.") % (host, port)
    add_notice(owner, "ai-host", text, "", "#/settings/reviews/assistant", "ai-host-done:%s:%d:%s" % (host, port, now()), [])
    return True


def status(owner):
    """{provider: {set, model, url}} for the user's own settings page: never the key."""
    out = {}
    for p in PROVIDERS:
        e = _entry(owner, p)
        has_key = bool(get_secret(_secret(owner, p)))
        out[p] = {"set": has_key or (p == "compatible" and bool(e["url"])), "key": has_key, "model": e["model"],
                  "url": e["url"] if p == "compatible" else ""}
    used = usage(owner)
    for p in PROVIDERS:
        out[p]["drafts"] = used.get("own:" + p, 0)
    url = out["compatible"]["url"]
    home = home_origin(url)[1] if url else None
    if home:   # a home server: waiting, allowed or refused (an admin's own is allowed while they are admin)
        st = host_state(owner, home) or {"state": "refused", "decided": "", "by": ""}
        if home in approved(owner):
            st = dict(st, state="allowed")
        out["compatible"]["home"] = dict(st, origin="%s:%d" % home)
    return out


def ready(owner):
    """The providers this user can draft with on their own key (model chosen, key or address set)."""
    out = []
    for p in PROVIDERS:
        c = creds(owner, p)
        if c:
            out.append(p)
    return out


def creds(owner, provider):
    """{key, model, url, own} to draft with, or None when not ready. url only for compatible."""
    if not owner or provider not in PROVIDERS:
        return None
    e = _entry(owner, provider)
    key = get_secret(_secret(owner, provider))
    if not e["model"]:
        return None
    if provider == "compatible":
        if not e["url"] or check_url(owner, e["url"]):
            return None
    elif not key:
        return None
    return {"key": key, "model": e["model"], "url": e["url"].rstrip("/"), "own": approved(owner)}


def stored_key(owner, provider):
    return get_secret(_secret(owner, provider))


def stored_url(owner):
    return _entry(owner, "compatible")["url"]


def save(owner, provider, key=None, url=None, model=None):
    """key: None keeps the stored one, a string replaces it. Returns an error message or None."""
    if provider not in PROVIDERS:
        return "Unknown provider"
    e = _entry(owner, provider)
    if url is not None and provider == "compatible":
        url = url.strip().rstrip("/")
        problem, home = home_origin(url)
        if problem:
            return problem
        if home and not _is_admin(owner) and home not in approved(owner):
            ask_admins(owner, home)   # saved now, used once an admin allows it
        e["url"] = url
    if model is not None:
        e["model"] = model
    if key:
        set_secret(_secret(owner, provider), key)

    def change(prefs):
        conf = prefs.get("ai_keys") if isinstance(prefs.get("ai_keys"), dict) else {}
        prefs["ai_keys"] = dict(conf, **{provider: {"model": e["model"], "url": e["url"] if provider == "compatible" else ""}})
    change_prefs(owner, change)
    return None


def remove(owner, provider):
    """Returns False when there was nothing. 0.9.8: when "Generate here" was set on this key, no other one takes its place
    by itself (an admin's shared key belongs to somebody else): the user chooses again."""
    had = bool(stored_key(owner, provider)) or provider in _conf(owner)
    if not had:
        return False
    set_secret(_secret(owner, provider), "")

    def change(prefs):
        conf = prefs.get("ai_keys") if isinstance(prefs.get("ai_keys"), dict) else {}
        prefs["ai_keys"] = {k: v for k, v in conf.items() if k != provider}
        ai = prefs.get("ai")
        if isinstance(ai, dict) and ai.get("api") == "own:" + provider:
            ai["api"] = ASK
    change_prefs(owner, change)
    return True


def forget(owner):
    """A user deleted: their keys go (their prefs row goes with USER_TABLES)."""
    for p in PROVIDERS:
        set_secret(_secret(owner, p), "")


def may_read(owner):
    """False when this user read model lists too often in the last minute."""
    return _may("read", owner, READS_PER_MINUTE)


def may_draft(owner):
    """False when this user asked for too many drafts in the last minute."""
    return _may("draft", owner, DRAFTS_PER_MINUTE)


def _may(what, owner, limit):
    now = time.time()
    k = what + ":" + (owner or "").lower()
    with _lock:
        recent = [t for t in _reads.get(k, []) if now - t < 60]
        if len(recent) >= limit:
            _reads[k] = recent
            return False
        recent.append(now)
        _reads[k] = recent
        if len(_reads) > 1000:   # one entry per signed-in user: never grows past the users, trimmed anyway
            for old in [x for x, ts in _reads.items() if not ts or now - ts[-1] > 60]:
                _reads.pop(old, None)
    return True


# ---------------------------------------------------------------- drafts per month (0.7.4)
def _month():
    from .util import local_now
    return local_now().strftime("%Y-%m")


def count_draft(owner, choice):
    """One draft written: "own:<provider>" with the user's key, "<provider>" with a key an admin shares."""
    with db() as c:
        c.execute("INSERT INTO ai_usage (owner, month, choice, n) VALUES (?, ?, ?, 1) "
                  "ON CONFLICT(owner, month, choice) DO UPDATE SET n = n + 1", (owner, _month(), choice[:40]))
        c.commit()


def uncount_draft(owner, choice):
    """A draft counted beforehand that the provider did not write: given back."""
    with db() as c:
        c.execute("UPDATE ai_usage SET n = n - 1 WHERE owner = ? AND month = ? AND choice = ? AND n > 0", (owner, _month(), choice[:40]))
        c.commit()


def usage(owner):
    """{choice: drafts this month} of one user."""
    with db() as c:
        return dict(c.execute("SELECT choice, n FROM ai_usage WHERE owner = ? AND month = ?", (owner, _month())).fetchall())


def shared_drafts():
    """{user (lower case): drafts this month with the keys an admin shares}, for Settings › Users."""
    with db() as c:
        rows = c.execute("SELECT owner, SUM(n) FROM ai_usage WHERE month = ? AND choice NOT LIKE 'own:%' GROUP BY owner", (_month(),)).fetchall()
    return {o.lower(): n for o, n in rows}


def own_providers(owner):
    """The providers a user added (names only), for Settings › Users."""
    return [p for p, st in status(owner).items() if st["set"]]


def waiting_count():
    with db() as c:
        return c.execute("SELECT COUNT(*) FROM ai_hosts WHERE state = 'waiting'").fetchone()[0]


def remove_host(owner, host, port):
    """An admin removes a refused request from the list (the user may ask again). Allowed ones are revoked first."""
    with db() as c:
        cur = c.execute("DELETE FROM ai_hosts WHERE owner = ? AND host = ? AND port = ? AND state = 'refused'", (owner, host, port))
        c.commit()
    return bool(cur.rowcount)
