"""Review assistant: builds the prompt, opens a web chat (copy and paste) or drafts through an API."""
import json
import re
import urllib.error
import urllib.parse
import urllib.request

from .util import urlopen as _urlopen

from . import netguard
from .db import change_prefs, get_prefs, review_rows
from .secretbox import get_secret, secret_source
from .settings import integ, load_settings
from .util import safe_error, text, whole

DEFAULT_INSTRUCTIONS = ("Write in the first person, in a natural and personal voice, without spoilers. "
                        "Never use hyphens or dashes of any kind. Put the title of the work, and any other title "
                        "you mention, in double quotes.")
INSTRUCTIONS_MAX = 12000   # characters. Longer texts are refused with a message, never cut (0.9.9)
NOTES_MAX = 5000   # the impressions typed for one draft: as many as a draft and a quick note keep
DEFAULT_AI = {"mode": "web", "provider": "claude", "link": "", "label": "", "language": "English",
              "instructions": DEFAULT_INSTRUCTIONS, "min_chars": 800, "max_chars": 2000, "samples": True,
              "api": "", "push_rating": True, "dislike_upto": 5, "like_from": 6,   # 0.8.13: Jellyfin / Emby thumbs
              "push_watched": True}   # 0.8.14: Mark watched / unwatched also on the servers (off: in Reviewarr only)

WEB = {   # {q} is replaced by the URL-encoded prompt when the service accepts it in the link
    "claude": {"name": "Claude", "url": "https://claude.ai/new?q={q}"},
    "chatgpt": {"name": "ChatGPT", "url": "https://chatgpt.com/?q={q}"},
    "perplexity": {"name": "Perplexity", "url": "https://www.perplexity.ai/search?q={q}"},
    "gemini": {"name": "Gemini", "url": "https://gemini.google.com/app"},
    "custom": {"name": "AI chat", "url": ""},
}
ANTHROPIC_MAX_TOKENS = 16000
API = {"anthropic": "Anthropic (Claude)", "openai": "OpenAI", "gemini": "Google Gemini", "compatible": "OpenAI compatible"}


def ai_prefs(owner):
    p = dict(DEFAULT_AI)
    p.update({k: v for k, v in (get_prefs(owner).get("ai") or {}).items() if k in DEFAULT_AI})
    return p


def save_ai_prefs(owner, b):
    p = ai_prefs(owner)
    errors = []
    if "mode" in b:
        p["mode"] = "api" if b["mode"] == "api" else "web"
    if "provider" in b:
        p["provider"] = text(b["provider"]) if text(b["provider"]) in WEB else "claude"
    if "link" in b:
        link = text(b.get("link")).strip()
        if link and not re.match(r"^https://[^\s<>\"']+$", link):
            errors.append("The chat link must start with https://")
        else:
            p["link"] = link[:500]
    if "label" in b:
        p["label"] = re.sub(r"[\x00-\x1f<>]", "", text(b.get("label")).strip())[:40]
    if "language" in b:
        p["language"] = text(b.get("language")).strip()[:40] or "English"
    if "instructions" in b:
        words = text(b.get("instructions")).strip()
        if len(words) > INSTRUCTIONS_MAX:
            errors.append("Your instructions are too long: %s characters, at most %s. Nothing was saved." % (format(len(words), ","), format(INSTRUCTIONS_MAX, ",")))
        else:
            p["instructions"] = words or DEFAULT_INSTRUCTIONS
    for k, lo, hi in (("min_chars", 100, 20000), ("max_chars", 200, 20000)):
        if k in b:
            n = whole(b[k], None, -10 ** 9, 10 ** 9)
            if n is None:
                errors.append("Character limits must be numbers")
            else:
                p[k] = min(max(n, lo), hi)
    if p["min_chars"] > p["max_chars"]:
        errors.append("The minimum length is greater than the maximum")
    for k in ("samples", "push_rating", "push_watched"):
        if k in b:
            p[k] = bool(b[k])
    if "dislike_upto" in b or "like_from" in b:   # 0.8.13: Dislike up to N (0 = never), Like from M (M > N)
        lo, hi = whole(b.get("dislike_upto", p.get("dislike_upto", 5)), None, 0, 9), whole(b.get("like_from", p.get("like_from", 6)), None, 1, 10)
        if lo is None or hi is None or hi <= lo:
            errors.append("Like must start above Dislike")
        else:
            p["dislike_upto"], p["like_from"] = lo, hi
    if "api" in b:   # a key the admin shares ("openai") or the user's own one ("own:openai", 0.7.4)
        v = text(b["api"])
        p["api"] = v if v in API or v == "ask" or (v.startswith("own:") and v[4:] in API) else ""
    if errors:
        return None, errors[0]
    change_prefs(owner, lambda prefs: prefs.update(ai=p))
    return p, None


def notes_problem(typed):
    """Why these impressions cannot go to the assistant, or "" (0.9.9: they were cut without a word)."""
    n = len(typed.strip())
    return "" if n <= NOTES_MAX else "Your impressions are too long: %s characters, at most %s." % (format(n, ","), format(NOTES_MAX, ","))


def shared():
    return bool(load_settings()["ai_api"].get("share"))


def month_limit():
    """Drafts a month each user may write with the shared keys (0 = no limit). Admins never count against it."""
    try:
        return max(0, int(load_settings()["ai_api"].get("month_limit") or 0))
    except (TypeError, ValueError):
        return 0


def shared_left(owner):
    """(used, limit) this month for a user who is not an admin, or None when no limit applies."""
    from flask import has_request_context
    from . import aikeys
    if has_request_context():
        from .auth import is_admin
        if is_admin():
            return None
    limit = month_limit()
    if not limit:
        return None
    return sum(n for c, n in aikeys.usage(owner).items() if not c.startswith("own:")), limit


def limit_message(limit):
    import datetime
    from .util import local_now
    d = local_now().date().replace(day=1) + datetime.timedelta(days=32)
    return ("You used the %d drafts of this month with the shared keys. They come back on 1 %s. Your own key, or copy "
            "and paste, still work." % (limit, d.strftime("%B")))


def api_available():
    """API providers the admin configured (names only, never keys). Other users may use them only when an admin
    chose to share them (Settings › Integrations › AI); otherwise they use the copy-and-paste way to a web chat."""
    from flask import has_request_context
    if has_request_context():
        from .auth import is_admin
        if not is_admin() and not shared():
            return []
    out = []
    if get_secret("anthropic_key"):
        out.append("anthropic")
    if get_secret("openai_key") and integ("openai_model"):
        out.append("openai")
    if get_secret("gemini_key") and integ("gemini_model"):
        out.append("gemini")
    if integ("compatible_url") and integ("compatible_model"):
        out.append("compatible")
    return out


def api_status():
    return {p: {"name": API[p], "key": secret_source(p + "_key"), "model": integ(p + "_model")} for p in API}


def button_label(p):
    if p["label"]:
        return p["label"]
    return "Open " + WEB[p["provider"]]["name"]


def fmt_rating(r):
    return str(int(r)) if float(r).is_integer() else str(r)


def build_prompt(item, who, notes="", rating=None, kind_override=None):
    from .library import crumbs_of, genres_of
    p = ai_prefs(who)
    path = " > ".join(c["label"] for c in crumbs_of(item) or []) or item["label"]
    kind = {"movie": "movie", "show": "TV series", "season": "season of a TV series", "episode": "TV episode"}.get(item["level"], "title")
    if item.get("anime"):
        kind = "anime " + kind
    lines = ["Write a review of this %s for me." % (kind_override or kind), "", "Title: %s" % path]
    if item.get("year") and item["level"] in ("movie", "show"):
        lines.append("Year: %s" % item["year"])
    if genres_of(item):
        lines.append("Genres: %s" % ", ".join(genres_of(item)))
    if item.get("imdb") and item["level"] in ("movie", "show", "episode"):
        lines.append("IMDb: https://www.imdb.com/title/%s/" % item["imdb"])
    if rating not in (None, ""):
        lines.append("My rating: %s/10. Use it only to set the tone: never write the rating, a score or a "
                     "number out of ten in the review." % fmt_rating(float(rating)))
    if notes.strip():
        lines += ["", "What I want to say (my own impressions, build the review around them):", notes.strip()[:2 * NOTES_MAX + 500]]   # the impressions and the quick notes, each within its own limit
    if p["samples"]:
        mine = [r for r in review_rows(who) if r["body"] and r["ref"] != item["ref"]][:2]
        if mine:
            lines += ["", "Two reviews I wrote before, for my voice only (do not copy phrases):"]
            lines += ["---\n%s\n%s" % (r["title"], r["body"][:600]) for r in mine] + ["---"]
    lines += ["", "Rules:", "- Language: %s." % p["language"], "- %s" % p["instructions"],
              "- Length: between %d and %d characters including spaces, unless my notes ask otherwise." % (p["min_chars"], p["max_chars"]),
              "- Do not invent plot details or facts you are not sure about.",
              "", "Answer in exactly this format and nothing else:", "TITLE: <one line review title>", "REVIEW:", "<review text>"]
    return "\n".join(lines)


LINK_MAX = 45000   # 0.9.9: characters of the address, once encoded. Tried 2026-12-30: Claude, ChatGPT and Perplexity take 60,000; less here, the sign-in data of the site count too


def web_target(p, prompt):
    """URL to open and whether the prompt is already inside it (otherwise the user pastes it)."""
    if p["link"]:
        return p["link"], False
    url = WEB[p["provider"]]["url"]
    if "{q}" in url:
        full = url.replace("{q}", urllib.parse.quote(prompt))
        if len(full) <= LINK_MAX:
            return full, True
        return url.split("?")[0], False
    return url, False


# one line each, no class that can also match a newline: the old ones took cubic time on many blank lines (audit 0.8.0)
_TITLE_RE = re.compile(r"^[ \t#>*_]*title[ \t*_]*:[ \t*_]*(.+)$", re.I | re.M)
_REVIEW_RE = re.compile(r"^[ \t#>*_]*review[ \t*_]*:[ \t*_]*", re.I | re.M)
DRAFT_MAX = 60000   # characters of a pasted or generated answer that are read
ANSWER_MAX = 2 * 1024 * 1024   # bytes of an AI provider's answer (a draft is a few KB; audit 0.8.0)


def _unbreak_line(line):
    """0.8.15: without a Markdown line break copied from ChatGPT: "\" or "/" at the end of a line (not after a digit:
    "8/" stays). Plain string work: as an expression it took quadratic time on a long run of spaces."""
    s = line.rstrip(" \t")
    if s.endswith("\\"):
        return s[:-1].rstrip(" \t")
    if s.endswith("/"):
        left = s[:-1].rstrip(" \t")
        if not left[-1:].isdigit():
            return left
        if len(left) < len(s) - 1:   # "8 /": the break goes, the space after the number stays
            return s[:len(left) + 1]
    return line


def _unbreak(t):
    return "\n".join(_unbreak_line(x) for x in t.split("\n"))


def clean_title(t):
    t = _unbreak(t.strip()).strip().strip("*_#").strip()
    if len(t) >= 2 and t[0] == t[-1] == '"' and t.count('"') == 2:   # the whole title wrapped in quotes
        t = t[1:-1].strip()
    return t


def _body(t):
    """The review text without the line breaks a copy from ChatGPT leaves (see _unbreak_line), also the one at the very
    start, right after REVIEW:."""
    t = t.strip()
    if t[:1] in ("\\", "/") and (len(t) == 1 or t[1] in "\n "):
        t = t[1:]
    return _unbreak(t).strip()


def parse_draft(text):
    """TITLE: ... REVIEW: ... as asked in the prompt. Without those markers, the first line is the title
    and everything after it is the review."""
    text = str(text or "")[:DRAFT_MAX].replace("\r\n", "\n").strip()
    if not text:
        return "", ""
    m = _TITLE_RE.search(text)
    m2 = _REVIEW_RE.search(text)
    if m or m2:
        title = clean_title(m.group(1)) if m else ""
        body = text[m2.end():] if m2 else text[m.end():]
        return title, _body(body)
    first, _, rest = text.partition("\n")
    if not rest.strip():
        return "", first.strip()
    return clean_title(first.lstrip("#").strip()), _body(rest)


def _post(url, payload, headers, timeout=240, own=None):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
                                 headers=dict(headers, **{"content-type": "application/json"}))
    with _urlopen(req, timeout=timeout, own_origins=own, max_bytes=ANSWER_MAX) as r:
        d = json.load(r)
    if not isinstance(d, dict):
        raise ValueError("unexpected answer")
    return d


def choices(owner):
    """What "Generate here" can use, in the order "First available" tries: the user's own keys, then the shared ones."""
    from . import aikeys
    return ["own:" + p for p in aikeys.ready(owner)] + api_available()


class NotAnswered(RuntimeError):
    """The provider did not write anything (not set up, unreachable, refused the request): the draft is not counted."""


def _creds(choice, owner):
    """(provider, key, model, base url, own origins) for a choice; own origins None = the admin's integration."""
    if choice.startswith("own:"):
        from . import aikeys
        provider = choice[4:]
        c = aikeys.creds(owner, provider)
        if not c:
            raise NotAnswered("Your own %s key is not ready. Check it in Account › Review assistant." % API.get(provider, "AI"))
        return provider, c["key"], c["model"], c["url"], c["own"]
    if choice not in api_available():
        raise NotAnswered("This AI provider is not configured. An admin can set it up in Settings › Integrations.")
    return choice, get_secret(choice + "_key"), integ(choice + "_model"), integ("compatible_url") if choice == "compatible" else "", None


def draft_via_api(choice, prompt, owner=None):
    """Returns (title, body) or raises RuntimeError with a message that is safe to show. choice: "anthropic"... for a
    key of the admin, "own:anthropic"... for the user's own key (0.7.4)."""
    provider, key, model, base, own = _creds(choice or "", owner)
    kw = {"own": own} if own is not None else {}
    try:
        if provider == "anthropic":
            # 0.6.5: current Claude models think before writing and the thinking counts in max_tokens: 1500 could
            # leave the review cut or empty. Only the tokens really used are billed.
            d = _post("https://api.anthropic.com/v1/messages",
                      {"model": model, "max_tokens": ANTHROPIC_MAX_TOKENS, "messages": [{"role": "user", "content": prompt}]},
                      {"x-api-key": key, "anthropic-version": "2023-06-01"}, **kw)
            if d.get("stop_reason") == "refusal":
                raise RuntimeError("Claude declined to write this review. Change your notes or pick another model.")
            text = "".join(c.get("text", "") for c in d.get("content", []) if isinstance(c, dict) and c.get("type") == "text")
            if d.get("stop_reason") == "max_tokens" and not text.strip():
                raise RuntimeError("The answer was cut off before the review. Try again or pick another model.")
        elif provider in ("openai", "compatible"):
            base = "https://api.openai.com/v1" if provider == "openai" else base
            d = _post(base.rstrip("/") + "/chat/completions",
                      # an answer has a maximum length with every provider (the name of the setting changed at OpenAI)
                      {"model": model, "messages": [{"role": "user", "content": prompt}],
                       "max_completion_tokens" if provider == "openai" else "max_tokens": ANTHROPIC_MAX_TOKENS},
                      {"Authorization": "Bearer " + key} if key else {}, **kw)
            text = ((d.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        else:
            d = _post("https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent" % urllib.parse.quote(model),
                      {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"maxOutputTokens": ANTHROPIC_MAX_TOKENS}}, {"x-goog-api-key": key}, **kw)
            parts = (((d.get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
            text = "".join(x.get("text", "") for x in parts)
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read(65536) or b"{}")   # the error body, read with a limit (audit 0.8.0)
            detail = (body.get("error") or {}).get("message", "") if isinstance(body.get("error"), dict) else str(body.get("error") or "")
        except Exception:  # noqa: BLE001
            detail = ""
        raise NotAnswered(safe_error(detail or e.reason, "AI provider error %s: " % e.code)) from None
    except netguard.NetError as e:
        if str(e).startswith("The answer is too"):   # it did answer
            raise RuntimeError(safe_error(e, "The AI provider: ")) from None
        raise NotAnswered(safe_error(e, "Could not reach the AI provider: ")) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise NotAnswered(safe_error(e, "Could not reach the AI provider: ")) from None
    except (ValueError, TypeError, AttributeError, KeyError, IndexError):   # it answered, and may have billed it
        raise RuntimeError("The AI provider sent an answer that cannot be read") from None
    title, body = parse_draft(text)
    if not body:
        raise RuntimeError("The answer was empty")
    return title, body


def migrate_legacy(owner, legacy):
    """Old versions stored one assistant config for everybody: becomes the first user's."""
    if not legacy:
        return
    p = dict(DEFAULT_AI)
    p["language"] = legacy.get("language") or p["language"]
    if legacy.get("style"):
        p["instructions"] = legacy["style"]
    if legacy.get("project_url"):
        p["link"] = legacy["project_url"]
    change_prefs(owner, lambda prefs: False if prefs.get("ai") else prefs.update(ai=p))
