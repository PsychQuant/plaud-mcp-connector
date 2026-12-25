# Plaud's official surface, as measured

## Current connector reference

On 2026-12-16 UTC, npm resolved `@plaud-ai/mcp@latest` to 0.3.19. Its
integrity matched the local npx lockfile. In a disposable home directory,
we ran the installed stdio server and sent `initialize`,
`notifications/initialized` and `tools/list`. The default catalog contained
17 tools. With `PLAUD_WRITE_TOOLS_ENABLED=1` the catalog contained 26.
These are **registered tools**. Availability on a specific account requires
a compatible authorization, the right scopes and service support. The
catalog check reads no recordings and exercises no writes.

| Group | Names reported by 0.3.19 |
|---|---|
| Local session | `login`, `logout`, `get_current_user` |
| Classic Portal reads | `list_files`, `get_file`, `get_transcript`, `get_note` |
| V2 discovery | `list_recordings`, `search_files`, `search_recordings`, `list_folder`, `get_node`, `get_changes` |
| V2 recording and content | `get_recording`, `get_recording_status`, `read_content`, `batch_read` |
| Optional file and content writes | `create_folder`, `rename_node`, `move_nodes`, `restore_nodes`, `trash_nodes`, `update_content`, `trim_recording` |
| Optional public links | `create_share_link`, `revoke_share_link` |

### What changed for callers

- The same local catalog serves both authorizations. For identity accounts,
  `list_recordings` takes epoch-millisecond bounds and an opaque cursor.
  For titles, check actual names on each page or verify candidates from
  `search_files`. Content search can return snippets with limited coverage.
  For body reads, select a readable object in `get_recording` and page
  `read_content` using that file and content ID. Audio is a separate object
  requested with `include_downloads`. `get_recording_status` can report an
  unknown file state even when some content is readable.
- Portal retains page-based date listing. A name scan can return
  `next_scan_page`. A version-specific refusal can name the corresponding
  read on the same authorization. A bare permission denial stops the task.
  Do not infer identity, effective permissions or account upgrade from a
  catalog alone. Availability after a change of account must be checked again.
- The package's default identity scopes are `files-all file-sources file-notes
  file-audio`. The local launch switch only controls registration.
  `files-write` and `share-write` are separate grants. All nine write schemas
  expose `dry_run`. A trash operation is reversible. A summary overwrite has
  no version history. A trim produces a separate recording and can consume
  quota. The catalog includes no upload or command to start processing an
  existing recording. There is no permanent delete.
- CLI 0.3.15 implements `plaud files --date-from ... --date-to ...`.
  The helper checks both options and parses only the measured table shape.
  The CLI filters a display date where supported and prints a creation date.
  Names occupy 36 UTF-16 units and can be truncated. A mismatch in displayed
  dates, an unexpected row, duplicate ID, error or paging limit fails the
  listing. An empty page ends the current walk. It cannot guarantee a stable
  historical snapshot. The CLI tests use synthetic output.

These routes follow the locally installed package schemas, source and bundled
workflow instructions. The seven official skill directory names in 0.3.19
still match the list below. A real login, workspace permissions, account data
and the effects of writes were outside this check. See the
[connection and write setup](../README.md#optional-write-access).

## Earlier measurements

The dates and versions in the remaining sections matter. Read the 0.3.19
catalog above for current routing. Older counts and missing fields describe
only the versions and samples recorded below.

**Measured 2026-08-07 against `@plaud-ai/cli` 0.3.7 (commit `bacaae9`) and
`@plaud-ai/mcp` 0.3.7, on an authenticated personal account.** Four sections carry
their own stamp, and it overrides this one: [The OAuth callback port,
8199](#the-oauth-callback-port-8199) and [`Not authenticated` does not mean refresh was
skipped](#not-authenticated-does-not-mean-refresh-was-skipped) were measured 2026-08-17
against MCP 0.3.8; [`list_files` with
filters](#list_files-with-filters-reports-its-own-scan-measured-2026-10-06) on 2026-10-06
against the release `@latest` pointed at that day (0.3.13), and it no longer describes a
date-only call on 0.3.14 (see the version note in that section); [no folder or tag
key](#no-folder-or-tag-key-in-the-official-responses-measured-2026-10-15) on 2026-10-15
against MCP 0.3.14. Unless noted, the remaining historical observations are from 0.3.7.

Everything here was run. Where something was inferred rather than executed, it
says so. These are observations of one release, not a contract Plaud has
published.

**To re-measure, run `plaud-repo-audit`** (a maintainer skill under `.claude/skills/`,
meant to be available when you work inside a clone of this repo). It exists because "re-measure after a
version bump" as a sentence in a file has never once caused anyone to re-measure —
and because the *checklist* matters more than the reminder: that skill encodes the
specific ways this repo has been wrong about someone else's software (reading a
tool list instead of opening the tarball; treating a present field as a cheap
one). A version number that has not moved is not evidence that nothing changed.

> Contains no transcript content. The recordings used are the author's own, and
> what other people said in them stays out of this repository.

---

## Why this file exists

Four separate design decisions in this repo turned on "what can the official
surface actually do", and each one re-derived the answer from scratch:

| Issue | What was needed | How it was obtained then |
|---|---|---|
| #2 | Does the CLI paginate transcripts? | **Inferred from the absence of a flag** — not verified until #6 |
| #6 | `get_transcript` cursor shape and caps | Blocked for rounds; resolved only after OAuth |
| #8 | Where `next_cursor` lives, how exhaustion reads | Three unknowns held up a whole round |
| #20 | What `audio` returns | Filed with the answer marked "unverified" |

#8 is the instructive one: a cursor heuristic was designed to work around a
`total` field **that was there the whole time**. Unauthenticated design is
necessarily over-defensive — you cannot know what you were given, so you assume
you were given nothing.

---

## Two logins, not one

The CLI and the MCP hold **separate tokens** — `~/.plaud/tokens.json` and
`~/.plaud/tokens-mcp.json`. Authenticating one does nothing for the other.

"The MCP works but the CLI says `[AUTH_FAILED]`" is this, not a bug. Run
`plaud login` as well.

---

## CLI — 13 commands

`plaud <command>`. All read-only except `login` / `logout`.

| Command | What it does | Measured notes |
|---|---|---|
| `login` | Browser OAuth | Opens a browser; prints `Logged in successfully!` |
| `logout` | Revoke authorization | **Not exercised** — it would destroy the session under test |
| `me` | Current user | `workspace_id`, `member_id` |
| `files` | List recordings | `-p/--page`, `-s/--page-size` (default 20). Prints "Files on this page: N" — **no total is available** |
| `file <id>` | One recording's details | **See below — this one matters** |
| `audio <id>` | Audio download URL | **Presigned S3 URL.** The CLI prints "expires in 24 hours"; the URL carries `X-Amz-Expires=3600` (one hour), on all of the ten newest recordings measured 2026-10-15 (CLI 0.3.14). The object is Ogg for most recordings and MP3 for some (8 and 2 of those ten) |
| `transcript <id>` | Transcript | `-o/--output`, `--block`, `--polished`. **No pagination flag, and none is needed** — see below |
| `summary <id>` | AI summary | `-o/--output`. Returns title / datetime / location / key points |
| `search <keyword>` | Name search | `--from`, `--to`, `--max` (default 50). Reports "Matched N of M scanned" |
| `recent` | Last N days | `-d/--days` (default 7) |
| `today` | Today's recordings | Prints "No recordings created today." when empty |
| `update` | Check npm for a newer CLI | **Not exercised** — it touches a global install |
| `version` | Version + commit + build date | `plaud 0.3.7 / commit bacaae9 / built 2026-08-05` |

### `plaud file <id>` reports what a recording *has*

```
id:            <id>
name:          <name>
created_at:    2026-08-03T03:31:20
start_at:      2026-08-03T02:29:07.842000
duration:      1h01m
serial_number: <serial>
audio:         available
transcript:    available
summary:       available
```

Those last three lines are the useful part: **you can tell whether a recording
has a transcript without fetching it**. The MCP's `list_files` gives no such
signal, so anything driven by the MCP alone has to fetch and find out.

### `plaud transcript` does not truncate

This was the single unknown that could still produce a wrong answer, because
`plaud-download`'s CLI path (`fetch_one.py`) marks what it writes as `complete` and
has no cursor to check that claim against.

Measured: a recording the MCP reports as `total: 94` produced a file with
**exactly 94** speaker-tagged segments. One call returns the whole transcript.

Re-check after a CLI upgrade. A future version could start paginating, and the
`--help` output is the first place it would show.

### The three `--block` values are genuinely different

Same recording, all three blocks:

| `--block` | Size | Segments | What it is |
|---|---|---|---|
| `transaction` (default) | 53,060 B | 94 | Raw transcript — speech as spoken |
| `transaction_polish` | 50,159 B | 94 | Same segments and timings, filler removed |
| `outline` | 2,502 B | 59 | Structural outline with timestamps |

**`transaction_polish` is a filler pass, not a correction pass.** It is 95% the
size of raw, keeps every segment and timestamp, and thins the filler:

| Filler | raw | polished |
|---|---:|---:|
| 呃 | 51 | 15 |
| 就是 | 204 | 153 |
| 那個 | 25 | 23 |
| 嗯 | 5 | 2 |

It also normalises script — one instance of a name written in simplified
characters came back traditional.

**What it does not do is fix mishearings.** In the same recording a speaker's
surname appears one way four times and another way once; the polished version
keeps both spellings. Script normalisation is not disambiguation.

That settles a question this repo had open: `plaud-proofread` is **not** made
redundant by `--polished`. They fix different things — polish removes what
nobody needs to read, proofreading fixes what the ASR got wrong. Running both is
coherent.

---

## MCP — 7 tools

Launched via `npx -y @plaud-ai/mcp@latest`. All read-only except `login` /
`logout`.

`login`, `logout`, `get_current_user`, `list_files`, `get_file`, `get_note`,
`get_transcript`.

**There is no tool *named* `audio` — but the audio is reachable.** `get_file`
returns a `presigned_url`, and Plaud's own `plaud-read` skill uses exactly that.
An earlier version of this file said the recording was "reachable only through
the CLI". That was wrong: absence of a name was read as absence of a capability.

What is true is a cost difference — see `get_file` below.

### The OAuth callback port, 8199

Measured 2026-08-17 against MCP 0.3.8 (`dist/` as published) and CLI 0.3.7. `dist/`
filenames carry content hashes and change per build.

**Five places bind or assume the port.** All hardcode 8199:

| Where | Line | Binds when |
|---|---|---|
| MCP stdio `login` | `dist/index.js:36` | during a login, until it completes or times out (2 min, `:37`) |
| MCP `install` | `dist/install-RTIXREYV.js:466` | same, via the same `runOAuthCallback` |
| MCP `http` mode | `dist/server-VJAFEGJ6.js:1171` | at startup, for the life of the process — no close path (`:1547-1562`); skipped entirely if `PLAUD_CALLBACK_URL` is set |
| MCP `redirectUri` | `dist/chunk-EY5K2UXG.js:28` | (not a binder — the URI the flow sends) |
| CLI `plaud login` | `@plaud-ai/cli dist/index.js:20948` | during a login |

**`lsof` tells them apart.** HTTP mode passes a host to `.listen()`, the others do
not — which lands in the NAME column:

```
lsof -nP -iTCP:8199 -sTCP:LISTEN
```

| NAME shows | Holder | Consequence |
|---|---|---|
| `*:8199` | a login in progress — MCP stdio, MCP `install`, or CLI | releases within 2 minutes |
| `[::1]:8199` or `127.0.0.1:8199` | an `http`-mode server | never releases; stopping it does not affect stdio sessions |
| neither | not a Plaud process | — |

Measured directly: `.listen(p)` reports `TCP *:p`, `.listen(p,"localhost")` reports
`TCP [::1]:p`, same process. Source of the split:
`chunk-5NWKLF3V.js:396` and CLI `:20852` pass no host; `server-VJAFEGJ6.js:1559`
passes `"localhost"`.

**`login` has three exits before it binds anything** (`dist/index.js:42-57`) —
relevant because only the third one takes the port:

| Condition | Result |
|---|---|
| stored token valid *and* `getCurrentUser()` succeeds | `Already logged in.` — no bind |
| `getCurrentUser()` throws non-401 (offline, 5xx) | `Failed to verify login state: …` — no bind |
| no token, refresh failed, or 401 (which also calls `logout()`, clearing the token store) | falls through to `:60` — **binds 8199** |

`getAccessToken()` (`chunk-5NWKLF3V.js:179-194`) starts refreshing 60s before expiry
and returns `null` on any refresh failure, including a network error. The token store
is `join(homedir(), ".plaud")` — per user account, shared by every server process
that user runs.

**The CLI already explains all of this on collision** (`@plaud-ai/cli
dist/index.js:20990-20995`): it names `plaud-mcp http` and another `plaud login` as
likely holders, prints the same `lsof` line, and states that `redirect_uri is fixed
to localhost:8199`. The MCP's own message does not — it says "another `plaud login`
may still be running. Wait a few seconds and retry."

**Not established:** the report that opened
[`#44`](https://github.com/PsychQuant/plaud-mcp-connector/issues/44) recorded a
listener still in LISTEN 40+ hours after a login timeout. Which of the five binders
held it was not recorded, and `http` mode holding it indefinitely is consistent with
the observation. Unreproduced.

### `Not authenticated` does not mean refresh was skipped

Measured 2026-08-17 against MCP 0.3.8 (0.3.7 identical on this path). Read from
source, not executed — no failure was induced to watch it happen.

`Not authenticated. Please login first.` has one origin: `PlaudClient.request`
throws it when `getAccessToken()` returns falsy (`dist/chunk-5NWKLF3V.js:254-257`).

`getAccessToken()` (`:179-194`) **does** refresh, starting 60 seconds before expiry:

| State on disk | Returns | So the caller sees |
|---|---|---|
| no token file | `null` | `Not authenticated` |
| valid, not near expiry | the access token | normal operation |
| near/past expiry, refresh succeeds | the new access token | normal operation |
| near/past expiry, refresh throws | `null` — `catch { return null }` at `:187-189` | `Not authenticated` |
| near/past expiry, no `refresh_token` | `null` | `Not authenticated` |

Rows 1, 4 and 5 are indistinguishable to the user. Row 4 covers a revoked refresh
token, a 5xx, **and a plain network error** — `refresh()` (`:196-227`) rethrows on
fetch failure at `:210-212`, and the `catch` above discards it.

The reason is not lost, only unreported: `refresh()` calls
`onTokenRefresh("error", <type>)` before each throw (`:210`, `:216`), wired to
telemetry at `dist/chunk-EY5K2UXG.js:38`. The classification exists; it goes to the
vendor, not to the user holding the failure.

One adjacent path: `expires_at` is set only when the token response carried
`expires_in` (`:174`, `:224`). Without it the expiry branch never runs, an expired
token is sent as-is, and the symptom is a 401 rather than this message.

Tracked as [`#46`](https://github.com/PsychQuant/plaud-mcp-connector/issues/46).

### `get_file` — carries a lot more than metadata

Measured response for one recording: **140,970 characters**.

| Field | Size |
|---|---|
| `source_list` | 135,268 |
| `note_list` | 3,502 |
| `presigned_url` | 1,726 |
| `id` / `name` / `created_at` / `serial_number` / `start_at` / `duration` | ~140 |

It embeds the transcript source. Two consequences worth stating plainly:

- **It is the expensive door to the audio link.** The CLI's `plaud audio` returns
  the same URL in one line.
- **It is unusable as an availability pre-check.** Pulling 141KB to learn whether
  a 53KB transcript exists costs more than just fetching the transcript. The CLI's
  `plaud file` carries the same availability flags as pure metadata.

### `list_files`

```jsonc
{ "type": "list",
  "data": [ { "id", "name", "created_at", "serial_number", "start_at", "duration" } ],
  "page": 1, "page_size": 10 }
```

Three things it does **not** give you:

- **No total.** You cannot know how many recordings exist without paging until a
  page comes back short.
- **No `has_more`.** Same consequence.
- **No availability flags.** Unlike `plaud file`, nothing says whether a
  recording has a transcript.

And one undocumented constraint: **`page_size` has a minimum of 10.** Passing 3
returns `page_size: Input should be greater than or equal to 10`. The tool schema
documents a default of 20 and no minimum.

Client-side filtering (`query` / `date_from` / `date_to`) paginates **up to 5
pages × 100 = 500 recordings**, which the tool description states outright. The
CLI says the same thing in its own words: `plaud search` "scans up to 500 most
recent recordings".

### `plaud recent` and `plaud today` are the same walk, not a recency endpoint

Read from the installed CLI 0.3.7 source (`dist/index.js`, `src/commands/recent.ts`).
This matters because the obvious reading — "the CLI has a cheap recency endpoint we
are not using" — is wrong, and acting on it would have imported three defects.

The client has no date-aware call at all: `async listFiles(page = 1, pageSize = 20)`
is the whole surface. `recent` walks the same pages and filters locally:

```js
var MAX_PAGES2 = 3;
var PAGE_SIZE2 = 100;
const from = Date.now() - days * 24 * 60 * 60 * 1e3;
for (let page = 1; page <= MAX_PAGES2; page++) {
  const result = await client2.listFiles(page, PAGE_SIZE2);
  ...
  if (hasValidTimestamps && allOlder && result.data.length > 0) break;
}
```

| What | Measured |
|---|---|
| Window | **Rolling `days × 24h` from now**, not calendar days |
| Page cap | **3 × 100 = 300**, and **nothing is printed on hitting it** — unlike `search`, which prints `(Truncated at 5 pages…)` |
| Filter field | `created_at`, not `start_at` |
| Timestamp handling | `new Date(created_at)` on a string with **no timezone suffix** |
| `plaud today` | `listFiles(1, 50)` — **one page**, compared against local midnight |

That last row is a real defect for anyone east of UTC. The API's timestamps are
UTC written without an offset (same recording: `created_at: 2026-08-07T03:10:35`,
`start_at: …T02:01:34`, auto-generated name `2026-08-07 10:01:34` — the name is
local, the fields are UTC). JavaScript parses an offset-less date-time as **local
time**, so on UTC+8 every recording reads eight hours older than it is: `-d N`
covers roughly `24N − 8` hours, and `plaud today` drops recordings made early
this morning.

**The window semantics cannot be measured from outside.** Five black-box probes
(`-d 1..5` against a library spanning six days) fit *both* a calendar-day model
and a rolling-24h model equally well — every recording in that library was made
in the morning and the probe ran in the afternoon, so the two models' boundaries
landed on the same side of every data point. Only `from = Date.now() - days*24h`
settles it. **After a CLI upgrade, re-check both the source and the probes** —
the probes alone will agree with whatever you already believe.

None of this is a reason to avoid the CLI generally — `plaud transcript` and
`plaud audio` remain the right tools. It is a reason not to use `recent` / `today`
for choosing a range to download, which instead goes through `list_files` with
explicit `date_from` / `date_to` and compares API timestamps only to other API
timestamps.

### `list_files` with filters reports its own scan (measured 2026-10-06)

With `date_from` / `date_to` / `query` set, the tool scans the 500 most recent
recordings, ignores `page` / `page_size`, and answers with its own accounting
alongside `data`:

```jsonc
{ "data": [ ... 6 recordings ... ],
  "scanned": 500, "matched": 6, "truncated": true, "complete": false,
  "scanned_back_to": "2026-04-13T09:33:14.000Z",
  "note": "Only the 500 most recent recordings were searched; there are older ones this result does not cover." }
```

Request was `date_from: 2026-10-01`. `complete` is **false** although every recording
since 2026-10-01 is inside the scan: it means "older recordings exist that were not
searched", not "this range is incomplete". The usable test for a range is whether
`scanned_back_to` is earlier than 00:00 UTC on the day before its `date_from`: it is
UTC and `date_from` is a local date, so in UTC+8 comparing calendar days leaves up to
eight hours unscanned, and the earlier "on or before `date_from`" test up to thirty-two
(for `date_from` 2026-10-01: anything from 16:00 UTC on 2026-09-30 to the end of 2026-10-01). This was measured once, on one
account, against the MCP package version the plugin declares at the time of writing;
re-measure after an MCP upgrade.

**Version note (2026-10-15, [#88](https://github.com/PsychQuant/plaud-mcp-connector/issues/88)).**
This section describes releases up to 0.3.13. On 0.3.14 a call with only `date_from` /
`date_to` is answered with `data`, `page`, `page_size` and `type` and none of the scan
fields, and the tool description says the dates are applied server-side and exact. The
scan accounting is still in the 0.3.14 code, presumably for `query`; that path was not
re-run. Text elsewhere in this repository that tells the model to read `scanned_back_to`
was written against the older behaviour.

### No folder or tag key in the official responses (measured 2026-10-15)

In the 0.3.14 sample, no response field suggested a folder or a tag, and
no tool took a parameter naming one. This was a finding about key names,
in a sample, on one account. The web app does group recordings into folders (observed
2026-06-11 and recorded on #63 from the retired sibling plugin's issue; not re-checked
here), and the same source says the web app implements a folder as a filter on tag ids, so
folder and tag are probably one mechanism. This section treats them together.

Measured read-only on one account against `@plaud-ai/mcp` 0.3.14 (resolved from
`@latest`), which offers seven tools: `get_current_user`, `get_file`, `get_note`,
`get_transcript`, `list_files`, `login`, `logout`. For each call the key paths were
collected over every object returned, walking arrays element by element. String values
were neither recorded nor opened, so a folder name or tag id sitting inside a string (the
JSON text in `data_content`, a path in `data_path` or `data_link`) would not have been
seen.

| Call | Sample | Key paths |
|---|---|---|
| `list_files` | the 150 newest recordings (3 pages of 50) | `id`, `name`, `created_at`, `serial_number`, `start_at`, `duration`, each present in 150 of 150 |
| `get_file` | 8 recordings | the same six, `presigned_url`, `source_list[]` and `note_list[]` with `data_content`, `data_id`, `data_link`, `data_title`, `data_type` (notes also `data_path`, `data_error_code`, `data_tab_name`) |
| `get_transcript` | 60 segments from 3 recordings; `block` not given, and the response says `transaction` | `start_time`, `end_time`, `content`, `speaker`, `original_speaker`, `segment_uid` (the `get_transcript` section below, measured on 0.3.7, lists no `segment_uid`) |
| `get_note` | 3 notes | `data_content`, `data_id`, `data_link`, `data_title`, `data_type`, `data_path`, `data_error_code`, `data_tab_name` |
| `get_current_user` | 1 | `id`, `email`, `nickname`, `avatar`, `workspace_id`, `member_id` |

`get_note` and `get_transcript` are views of the `get_file` record, not a second source:
the 0.3.14 code calls `getFile` in both and reads `note_list` or `source_list` from the
result. Only the default block of `get_transcript` was sampled. `outline` segments carry
`start_time`, `end_time` and `topic` (one call); `transaction_polish` and `mark_memo` were
not sampled.

No key path in any of them contains `folder`, `tag`, `categor`, `label`, `group` or
`dir`. `serial_number` was null on every one of the first 50 records on a re-run, and the
key was still there, so for those records the response writes an empty field as null
rather than leaving it out. That says nothing about a key that exists only on recordings
that have it set. `list_files` takes `query`, `date_from`, `date_to`, `page` and
`page_size`; none names a folder or a tag.

A second check does not depend on the sample: the package's own code (0.3.13 and 0.3.14,
13 files each) contains none of `folder`, `filetag`, `tag_id` or `categor`, so the MCP has
no code that reads or filters on them.

The CLI is not a second source. `plaud file <id>` prints the same fixed set of lines for
every recording (the six fields and whether audio, transcript and summary are
available), so what it shows is what it chooses to print, not what the response
carries; it says nothing either way. In CLI 0.3.14, the version this was run with,
`plaud files` takes `--page` and `--page-size` and nothing else; 0.3.15, the current
release, adds `--date-from` and `--date-to` (read in the package, not run).

So no response looked at here gives a cache anything to record as a folder or tag, and
this repo offers no folder or tag filter (#63). Tag ids do exist somewhere:
the retired sibling plugin's own issue (observed 2026-06-11, recorded on #63) reports
that the web app's list endpoint `/file/simple/web` returns a `filetag_id_list` for each file.
That endpoint is not part of the surface measured here and was not tried for this
change; the sibling plugin itself did not use it, it read the folder name off the web
page in the browser.

What this does **not** establish:

- other accounts, recordings shared into an account, or plans other than the one measured;
- later releases: the package is resolved from `@latest`, so a field can appear without
  this repo changing;
- what the string values contain (see above);
- the `transaction_polish` and `mark_memo` blocks of `get_transcript`;
- whether a recording that is in a folder looks any different. No positive control was
  run. The one day the sibling issue gives (2026-06-11) has a single recording on this
  account, so the two meetings it describes cannot be found here, and the MCP does not
  say which recordings are filed.

Re-measure after an upgrade.

### `get_transcript`

```jsonc
{ "file_id": "...", "block": "transaction",
  "total": 94,          // total segments — present on every page
  "offset": 92, "limit": 200, "returned": 2,
  "next_cursor": null,  // base64 `{"o":N}` while more remain
  "segments": [ { "start_time", "end_time", "content", "speaker", "original_speaker" } ] }
```

- `next_cursor` is a **top-level key**. Exhaustion is a JSON **`null`** — not a
  missing key, not an empty string.
- The cursor is base64 of `{"o":<offset>}`. Verified by decoding one. **Treat it
  as opaque anyway** — an encoding you reverse-engineered is a dependency you did
  not negotiate.
- `limit` is **not silently downgraded**: ask for 200 and the response echoes
  200. The schema caps it at 500; the default is 50.
- **`total` exists**, which makes completeness arithmetic (`offset + returned >=
  total`) rather than a judgement about whether a cursor looks empty. Prefer the
  arithmetic.

**A recording with no transcript returns a bare `[]`, not an object.** The two
shapes are not interchangeable: reaching for `.next_cursor` on the empty case is
reading a property of an array. Treat `[]` as "no visible transcript" and report
the processing state as unknown unless the service supplies a reliable signal.

---

## How the official plugin is distributed — and why one documented command cannot work

`@plaud-ai/mcp` is not only an MCP server. The published tarball also contains a
Claude Code **plugin**:

```
package/plugin.json   { "name": "plaud", "version": "0.3.7", … }
package/.mcp.json     { "mcpServers": { "plaud": { … } } }
```

It reaches Claude Code through the **skills-directory** mechanism, not a
marketplace. From the package's own bundled source:

```js
await installSkillsToClaudeCode();
console.log("Plaud Skills have been installed to ~/.claude/skills/ for Claude Code.");
```

A folder under a skills directory carrying a `plugin.json` is loaded as
`<name>@skills-dir` on the next session — no marketplace, no install step. That
is why `npx @plaud-ai/mcp` offers `clean-plugin` (which *clears* the Claude Code
plugin cache) but nothing that publishes or registers a marketplace: grepping the
bundled output for marketplace registration finds nothing at all.

### The consequence

Plaud's upgrade instructions end with:

> Then reinstall inside Claude Code:
> `/plugin install plaud`

**That command cannot succeed on any machine.** `/plugin install <name>` resolves
names against *registered marketplaces*, and no marketplace publishes `plaud` —
Plaud does not operate one. Running it returns `Plugin "plaud" not found in any
marketplace`. The working path is `npx @plaud-ai/mcp install`, after which the
plugin loads on the next session with nothing further to type.

The two mental models got crossed in the docs: a skills-dir plugin is installed
by *placing a directory*, and a marketplace plugin is installed by *name*. The
instructions distribute one and then tell you to install the other.

### What this repo does instead, and what that costs

This plugin ships through a marketplace (`/plugin marketplace add …` then
`/plugin install …@…`). That is one more step at install time. What it buys:
a declared version, an update path, and visibility in the `/plugin` UI — none of
which a skills-dir drop has. The trade runs the other way too: zero-step install
is genuinely nicer, right up until someone needs to know which version they are
running.

**Not measured:** `plaud-mcp install` was never executed here — it rewrites the
client's own configuration, which is not something to do to a machine in order to
document it. Everything above is read from the published tarball, the `--help`
output, and the absence of any `plaud` entry in this machine's registered
marketplaces.

### If you reach the MCP through `npx`, none of this applies

`.mcp.json` in this repo runs `npx -y @plaud-ai/mcp@latest`, which fetches the
package at launch and never touches `~/.claude/skills/`. Plaud's upgrade
procedure — `npm install -g`, `clean-plugin`, reinstall — is for people who used
its installer. On the `npx` path there is nothing to upgrade: `@latest` already
resolves fresh each launch.

## The official plugin ships seven skills, not just seven tools

Enumerated from the tarball's `skills/` directory:

| Skill | What it does |
|---|---|
| `plaud-shared` | Auth, error handling, output conventions — the prerequisite read for the others |
| `plaud-browse` | List and paginate recordings |
| `plaud-find` | Find a recording by name keyword, date range, or topic |
| `plaud-read` | Read transcript, summary, notes; get the audio link via `get_file` |
| `plaud-followup` | Generate a follow-up email, thank-you note, action-item list, **SOAP note**, or meeting brief |
| `plaud-digest` | Roll several recordings into a weekly or monthly digest |
| `plaud-export` | Push content to Notion, Slack, HubSpot, Linear, Gmail, or a webhook |

This file previously documented the seven MCP **tools** and stopped there, which
made the official offering look narrower than it is. Reading a tool list is not
reading a package.

**They are only present if `plaud-mcp install` was run** — that is the command
that copies them into `~/.claude/skills/`. Running the MCP server through `npx`
(what this plugin's `.mcp.json` does) starts the server and installs nothing. So
the two distributions are **alternatives, not layers**: a user who installed this
plugin does not get those skills by default.

## Packaging

| | `@plaud-ai/cli` | `@plaud-ai/mcp` |
|---|---|---|
| Baseline measured | 0.3.7 (2026-08-05) | 0.3.7 (2026-07-30) |
| Latest on npm, 2026-10-15 | 0.3.15 | 0.3.14 |
| First published | 0.1.0 (2026-04-10) | 0.1.0 (2026-04-02) |
| `license` field | **absent** | **absent** |
| `repository` field | absent | absent |
| Binary | `plaud` | — |

Both packages omit `license`, which by default means all rights reserved. This
repo does not redistribute either — `.mcp.json` runs `npx -y @plaud-ai/mcp@latest`,
so the package is fetched from npm by the user's own machine. Nothing of Plaud's
is vendored here.

`@latest` also means the dependency is **unpinned**: Plaud shipped 46 versions in
four months, and any of them reaches users without a release on this side.

---

## What is still unmeasured

- **Rate limits.** Normal use did not trigger throttling. No limit was probed for,
  so "there is no rate limit" is *not* what this says.
- **Token refresh stability.** A `auth:token_refresh` telemetry event exists, so
  refresh is implemented. Whether it holds over weeks needs weeks.
- **`logout` and `update`.** Deliberately not run — one destroys the session under
  test, the other mutates a global install.
- **Whether `plaud audio`'s URL needs auth headers.** It downloaded without any,
  but only the unexpired case was tried.
- **Folders and tags on other accounts, shared recordings or other plans.** See
  [the measurement](#no-folder-or-tag-key-in-the-official-responses-measured-2026-10-15):
  one account, one moment, key names only.

---

## Telemetry

`@plaud-ai/mcp` sends PostHog analytics by default. `DO_NOT_TRACK=1` disables it.
Transcript content is not sent — the events are usage counters — but the fact of
the default being on is worth knowing.
