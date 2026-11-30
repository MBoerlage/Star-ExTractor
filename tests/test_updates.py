"""core/updates.py: versions, the one GET, evaluation, notes, the settings rules. All offline (fake transport/clock)."""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from starextractor.core import updates as up
from starextractor.core.settings import Settings

NOW = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)


def release_json(tag: str = "v0.4.0", **over) -> dict:
    d = {"tag_name": tag, "name": f"Star ExTractor {tag}", "body": "Faster stacking.\n\nFixes.",
         "published_at": "2026-11-27T10:00:00Z", "draft": False, "prerelease": False,
         "html_url": "https://evil.example/download", "assets": [{"browser_download_url": "https://evil.example/x.exe"}]}
    d.update(over)
    return d


class FakeTransport:
    def __init__(self, *answers) -> None:
        self.answers = list(answers)
        self.calls: list[tuple[str, dict, float]] = []

    def __call__(self, url: str, headers: dict, timeout: float) -> up.Response:
        self.calls.append((url, headers, timeout))
        a = self.answers.pop(0)
        if isinstance(a, BaseException):
            raise a
        return a


def ok(data=None, status: int = 200, headers: dict | None = None, url: str = up.API_URL,
       raw: bytes | None = None) -> up.Response:
    body = raw if raw is not None else json.dumps(release_json() if data is None else data).encode()
    return up.Response(status, headers or {}, body, url)


class Clock:
    def __init__(self) -> None:
        self.t = 100.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.slept.append(s)
        self.t += s


def fetch(*answers):
    t, c = FakeTransport(*answers), Clock()
    return up.fetch(t, clock=c, sleep=c.sleep), t, c


# ---- 1. versions ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text, want", [("v0.3.2", (0, 3, 2)), ("0.3.2", (0, 3, 2)), ("V1.0", (1, 0)),
                                        ("1.2.3.4", (1, 2, 3, 4)), (" v0.10.0 ", (0, 10, 0))])
def test_parse_version(text: str, want: tuple) -> None:
    assert up.parse_version(text) == want


@pytest.mark.parametrize("text", ["", "v", "1", "1.2.3.4.5", "0.3.2-beta", "0.3.x", "v0..2", "latest", "1.2 3",
                                  "１.２", None, 3, "0.3.2rc1", "9" * 7 + ".0"])
def test_unparseable_versions(text) -> None:
    assert up.parse_version(text) is None


def test_numeric_not_string_compare_and_padding() -> None:
    assert up.compare(up.parse_version("0.10.0"), up.parse_version("0.9.0")) == 1
    assert up.compare(up.parse_version("1.0"), up.parse_version("1.0.0")) == 0
    assert up.compare(up.parse_version("0.3.2"), up.parse_version("0.3.10")) == -1


# ---- 2. evaluate ---------------------------------------------------------------------------------------------------
def rel(tag: str = "v0.4.0", **kw) -> up.Release:
    r = up.release_from(release_json(tag, **kw))
    assert r is not None
    return r


def test_up_to_date_available_and_development_build() -> None:
    assert up.evaluate("0.4.0", rel(), now=NOW).text == "You have the latest version (0.4.0)."
    r = up.evaluate("0.3.2", rel(), now=NOW)
    assert r.kind == "update_available" and r.latest == "0.4.0" and r.shows_indicator
    assert r.text == f"Version 0.4.0 is available (released {up.local_date(r.release.published)})."
    assert up.local_date(datetime(2026, 11, 27, 18, tzinfo=UTC)) == "27 Nov 2026"  # midday in Europe/US
    d = up.evaluate("0.5.0", rel(), now=NOW)
    assert d.kind == "newer_than_latest"
    assert d.text == "You are running a development build (0.5.0); the latest release is 0.4.0."


def test_skipped_and_snoozed_only_for_automatic_checks() -> None:
    later = NOW + timedelta(days=3)
    assert up.evaluate("0.3.2", rel(), "0.4.0", now=NOW, manual=False).kind == "skipped"
    assert up.evaluate("0.3.2", rel(), "v0.4.0", now=NOW, manual=False).kind == "skipped"
    assert up.evaluate("0.3.2", rel(), "", later, NOW, manual=False).kind == "snoozed"
    m = up.evaluate("0.3.2", rel(), "0.4.0", now=NOW, manual=True)
    assert m.kind == "update_available" and m.skipped and "skip this version" in m.note
    s = up.evaluate("0.3.2", rel(), "", later, NOW, manual=True)
    assert s.kind == "update_available" and "remind" in s.note
    # a newer version than the skipped one shows again; an expired reminder too
    assert up.evaluate("0.3.2", rel("v0.4.1"), "0.4.0", now=NOW, manual=False).kind == "update_available"
    assert up.evaluate("0.3.2", rel(), "", NOW - timedelta(seconds=1), NOW, manual=False).kind == "update_available"


def test_draft_and_prerelease_are_ignored() -> None:
    for kw in ({"draft": True}, {"prerelease": True}):
        r = up.evaluate("0.3.2", rel("v9.0.0", **kw), now=NOW)
        assert r.kind == "up_to_date" and not r.shows_indicator


def test_unreadable_tag_and_errors_never_raise() -> None:
    r = up.evaluate("0.3.2", rel("nightly-build"), now=NOW)
    assert r.kind == "error" and r.error == "bad_version" and "Couldn't read the version" in r.text
    assert up.evaluate("dev", rel(), now=NOW).error == "bad_version"
    for kind in ("offline", "timeout", "rate_limited", "not_found", "unexpected"):
        e = up.evaluate("0.3.2", up.FetchError(kind), now=NOW)
        assert e.kind == "error" and e.error == kind and e.text == up.MESSAGES[kind]


# ---- 3. the request ------------------------------------------------------------------------------------------------
def test_valid_response_and_request_headers_exactly() -> None:
    r, t, _c = fetch(ok())
    assert isinstance(r, up.Release) and r.version == (0, 4, 0) and r.notes == "Faster stacking.\n\nFixes."
    assert r.published == datetime(2026, 11, 27, 10, tzinfo=UTC)
    url, headers, timeout = t.calls[0]
    assert url == "https://api.github.com/repos/MBoerlage/Star-ExTractor/releases/latest"
    assert headers == {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
                       "User-Agent": "StarExtractor-update-check"}
    from starextractor import version

    assert version() not in headers["User-Agent"] and not any(ch.isdigit() for ch in headers["User-Agent"])
    assert timeout <= up.TIMEOUT_S


def test_name_and_body_may_be_null() -> None:
    r, *_ = fetch(ok(release_json(name=None, body=None, published_at=None)))
    assert isinstance(r, up.Release) and r.notes == "" and r.published is None


@pytest.mark.parametrize("bad", [
    {"tag_name": None}, {"tag_name": 4}, {"tag_name": ""}, {"tag_name": "v" + "1" * 80}, {"draft": "false"},
    {"prerelease": 0}, {"body": ["x"]}, {"name": {"a": 1}}, {"published_at": 5}, {"published_at": "yesterday"},
    {"name": "n" * 400},
])
def test_wrong_typed_or_oversized_fields_are_unexpected(bad: dict) -> None:
    r, *_ = fetch(ok(release_json(**bad)))
    assert isinstance(r, up.FetchError) and r.kind == "unexpected"


@pytest.mark.parametrize("field", ["tag_name", "name", "body", "published_at", "draft", "prerelease"])
def test_missing_fields_are_unexpected(field: str) -> None:
    d = release_json()
    del d[field]
    r, *_ = fetch(ok(d))
    assert r == up.FetchError("unexpected")


@pytest.mark.parametrize("raw", [b"not json", b"[1, 2]", b"\xff\xfe", b"null", b"[" * 100_000])
def test_unreadable_bodies(raw: bytes) -> None:
    r, *_ = fetch(ok(raw=raw))
    assert r == up.FetchError("unexpected")


def test_oversized_body() -> None:
    big = json.dumps(release_json(body="x" * (up.MAX_BYTES + 10))).encode()
    r, *_ = fetch(ok(raw=big[: up.MAX_BYTES + 1]))
    assert r == up.FetchError("unexpected")


def test_redirect_to_another_host_is_rejected() -> None:
    r, *_ = fetch(ok(url="https://objects.githubusercontent.com/x"))
    assert r == up.FetchError("unexpected")
    r, *_ = fetch(ok(url="http://api.github.com/repos/MBoerlage/Star-ExTractor/releases/latest"))
    assert r == up.FetchError("unexpected")
    r, t, _ = fetch(up.RedirectRefused("evil.example"))
    assert r == up.FetchError("unexpected") and len(t.calls) == 1


def test_real_transport_refuses_redirects_to_other_hosts() -> None:
    """The urllib opener itself (no socket: its handlers are asked directly)."""
    import ssl
    import urllib.request

    opener = up.build_opener()
    same_host = next(h for h in opener.handlers if isinstance(h, urllib.request.HTTPRedirectHandler))
    https = next(h for h in opener.handlers if isinstance(h, urllib.request.HTTPSHandler))
    req = urllib.request.Request(up.API_URL)
    with pytest.raises(up.RedirectRefused):
        same_host.redirect_request(req, None, 302, "Found", {}, "https://evil.example/x")
    with pytest.raises(up.RedirectRefused):
        same_host.redirect_request(req, None, 302, "Found", {}, "http://api.github.com/x")
    assert same_host.redirect_request(req, None, 301, "Moved", {}, "https://api.github.com/repositories/1/releases/"
                                      "latest") is not None
    ctx = https._context
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname  # verification on


@pytest.mark.parametrize("status, headers", [(403, {"x-ratelimit-remaining": "0"}), (429, {"retry-after": "60"}),
                                             (403, {"retry-after": "5"}), (429, {"x-ratelimit-remaining": "0"})])
def test_rate_limited(status: int, headers: dict) -> None:
    r, t, _ = fetch(ok(raw=b"{}", status=status, headers=headers))
    assert r == up.FetchError("rate_limited") and len(t.calls) == 1
    assert r.text == "GitHub is limiting requests from your network. Try again later."


def test_403_without_rate_limit_headers_is_unexpected_and_404_is_not_found() -> None:
    assert fetch(ok(raw=b"{}", status=403))[0] == up.FetchError("unexpected")
    r, t, _ = fetch(ok(raw=b'{"message": "Not Found"}', status=404))
    assert r == up.FetchError("not_found") and r.text == "No releases found." and len(t.calls) == 1


def test_timeout_is_not_retried() -> None:
    r, t, _ = fetch(TimeoutError())
    assert r == up.FetchError("timeout") and len(t.calls) == 1
    assert r.text == "GitHub didn't answer in time. Try again later."


def test_offline_retries_once_only() -> None:
    r, t, c = fetch(OSError("no route"), OSError("no route"), ok())
    assert r == up.FetchError("offline") and len(t.calls) == 2 and c.slept == [up.RETRY_AFTER_S]
    r, t, _ = fetch(OSError("blip"), ok())
    assert isinstance(r, up.Release) and len(t.calls) == 2


def test_no_retry_when_the_time_is_used_up() -> None:
    c = Clock()

    def slow(url, headers, timeout):
        c.t += 9.0
        raise OSError("refused")

    assert up.fetch(slow, clock=c, sleep=c.sleep) == up.FetchError("offline") and c.slept == []


def test_a_crashing_transport_is_unexpected() -> None:
    r, *_ = fetch(ValueError("boom"))
    assert r == up.FetchError("unexpected")


# ---- 4. notes ------------------------------------------------------------------------------------------------------
def test_notes_are_plain_text() -> None:
    body = ("<b>Bold</b> <script>alert(1)</script> <img src=x onerror=y>\n# Heading\n**bold** [link](https://evil.example)"
            "\r\nhttps://evil.example/setup.exe")
    r = rel(body=body)
    assert "<b>Bold</b>" in r.notes and "<script>alert(1)</script>" in r.notes
    assert "[link](https://evil.example)" in r.notes
    assert "\r" not in r.notes


def test_control_characters_stripped_and_capped() -> None:
    s = up.clean_notes("a\x00b\x07c\x1b[31md‮e​f\tg\nh")
    assert s == "abc[31mdef\tg\nh"
    long = up.clean_notes("word " * 2000)
    assert len(long) == up.NOTES_MAX and long.endswith("…")
    assert up.clean_notes(None) == "" and up.clean_notes(12) == ""


def test_download_url_is_the_constant() -> None:
    assert up.DOWNLOAD_URL == "https://github.com/MBoerlage/Star-ExTractor/releases/latest"
    r = rel()
    assert not hasattr(r, "html_url") and "evil" not in repr(r)


# ---- 5. settings ---------------------------------------------------------------------------------------------------
def test_defaults_auto_off() -> None:
    s = Settings()
    assert s["update_auto"] is False
    assert s["update_last_check_utc"] == "" and s["update_skipped_version"] == "" and s["update_remind_after_utc"] == ""
    assert not up.auto_due(s, NOW)
    assert up.last_checked_text(s) == "Never checked"


def test_seven_day_rule_with_a_fake_clock() -> None:
    s = Settings()
    s["update_auto"] = True
    assert up.auto_due(s, NOW)
    up.record_check(s, NOW)
    assert Settings()["update_last_check_utc"] == "2026-11-28T12:00:00Z"
    assert not up.auto_due(s, NOW + timedelta(days=6, hours=23))
    assert up.auto_due(s, NOW + timedelta(days=7))
    assert up.auto_due(s, NOW - timedelta(days=3))  # the clock went back: check again
    assert up.last_checked_text(s).startswith("Last checked: ")


def test_remind_me_later_and_skip_this_version() -> None:
    s = Settings()
    up.remind_later(s, NOW)
    assert up.from_iso(Settings()["update_remind_after_utc"]) == NOW + timedelta(days=7)
    assert up.evaluate_with(s, "0.3.2", rel(), NOW + timedelta(days=6), manual=False).kind == "snoozed"
    assert up.evaluate_with(s, "0.3.2", rel(), NOW + timedelta(days=7, seconds=1), manual=False).kind \
        == "update_available"
    s = Settings()
    s["update_remind_after_utc"] = ""
    up.skip_version(s, "0.4.0")
    assert Settings()["update_skipped_version"] == "0.4.0"
    assert up.evaluate_with(s, "0.3.2", rel(), NOW, manual=False).kind == "skipped"
    assert up.evaluate_with(s, "0.3.2", rel("v0.4.1"), NOW, manual=False).kind == "update_available"
    up.stop_skipping(s)
    assert up.evaluate_with(s, "0.3.2", rel(), NOW, manual=False).kind == "update_available"


def test_import_makes_no_request(monkeypatch: pytest.MonkeyPatch) -> None:
    import importlib
    import socket

    def boom(*a, **k):
        raise AssertionError("network at import")

    monkeypatch.setattr(socket, "socket", boom)
    monkeypatch.setattr(socket, "create_connection", boom)
    importlib.reload(up)
    assert up.selftest().startswith("version parsing")


# ---- 8. the frozen build's --selftest ------------------------------------------------------------------------------
def test_selftest_runs_the_offline_update_step(monkeypatch: pytest.MonkeyPatch) -> None:
    import inspect
    import socket

    from starextractor import selftest

    def boom(*a, **k):
        raise AssertionError("network in the self-test")

    monkeypatch.setattr(socket, "create_connection", boom)
    monkeypatch.setattr(socket, "getaddrinfo", boom)
    assert selftest.update_check() == "version parsing and evaluation (offline)"
    assert 'rep.check("update check", update_check)' in inspect.getsource(selftest.run)
