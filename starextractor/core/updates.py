"""Check for updates (Settings › General › Updates): does GitHub list a newer release? No Qt (docs/UPDATES.md).

The app only LEARNS that a newer release exists and says so. It never downloads or runs anything: the one action is
opening DOWNLOAD_URL, a constant, in the user's browser. The one request is a GET of API_URL, made when the user
presses Check for updates or, only with `update_auto` on, at most once a week after start-up (ui/updates.py). Nothing
here runs at import. Release notes are untrusted text: `clean_notes` makes them plain, short and printable; no URL
from the answer is ever used.
"""
from __future__ import annotations

import json
import re
import time
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

API_HOST = "api.github.com"
API_URL = f"https://{API_HOST}/repos/MBoerlage/Star-ExTractor/releases/latest"
DOWNLOAD_URL = "https://github.com/MBoerlage/Star-ExTractor/releases/latest"  # the only URL ever opened
HEADERS = {
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "StarExtractor-update-check",  # no version, no machine or user identifiers
}
TIMEOUT_S = 10.0  # for the whole check, the one retry included
RETRY_AFTER_S = 1.0
MIN_RETRY_TIME_S = 2.0  # a retry needs at least this much of the timeout left
MAX_BYTES = 256 * 1024
NOTES_MAX = 4000
TAG_MAX, NAME_MAX = 64, 300
CHECK_EVERY = timedelta(days=7)
REMIND_AFTER = timedelta(days=7)

MESSAGES = {
    "offline": "Couldn't reach GitHub. Check your internet connection and try again.",
    "timeout": "GitHub didn't answer in time. Try again later.",
    "rate_limited": "GitHub is limiting requests from your network. Try again later.",
    "not_found": "No releases found.",
    "unexpected": "GitHub sent an answer the app couldn't read.",
    "bad_version": "Couldn't read the version number of the latest release ({tag}).",
    "bad_current": "Couldn't read this copy's version number ({current}).",
}


# ---- versions ------------------------------------------------------------------------------------------------------
_PART = re.compile(r"^[0-9]{1,6}$")


def parse_version(text: object) -> tuple[int, ...] | None:
    """'v0.3.2' / '0.3.2' → (0, 3, 2): a leading v, then 2 to 4 dot-separated whole numbers. Anything else → None."""
    if not isinstance(text, str):
        return None
    s = text.strip()
    if s[:1] in ("v", "V"):
        s = s[1:]
    parts = s.split(".")
    if not 2 <= len(parts) <= 4 or not all(_PART.match(p) for p in parts):
        return None
    return tuple(int(p) for p in parts)


def compare(a: tuple[int, ...], b: tuple[int, ...]) -> int:
    """−1, 0 or 1; the shorter one is padded with zeros (1.0 == 1.0.0)."""
    n = max(len(a), len(b))
    pa, pb = a + (0,) * (n - len(a)), b + (0,) * (n - len(b))
    return (pa > pb) - (pa < pb)


def display_version(tag: str) -> str:
    t = tag.strip()
    return t[1:] if t[:1] in ("v", "V") else t


# ---- notes ---------------------------------------------------------------------------------------------------------
def clean_notes(text: object, limit: int = NOTES_MAX) -> str:
    """Plain text for a plain-text box: line ends made \\n; control and format characters (also bidi overrides and
    zero-width ones) removed except newline and tab; at most `limit` characters. Nothing is interpreted: HTML,
    Markdown and links stay the characters they are."""
    if not isinstance(text, str):
        return ""
    s = text.replace("\r\n", "\n").replace("\r", "\n")
    s = "".join(ch for ch in s if ch in "\n\t" or unicodedata.category(ch) not in ("Cc", "Cf", "Cs", "Co", "Cn"))
    s = re.sub(r"\n{3,}", "\n\n", s).strip()
    if len(s) > limit:
        s = s[: limit - 1].rstrip() + "…"
    return s


# ---- the request ---------------------------------------------------------------------------------------------------
@dataclass
class Response:
    status: int
    headers: dict[str, str]  # lower-case names
    body: bytes
    url: str  # the final URL (after any redirect)


class RedirectRefused(Exception):
    """A redirect away from api.github.com (never followed)."""


# (url, headers, timeout) -> Response; raises TimeoutError when GitHub is too slow, OSError when it can't be reached,
# RedirectRefused for a redirect to another host
Transport = Callable[[str, dict[str, str], float], Response]


def build_opener():
    """HTTPS with the default certificate checks (never turned off) and redirects only within api.github.com."""
    import ssl
    import urllib.request

    class SameHost(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, hdrs, newurl):
            u = urlsplit(newurl)
            if u.scheme != "https" or u.hostname != API_HOST:
                raise RedirectRefused(u.hostname or "")
            return super().redirect_request(req, fp, code, msg, hdrs, newurl)

    return urllib.request.build_opener(SameHost(), urllib.request.HTTPSHandler(context=ssl.create_default_context()))


def urllib_transport(url: str, headers: dict[str, str], timeout: float) -> Response:
    """GET with urllib (build_opener), at most MAX_BYTES + 1 bytes read (one more tells an oversized answer)."""
    import urllib.error
    import urllib.request

    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with build_opener().open(req, timeout=timeout) as r:
            return Response(r.status, {k.lower(): v for k, v in r.headers.items()}, r.read(MAX_BYTES + 1), r.geturl())
    except urllib.error.HTTPError as e:
        hdrs = {k.lower(): v for k, v in (e.headers or {}).items()}
        return Response(e.code, hdrs, e.read(MAX_BYTES + 1) if e.fp else b"", e.geturl() or url)
    except urllib.error.URLError as e:
        if isinstance(e.reason, TimeoutError):
            raise TimeoutError() from None
        if isinstance(e.reason, RedirectRefused):
            raise e.reason from None
        raise OSError(str(e.reason)) from None


@dataclass
class Release:
    tag: str
    version: tuple[int, ...] | None  # None: the tag is not a version
    name: str
    notes: str  # already cleaned (plain, ≤ NOTES_MAX)
    published: datetime | None  # UTC
    draft: bool = False
    prerelease: bool = False

    @property
    def label(self) -> str:
        return display_version(self.tag)


@dataclass
class FetchError:
    kind: str  # offline | timeout | rate_limited | not_found | unexpected

    @property
    def text(self) -> str:
        return MESSAGES[self.kind]


def _parse_time(v: str) -> datetime | None:
    try:
        t = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t.astimezone(UTC) if t.tzinfo else t.replace(tzinfo=UTC)


def release_from(data: Any) -> Release | None:
    """The six fields used, checked; anything missing, of the wrong type or oversized → None. Every other field
    (html_url, assets, author, …) is ignored."""
    if not isinstance(data, dict):
        return None
    if not all(k in data for k in ("tag_name", "name", "body", "published_at", "draft", "prerelease")):
        return None
    tag, name, body, pub = data["tag_name"], data["name"], data["body"], data["published_at"]
    draft, pre = data["draft"], data["prerelease"]
    if not isinstance(tag, str) or not tag.strip() or len(tag) > TAG_MAX:
        return None
    if not (name is None or (isinstance(name, str) and len(name) <= NAME_MAX)):
        return None
    if not (body is None or isinstance(body, str)) or not (pub is None or (isinstance(pub, str) and len(pub) <= 40)):
        return None
    if not isinstance(draft, bool) or not isinstance(pre, bool):
        return None
    published = _parse_time(pub) if pub else None
    if pub and published is None:
        return None
    return Release(tag.strip(), parse_version(tag), clean_notes(name or "", NAME_MAX), clean_notes(body or ""),
                   published, draft, pre)


def _rate_limited(r: Response) -> bool:
    return r.status in (403, 429) and (r.headers.get("x-ratelimit-remaining", "").strip() == "0"
                                       or bool(r.headers.get("retry-after", "").strip()))


def result_of(r: Response) -> Release | FetchError:
    u = urlsplit(r.url or "")
    if u.scheme != "https" or u.hostname != API_HOST:
        return FetchError("unexpected")  # never an answer from another host
    if _rate_limited(r):
        return FetchError("rate_limited")
    if r.status == 404:
        return FetchError("not_found")
    if r.status != 200 or len(r.body) > MAX_BYTES:
        return FetchError("unexpected")
    try:
        data = json.loads(r.body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        return FetchError("unexpected")
    rel = release_from(data)
    return rel if rel is not None else FetchError("unexpected")


def fetch(transport: Transport | None = None, clock: Callable[[], float] = time.monotonic,
          sleep: Callable[[float], None] = time.sleep) -> Release | FetchError:
    """The one GET (run on a worker thread). One retry after a network error while enough of the 10 s is left;
    none after an HTTP answer (4xx included) or a timeout."""
    transport = transport or urllib_transport
    deadline = clock() + TIMEOUT_S
    for attempt in range(2):
        left = deadline - clock()
        if attempt:
            if left < MIN_RETRY_TIME_S + RETRY_AFTER_S:
                break
            sleep(RETRY_AFTER_S)
            left = deadline - clock()
        try:
            return result_of(transport(API_URL, dict(HEADERS), max(0.5, left)))
        except TimeoutError:
            return FetchError("timeout")
        except RedirectRefused:
            return FetchError("unexpected")
        except OSError:
            continue
        except Exception:  # noqa: BLE001 - a broken answer must never reach the UI as an exception
            return FetchError("unexpected")
    return FetchError("offline")


# ---- what to tell the user -----------------------------------------------------------------------------------------
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def local_date(t: datetime) -> str:
    lt = t.astimezone()
    return f"{lt.day} {_MONTHS[lt.month - 1]} {lt.year}"


def local_datetime(t: datetime) -> str:
    lt = t.astimezone()
    return f"{local_date(t)}, {lt:%H:%M}"


@dataclass
class Result:
    kind: str  # up_to_date | update_available | newer_than_latest | skipped | snoozed | error
    text: str
    current: str
    latest: str = ""
    release: Release | None = None
    error: str = ""  # with kind "error": offline | timeout | rate_limited | not_found | unexpected | bad_version
    note: str = ""  # a manual check of a skipped or snoozed version says so
    skipped: bool = False  # this version is the skipped one (offer "Stop skipping this version")
    extra: dict = field(default_factory=dict)

    @property
    def shows_indicator(self) -> bool:
        return self.kind == "update_available"


def evaluate(current: str, release: Release | FetchError, skipped_version: str = "",
             remind_after: datetime | None = None, now: datetime | None = None, manual: bool = True) -> Result:
    """What the check found, for the user. Skipped and snoozed apply to automatic checks only: a manual check always
    reports a newer version (and says it was skipped or snoozed)."""
    now = now or datetime.now(UTC)
    if isinstance(release, FetchError):
        return Result("error", release.text, current, error=release.kind)
    if release.draft or release.prerelease:  # never offered (the latest-release endpoint should not return them)
        return Result("up_to_date", f"You have the latest version ({current}).", current)
    cur = parse_version(current)
    if cur is None:
        return Result("error", MESSAGES["bad_current"].format(current=current), current, error="bad_version")
    if release.version is None:
        return Result("error", MESSAGES["bad_version"].format(tag=release.tag[:TAG_MAX]), current,
                      error="bad_version")
    latest = release.label
    c = compare(release.version, cur)
    if c == 0:
        return Result("up_to_date", f"You have the latest version ({current}).", current, latest, release)
    if c < 0:
        return Result("newer_than_latest", f"You are running a development build ({current}); the latest release "
                                           f"is {latest}.", current, latest, release)
    when = f" (released {local_date(release.published)})" if release.published else ""
    text = f"Version {latest} is available{when}."
    skipped = bool(skipped_version) and parse_version(skipped_version) is not None \
        and compare(parse_version(skipped_version) or (), release.version) == 0
    snoozed = remind_after is not None and now < remind_after
    if not manual and skipped:
        return Result("skipped", text, current, latest, release, skipped=True)
    if not manual and snoozed:
        return Result("snoozed", text, current, latest, release, skipped=skipped)
    note = ""
    if skipped:
        note = "You chose to skip this version: automatic checks don't show it."
    elif snoozed and remind_after is not None:
        note = f"Automatic checks don't remind you before {local_date(remind_after)}."
    return Result("update_available", text, current, latest, release, note=note, skipped=skipped)


# ---- settings (app settings, never in session or plan files) -------------------------------------------------------
def to_iso(t: datetime) -> str:
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def from_iso(v: object) -> datetime | None:
    return _parse_time(v) if isinstance(v, str) and v else None


def utcnow() -> datetime:
    return datetime.now(UTC)


def due(last_check: object, now: datetime, every: timedelta = CHECK_EVERY) -> bool:
    """An automatic check is due: never checked, the last check `every` ago or more, or a last check in the future
    (the clock was changed)."""
    last = from_iso(last_check)
    return last is None or now - last >= every or last - now > timedelta(days=1)


def auto_due(settings: Any, now: datetime) -> bool:
    return bool(settings["update_auto"]) and due(settings["update_last_check_utc"], now)


def record_check(settings: Any, now: datetime) -> None:
    """Every attempt counts (a PC that is offline asks once a week too). Saved at once."""
    settings["update_last_check_utc"] = to_iso(now)
    settings.save()


def remind_later(settings: Any, now: datetime) -> None:
    settings["update_remind_after_utc"] = to_iso(now + REMIND_AFTER)
    settings.save()


def skip_version(settings: Any, version: str) -> None:
    settings["update_skipped_version"] = version
    settings.save()


def stop_skipping(settings: Any) -> None:
    settings["update_skipped_version"] = ""
    settings.save()


def evaluate_with(settings: Any, current: str, release: Release | FetchError, now: datetime,
                  manual: bool) -> Result:
    return evaluate(current, release, settings["update_skipped_version"] or "",
                    from_iso(settings["update_remind_after_utc"]), now, manual)


def last_checked_text(settings: Any) -> str:
    last = from_iso(settings["update_last_check_utc"])
    return f"Last checked: {local_datetime(last)}" if last else "Never checked"


def selftest() -> str:
    """Offline: version parsing and evaluation (the frozen build's --selftest)."""
    assert parse_version("v0.3.2") == (0, 3, 2) and parse_version("x") is None
    assert compare((0, 10, 0), (0, 9, 0)) == 1 and compare((1, 0), (1, 0, 0)) == 0
    newer = Release("v99.0.0", (99, 0, 0), "", "notes", None)
    now = utcnow()
    assert evaluate("0.3.2", newer, now=now).kind == "update_available"
    assert evaluate("0.3.2", newer, "99.0.0", now=now, manual=False).kind == "skipped"
    assert evaluate("0.3.2", FetchError("offline"), now=now).kind == "error"
    assert clean_notes("a\x00b" + "c" * 5000).startswith("ab") and len(clean_notes("c" * 5000)) == NOTES_MAX
    return "version parsing and evaluation (offline)"
