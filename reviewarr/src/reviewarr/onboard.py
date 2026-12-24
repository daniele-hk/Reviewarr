"""0.8.18 The first sign-in: the admin's setup in five steps, the Getting started list on Home, and a lighter
setup for invited users. Only the signed-in user's own state is kept here, in their prefs ("intro"):
  "todo"  an account made from 0.8.18 on, not through its setup yet (the setup opens by itself);
  "done"  through it, or closed for later (Home shows Getting started to admins until it is complete or closed);
  missing an account older than 0.8.18 (nothing opens by itself; See the introduction again still works).
The setup saves through the routes that already exist (integrations, master key, scan, import): nothing here writes a
setting, a key or a review. The facts for the admin's list are yes / no only (never a key, an address or a name)."""
from .db import db, get_prefs, set_prefs

SERVICES = ("tautulli_key", "tracearr_key", "radarr_key", "sonarr_key", "mdblist_key", "omdb_key", "trakt_client_id", "anthropic_key",
            "openai_key", "gemini_key", "compatible_key")


def mark_new(username):
    """A new account opens its setup at the first sign-in."""
    p = get_prefs(username)
    p["intro"] = {"state": "todo", "gs_closed": False}
    set_prefs(username, p)


def _intro(p):
    v = p.get("intro")
    return v if isinstance(v, dict) and v.get("state") in ("todo", "done") else {}


def state(username, admin):
    from .settings import load_settings
    p = get_prefs(username)
    it = _intro(p)
    with db() as c:
        reviews = c.execute("SELECT COUNT(*) FROM reviews WHERE owner = ? AND (title != '' OR body != '')", (username,)).fetchone()[0]
    out = {"state": it.get("state", ""), "gs_closed": bool(it.get("gs_closed")), "admin": bool(admin), "reviews": reviews}
    if admin:
        from . import tmdb
        from .auth import user_count
        from .library import media_configured
        from .secretbox import get_secret
        sec = load_settings()["security"]
        out.update(key_saved=bool(sec.get("acknowledged")), key_shown=bool(sec.get("key_revealed")), server=bool(media_configured()),
                   tmdb=bool(tmdb.key()), services=sum(1 for k in SERVICES if get_secret(k)), people=user_count() > 1)
    return out


def act(username, action):
    """'done' (setup finished or left for later), 'close' (Getting started closed), 'again' (See the introduction again)."""
    p = get_prefs(username)
    it = _intro(p) or {"state": "done", "gs_closed": False}
    if action == "done":
        it["state"] = "done"
    elif action == "close":
        it.update(state="done", gs_closed=True)
    elif action == "again":
        it.update(state="todo", gs_closed=False)
    else:
        return False
    p["intro"] = it
    set_prefs(username, p)
    return True
