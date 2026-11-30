# Check for updates

Star ExTractor can tell the user that a newer release exists. It **never downloads or runs anything**: the user
installs a new version themselves, from the GitHub releases page in their browser. Code: `core/updates.py` (no Qt),
`ui/updates.py` (Settings › General › Updates, the worker thread), `ui/main_window.py` (the automatic check and its
indicator). Tests: `tests/test_updates.py`, `tests/test_updates_ui.py`.

## The request

| | |
|---|---|
| Endpoint | `GET https://api.github.com/repos/MBoerlage/Star-ExTractor/releases/latest`, unauthenticated |
| Headers | `Accept: application/vnd.github+json`, `X-GitHub-Api-Version: 2022-11-28`, `User-Agent: StarExtractor-update-check` (no version number, no machine or user identifiers) |
| Transport | `urllib` (standard library), HTTPS only, the default certificate checks (never turned off) |
| Time | 10 s for the whole check; one retry after a network error while at least 3 s are left; no retry after a timeout or any HTTP answer (4xx included) |
| Size | at most 256 KB is read; a larger answer is "unexpected" |
| Redirects | only to `https://api.github.com/…`; any other host is refused, and the final URL is checked again |
| Fields used | `tag_name`, `name`, `body`, `published_at`, `draft`, `prerelease`. Missing, wrong-typed or oversized → "unexpected". Every other field (`html_url`, `assets`, …) is ignored |
| Drafts, pre-releases | never offered |

Results: `up_to_date`, `update_available`, `newer_than_latest` (a development build), `skipped` and `snoozed`
(automatic checks only), or `error` with `offline`, `timeout`, `rate_limited` (HTTP 403/429 with
`X-RateLimit-Remaining: 0` or a `Retry-After`), `not_found` (404) or `unexpected`, and `bad_version` when a tag is not
a version. The user sees only the plain messages in `core/updates.MESSAGES`: never an exception, a stack trace or a
URL from the server.

**Versions:** a leading `v` is stripped, then 2 to 4 dot-separated whole numbers, compared as numbers with zero
padding (`0.10.0` > `0.9.0`, `1.0` = `1.0.0`). The current version comes from the one source, `pyproject.toml`
(`starextractor.version()`, also shown in About).

**Release notes** are untrusted text: shown in a read-only plain-text box (no HTML, no Markdown, no links, no
images), with control and format characters (bidi overrides, zero-width) removed, at most 4000 characters.

**The download page** is a constant, `https://github.com/MBoerlage/Star-ExTractor/releases/latest`, opened in the
default browser by *Open download page*. No URL from the answer is ever opened or shown.

## Settings and behaviour

App settings (`settings.json`, never in session or plan files):

| Key | Default | Meaning |
|---|---|---|
| `update_auto` | `false` | Check automatically once a week |
| `update_last_check_utc` | `""` | The last check (manual or automatic, successful or not), ISO UTC |
| `update_skipped_version` | `""` | *Skip this version* |
| `update_remind_after_utc` | `""` | *Remind me later*: automatic checks stay quiet until then (7 days) |

- **Off by default.** With `update_auto` off, the only request is the one made when the user presses *Check for
  updates*. Nothing goes online at start-up or at import.
- **Automatic check** (only with `update_auto` on): once, `AUTO_UPDATE_DELAY_MS` (5 s) after the main window is first
  painted, on a worker thread, when the last check is 7 days old or more. Every attempt counts, so an offline PC
  also asks at most once a week. A failure is silent (no message, no popup).
- **The indicator:** when the automatic check finds a newer version that is not skipped or snoozed, a quiet
  *Update available* chip appears in the top row, before *Help me*. It never takes the focus; a click opens
  Settings at the Updates section. It is shown for the session in which the check found the release.
- **Remind me later** hides it for 7 days; **Skip this version** hides that version for good (a newer one shows
  again). Both affect automatic checks only: *Check for updates* always reports the truth, says when a version is
  skipped or snoozed, and offers *Stop skipping this version*.
- **Threads:** the check runs on a daemon thread, not in the app's job pool. Closing the dialog or the app during a
  check never waits for it; a late answer is dropped.

## Privacy

The request goes to GitHub only. GitHub sees the IP address, as with any web request, and the User-Agent
`StarExtractor-update-check`. Nothing else is sent: no version, no machine or user identifier, no cookie, no token.
Nothing is downloaded except the small JSON answer, and nothing is written to disk but the four settings above.

## Why there is no automatic install

The installers are **not code-signed**. Downloading an executable from inside the app and running it would make the
app an installer of unverified code: anyone who could change a release asset, or the answer on the way, could run
code on the user's PC with no SmartScreen prompt at all. The browser route keeps the user's own judgement and
Windows' checks in the loop.

An automatic install needs a verified signature first. The options:

- **SignPath Foundation**: free code signing for open-source projects; the build runs in CI and the signature is tied
  to this repository.
- **Microsoft Artifact Signing** (formerly Trusted Signing): a low-cost certificate managed by Microsoft, used from
  the release workflow.
- **A signed checksum**: publish `SHA256SUMS` signed with a key whose public half is built into the app; the app
  checks the signature and the hash before it runs anything. This proves the file is ours, but Windows still shows
  the unsigned-program warning.

Until one of these is in place the app only says that an update exists.

## Release hygiene

The notes shown in the app are the GitHub release notes, which `.github/workflows/release.yml` takes from the **tag
message**. So the first lines of each tag message should be a short, plain description of what changed, written
for users (sentence case, no Markdown needed): they are shown as plain text, at most 4000 characters.
