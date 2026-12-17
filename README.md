# plaud-mcp-connector

Use Claude Code to check your Plaud connection, search downloaded transcripts,
export subtitles and manage cloud recordings. The plugin runs the official
Plaud MCP and keeps a local cache for searches that work offline.

[Project page](https://plaud-mcp-connector.vercel.app) · [Measured tool support](docs/official-surface.md)

> **Independent project.** Built and maintained by a Plaud user, not by Plaud.
> Not affiliated with, endorsed by, or supported by Plaud Inc. Problems with this
> plugin belong in [its issue tracker](https://github.com/PsychQuant/plaud-mcp-connector/issues),
> not with Plaud support. For Plaud's own integration see
> [docs.plaud.ai](https://docs.plaud.ai/plaud-mcp-cli/mcp).

## What you can ask

| Request | How it works |
|---|---|
| 哪一個 Plaud 帳號連上了？為什麼 CLI 要我再登入？ | `plaud-login` checks the active MCP connection and the CLI separately. |
| 查一下這筆錄音的逐字稿處理進度。 | `plaud-manage` reads the available task signals and identifies unknowns. |
| 把這兩場訪談移到研究資料夾，先讓我看會改到什麼。 | With write access, `plaud-manage` previews the exact change and waits for approval. |
| 哪場會議提到「預算分兩期」？ | `plaud-search` searches the transcripts you chose to download, with timestamps and coverage. |
| 幫我把上週的課程錄音轉成字幕。 | `plaud-to-srt` converts a timed transcript to a local subtitle file. |

Plaud's newer search tools can also return online matches. Their availability
and coverage depend on the workspace. Local search can find a literal phrase
or regular expression in a known collection, even when Plaud is offline.

## Install

```
/plugin marketplace add PsychQuant/plaud-mcp-connector
/plugin install plaud-mcp-connector@plaud-mcp-connector
```

For updates, open `/plugin` → Marketplaces → plaud-mcp-connector → Enable auto-update.
The marketplace and plugin have the same name, so keep the suffix in the install command.

Use Node.js 20 or later for the official MCP, Python 3.10 or later for the local
tools and hooks, and a Plaud account with Cloud Sync enabled for cloud access.
If you already installed the official MCP, choose one registration per task.
Two registrations can share credentials but have different tool lists.

Ask Claude to check your connection. For a new login, complete the browser and
identity confirmations yourself. For direct-to-disk downloads you can also
install the optional CLI with `npm install -g @plaud-ai/cli` and use `plaud login`.
The CLI holds a separate login. Existing cache files need no migration.

## Skills

### `plaud-login` — check, reconnect or sign out

Ask which account and workspace are connected or which operations are available.
The skill checks the current host's tools and uses `get_current_user` for identity.
A retired tool can name a replacement on the same connection. A general permission
denial stops the operation. A network timeout is reported separately from a login failure.

From a checkout, run these checks separately. The first one is offline. The
second runs `plaud me` and discards the account details.

```sh
python3 scripts/connection.py status
python3 scripts/connection.py status --check-cli
```

`check_in_host` means the active MCP must be checked in the client. When the
client cannot show the login confirmation, run `npx -y @plaud-ai/mcp@latest login`
in an interactive terminal. On macOS the skill can open Terminal at your request.
Finish the login, restart the local MCP or client and check the account before
resuming. Sign out explicitly on the connection you intend to revoke. Your local
cache remains on disk. Use a separate `PLAUD_CACHE_DIR` for a different account.

### `plaud-manage` — check status and organize cloud recordings

Use it to browse folders, check a recording's processing status or review a
change. The skill checks the target, previews the operation with `dry_run: true`
and asks you to confirm. A Claude Code hook also requests a host decision for
each actual write on the bundled and standard Plaud tool names. If a version
changes, review a fresh preview. Completed operations are reported from receipts.

#### Optional write access

The bundled configuration leaves writes **off by default**. On an eligible
identity connection, the official server needs **both** the write-tool switch
and an appropriate OAuth grant. To request file operations for one Claude Code
session, start the client from a trusted terminal with the following environment.
The four read scopes below are the defaults in MCP 0.3.19. If you already use a
narrower selection, keep it and add only the scope you intend to request.

```sh
PLAUD_WRITE_TOOLS_ENABLED=1 \
PLAUD_SCOPES="files-all file-sources file-notes file-audio files-write" \
claude
```

An existing login can retain its earlier grant. If the service offers the
requested access, authorize it interactively in that same environment.
Check the active account and preview before proceeding. A missing or denied
permission stops the operation. Restart without the switch to hide write tools.
Hiding the tools does not revoke a grant. Use Plaud's sign-out and authorization
controls to revoke it.

| Scope | Operations and effects |
|---|---|
| `files-write` | Create folders, rename, move, trash and restore items. Editing a summary overwrites it without version history. Trimming creates a new recording. The skill disables automatic processing unless you approve the quota cost. |
| `share-write` | Separately opt in to create or revoke **public links**. Anyone with a live link can read the selected content. Check the audience, fields and expiry before confirming. |

The plugin does not upload files, permanently delete recordings or start
transcription on an existing recording. [Tool and account limits](docs/official-surface.md)
explain what has been verified offline.

### `plaud-download` — land transcripts on disk

Downloads the transcripts of **a range you name** — the last two weeks, September,
these three meetings — and writes one markdown file per recording to
`~/.plaud-connector/cache/`. It lists the range, shows how many are already cached
and how many it would fetch, **asks you to confirm**, then downloads them one at a
time. Through the official CLI each recording also gets its polished transcript (for
subtitles) and its summary (searched by `plaud-search`); without the CLI, the MCP path
caches the raw transcript and the summary, and subtitles come from the raw one.

It does not keep anything in sync, and that is why it is called *download*. There
is no whole-library mode, nothing is fetched unless you named a range, and a
recording added to Plaud later is not in the cache until a download names it. The
cache is whatever you chose to download — and `plaud-search` says so every time it
answers.

With a compatible CLI (0.3.15 table format), a personal date range can be
listed and downloaded with just the CLI login. Preview it from a checkout with
`python3 scripts/list_range.py --since 2026-09-01 --until 2026-09-30`.
Both dates are inclusive in the machine's timezone. Names can be truncated.
The helper verifies IDs and pages until an empty page, stopping at 20 pages.
It rejects mismatched dates, repeated IDs and unreadable tables. Use results
only on exit 0 with `complete: true`. Listing alone downloads no audio or text.

For MCP downloads, upgraded accounts use `list_recordings`, `get_recording` and
`read_content` with separate cursors per object. Classic Portal connections
use `list_files` with page numbers for dates and scan accounting for names.
The skill reports incomplete coverage before you decide whether to proceed.

```
把 9 月的錄音抓下來
download my Plaud transcripts from the last two weeks
```

### `plaud-search` — search what was actually said

Regex search across the cached transcripts. Runs entirely locally: no API calls,
no quota, no network. Results group per recording, newest first, with the matching
lines and their timestamps.

```
哪次會議談到預算拆兩期？
which recording mentions Kubernetes migration
search my transcripts for "action item"
```

### `plaud-to-srt` — subtitles from a recording

Turns a timed transcript into `.srt`. Give it the recording's name. An existing
complete copy converts locally. If a download is needed, the skill fetches
that one recording using your selected CLI or MCP connection.

Name lookup uses the selected connection's search or listing tools. It
checks each candidate against the requested name and asks about ambiguous
matches. An incomplete scan cannot rule out an older recording.

Subtitle timing depends on the source. The CLI 0.3.15 format has whole
seconds. The MCP can preserve milliseconds when supplied. If a segment
has no valid end, the converter estimates one. Untimed text alone cannot
produce a timed transcript.

MCP downloads cached before #67 can have start-only lines. A cue then runs
until the next one begins and the final cue gets a four-second estimate.
Request a fresh download from your chosen source to replace these copies.
The CLI's `--force` path trades precision for a direct write to disk.

Cues that look like the recogniser filling silence or noise are marked, not removed.
A speech recogniser given a long silence tends to write something anyway: a
three-character token held for forty seconds, a subtitle credit it learned from its
training data, a phrase repeated until it gives up. `to_srt` keeps such a cue with
its words and timing as they were and puts a line `(疑似雜音/沉默幻覺 [low_cps: 0.07
chars/s over 41s])` above the words, then says on stderr how many it marked.
`--strip-hallucinations` drops them, `--no-flag` turns the check off, and
`--ghost-phrases FILE` adds phrases for one run. A flag means "listen to this", not
"nobody spoke": the thresholds and the Mandarin phrase list come from tutoring
sessions, and how well they hold on meetings, lectures or other languages has not been
measured (use `--no-flag` for those). The silence rule needs an end time, so a recording
downloaded as start-only lines gets only the phrase and repetition checks, and nothing
says so.

**Recordings longer than 99 minutes work as of v0.10.1.** Before that they were
silently truncated at the 100-minute mark and the `.srt` gave no sign of it —
valid syntax, continuous timecodes, and four-fifths of a 7.4-hour transcript
missing — 281 segments in the cache, 57 cues in the file.
The CLI writes *total* minutes, so the field passes two digits at 100 (`100:05`,
then `446:12` at seven hours) and the parser had been built for two. If you
produced subtitles from a long recording before v0.10.1, redo them: the old file
looks complete and is not. See #50.

**A whitespace tail no longer costs quadratic time (#57).** A transcript line
whose text was only whitespace after its timestamp — `[00:10]` and 12 KB of
spaces — took five seconds to reject, and four times longer for every doubling
of the tail; the same shape with a speaker prefix (`[00:10] S:` and tabs) grew
at the same rate from a lower start, giving up on the speaker and matching the
rest as text. `--file` accepts any markdown, so that was a reachable local
denial of service. Matching now strips the tail first, in the one place the
pattern is applied, and no captured group changes (checked over every code
point against the pattern's own flags). The test suite times a family of such
lines — 323 shapes: the pattern's bracket forms crossed with the four named
whitespace classes and, on a spanning subset of the forms, with every class
the parser leaves inside a line; lines that survive the strip, in Latin, CJK
and tab-mixed text; lines with no closing bracket, or that grow inside one;
and blocks of many short lines that are dropped, kept as cues, or kept with a
lost end, every line of a block carrying its own timestamp and its own text —
on every path a line can reach the pattern, and on every list the tool walks
once per line or per cue that the family reaches (the class docstring names
the ones it does not), checking not only that the lines arrive but what they
become: how many cues came back out, how long the longest one still is, and
how many bytes reached the `.srt`. The children are killed when they stop
making progress, and each shape is measured against a same-length control
line, because ten rounds of review each found the previous guard covering one
region of the defect. The guard is the suite's heaviest item and roughly
three fifths of its wall time: on one 18-core machine, idle, `make test` went
from 10.5 s (637 tests, before the fix) to 25.5 s (650 tests), of which the
guard class is 15.2 s, and its eleven child processes need on the order of
two gigabytes between them. The absolute numbers move with the machine; the
ratio is the part worth remembering.

**Five other things changed in the same release**, each out of a review round on
that fix, and none of them announced by the paragraph above until a reviewer
pointed out that a user upgrading was not being told their subtitles now go
through a filter:

- **A malformed timestamp is now rejected rather than guessed.** `00:412` used
  to come back as 412 seconds and `10000:00` as 600000 — plausible numbers, in
  a function whose docstring said those raise. A malformed *start* now drops
  the line (and is counted); a malformed *end* is discarded with a warning and
  the duration inferred. See #53.
- **Cue text is filtered.** Control, format, surrogate, private-use and
  line/paragraph-separator characters are removed from every cue, so a
  transcript cannot address your terminal. Characters that carry meaning are
  kept — ZWJ, ZWNJ, LRM, RLM — and whitespace is normalised rather than
  deleted, because deleting a separator joins the words on either side.
  **Anything removed or normalised is counted**, on stderr and in the ledger,
  including on `--preview-sources`.
  *Unassigned* code points are deliberately **not** removed: unassigned is a
  property of the running Python's Unicode tables, not of the character, so
  that rule deleted letters assigned after the interpreter was built. And this
  is a category rule, not a guarantee — variation selectors pass through it.
  What makes it safe is the count, not the coverage.
- **Losses that used to reach only stderr now ride the success line**: discarded
  end times, corrected cue ends, removed or normalised characters, and cues
  that held nothing but invisible characters — alongside the dropped-line
  count. The success line reports the cues **in the file**, and those five
  numbers close over every non-blank line of the input.
- **`--preview-sources` declines more often, and says why.** It now refuses when
  either side dropped a line, when the two cue counts differ, when the timelines
  diverge, and when every line that differs sits at a timestamp the recording
  uses more than once — cases where the pair it used to show was two different
  moments — and when the transcript's header holds lines that are not
  `key: value`, since some of what the file says may then have been read as
  header. A repeated timestamp on its own does not stop it: if some other line
  differs at an unambiguous moment, that pair is shown.
- **The `⚠ marked incomplete` warning can fire on the default path.** It read
  the transcript's frontmatter flag from whichever file was being subtitled,
  and the default is the polish, which has no frontmatter — so on the shipped
  path it could never fire at all.

Before this was fixed, the CLI path produced **no subtitles at all** — the two
paths write different timestamp shapes and only one was understood, so the
recommended way to index was the one that could not be captioned (#40).

Subtitles use Plaud's cleaned-up transcript by default, so the fillers stay off
the screen — but that is a preference, not a verdict. Qualitative work measures
disfluency: hesitation and restarts are the data, and polish deletes them. The
first time a recording has both versions you get asked once, shown one line of
your own recording rendered both ways, and the answer is remembered in
`~/.plaud-connector/config.json`.

Search does not follow that preference and cannot be made to. `plaud-search` keeps
matching the verbatim text, because what you remember is what someone *said*,
not what an AI tidied it into. Both versions sit in the cache; only one of them
is searched, so a hit is never counted twice.

```
把上週的產品週會轉成字幕
make subtitles from the Kubernetes migration meeting
```

### `plaud-proofread` — fix what the ASR misheard

Runs `bestasr`'s proofreading pipeline over a cached transcript and stores the
result **beside** the original, never over it. This is the ceiling on search: if
Plaud heard "Iverson" as "艾佛森", no amount of fixing the search finds it — the
fault is in the text. Hits from the corrected copy are tagged `[corrected]` so a
correction is never quoted as verbatim speech. Requires the optional `bestasr`
plugin.

```
這段逐字稿的人名都聽錯了，幫我校對
proofread the research meeting transcript against these slides
```

### `plaud-download-audio` — get the original recording back

Downloads the audio file itself, not its transcript. Useful for archiving, for
editing, or for running a different ASR over it.

The CLI supplies a short-lived signed link. On V2 the skill requests
`get_recording` with `include_downloads=true` and checks the audio object.
On Portal the older `get_file` can return a large payload along with the link.
MCP downloads require a host that can save the file privately. Download links
are sensitive. Use them immediately and keep them out of reports and caches.

```
把那次會議的音檔抓下來
download the audio from the Kubernetes migration meeting
```

### `plaud-outline` — the shape of a recording, cheaply

Plaud's `outline` block is about a twentieth the size of the full transcript and
still timestamped. Answers "what was this about, and where do I jump to" without
pulling 53 KB through the model.

It is AI-written structure, not speech — and it **skips things** (59 outline items
against 94 transcript segments in one measured recording), so "the outline does
not mention it" is not evidence it was not discussed.

```
這場在講什麼
what was that meeting about
```

### `plaud-repo-audit` — re-measure this repo against the official surface

For whoever maintains this repo, not for whoever installs the plugin. It lives in
`.claude/skills/`, which a plugin install is not expected to load (to be confirmed after the first release that ships this), so it appears only when
you work inside a clone of this repo.

`docs/official-surface.md` is a snapshot of what Plaud's CLI and MCP actually do.
This re-measures it and reports what changed, and what that means here.

Its checklist is not generic — each item is a specific way this repo has been
wrong about someone else's software: reading a tool list instead of opening the
tarball, treating a present field as a cheap one, inferring behaviour from a
missing flag. Run it before trusting the doc, not after being surprised by it.

```
官方有沒有改
audit the official surface
```

## How search works

No embedding service, no vector database, no extra dependency. Transcripts are
plain markdown on disk; search is `ripgrep` (or `grep` where ripgrep is absent).
One transcript segment per line, so every hit maps back to a timestamp in the
audio.

```bash
# the engine is usable directly, if you prefer a shell
python3 scripts/cache.py status
python3 scripts/cache.py search -- '預算|budget'
python3 scripts/cache.py show <recording-id>
python3 scripts/cache.py show --kind outline <recording-id>   # or summary / polish / proofread
python3 scripts/cache.py show --kind outline --fresh-only <recording-id> || ...   # exit 3 if stale
```

## Limits — stated plainly

- **Local search covers what you downloaded.** A recording you never named in a download
  is not searchable, however recent. Every search prints how many recordings it
  searched and the date span they cover; the skill is instructed to quote that
  line, and never to answer a bare "no match".
- **Cloud folders and local search have different scopes.** An authorized V2
  connection can browse folders. The local cache has no folder or tag filter.
  A missing transcript or an empty search cannot tell you whether a word was spoken.

- **A big range is slow.** Transcripts are paginated, so a long recording takes
  several fetches. Without the CLI installed, every page also passes through the
  model context. Install `@plaud-ai/cli` (above) and name a narrower range.
- **Completeness is tracked, not assumed.** A recording whose fetch was cut short
  is marked incomplete, fetched again by a download that covers it, and flagged in search results
  as `⚠ partially indexed`. `cache.py status` shows the count. This exists because
  v0.1.0 silently kept only each transcript's first page and reported "no match"
  for words that were spoken.
- **A transcript line the parser does not recognise is dropped, but no longer
  quietly.** Every non-blank line after the frontmatter that does not become a
  cue is counted; its shape — not its words, and not its digits — is named on
  stderr, and the count rides along with the cue count on stdout so a caller
  reading only the success line still sees it. The counter asks whether the line
  *became a cue*, never whether it *looks like* one: three attempts at the
  looks-like question each left a shape out (an indented line, a `(` bracket, a
  markdown bullet), because that question has to enumerate and producer drift
  does not. The cost of the inversion is the mirror image — prose written into
  the body counts as a drop — and that is the right way round, because prose in
  the body is itself a contract violation worth naming. This exists because two
  defences that were each individually reasonable left a gap between them:
  dropping unrecognised lines is deliberate (blank lines, frontmatter), and the
  guard against a broken file fires only when *nothing* parsed. Neither covered
  *partly* — one fifth parsed is not zero, so #50 lost most of a transcript in
  silence. Treat the warning as a
  contract gap rather than a bad file: the shape probably needs adding to
  `scripts/cache.py`.

  Where the count reports depends on how you invoke it. With `-o` or `--out-dir`
  it rides on the success line (`wrote N cues (K content line(s) dropped — see
  stderr)`); with neither, stdout *is* the subtitle file, so the same sentence
  goes to stderr instead. Exit stays 0 either way — the file was written and is usable —
  so a caller checking only the exit status has to read the cue line.

- **Which lines count as the file's header is decided by the file's kind, not by
  what the lines look like.** `cache.py` writes a `---` block only for
  `--kind transcript`; polish, summary and outline are bare bodies. So in a
  polish file a first line of `---` is *content* and is counted, while in a
  transcript the block runs delimiter to delimiter whatever it contains and is
  never parsed for cues. Five earlier attempts asked instead what the lines
  *looked* like, and each one either ate content or turned metadata into
  subtitles (#50).

  **The three numbers are a ledger, and the tests check the numbers.** `wrote N
  cues (H header, K dropped)` accounts for every non-blank line in the file, so
  nothing the tool removed goes unmentioned. Every count the tool prints — the
  ledger, the drop warning, the header warning, the zero-cue diagnostic — is
  compared as an integer by the suite, and each one turns it red when corrupted.
  A test reads the tool's own syntax tree and fails if any value reaching a
  stream is not registered against the assertion that covers it, so a new one
  cannot be added silently. Three times this was claimed of numbers nothing was
  checking — the assertions looked for a word rather than a value, then covered
  one surface of three, then four of eight — each time because the evidence was
  drawn from the same list as the claim. When some of what the header swallowed would have parsed as
  a cue, stderr says how many — but the count does not depend on that judgement,
  which is the point: an earlier version reported the header *only* when its
  contents were cue-shaped, so every shape the parser could not read stayed
  invisible to the very warning meant to report the parser's blindness.

  This matters most for `--file`, where an arbitrary path gives nothing to
  consult and a leading `---` block is taken as a header regardless. Point
  `--file` at a *polish* file that starts with `---` and the block is still
  consumed — but now you are told what went into it. Prefer the recording id
  when the file came from the cache; `--file` is for transcripts from elsewhere.
- **Log in one connection at a time.** Local login flows can share port 8199.
  Finish the first sign-in before starting another.

## Privacy

Keep transcripts and recordings outside version control. Local cache searches
run on your machine. Results you ask the assistant to interpret enter the
conversation. The MCP download path also sends transcript pages through
the model. The CLI download path can write directly to disk. Treat downloaded
files, cached summaries and links as sensitive. Check the selected account,
audience and content before authorizing cloud writes or creating public links.

## Related

- [Official Plaud MCP docs](https://docs.plaud.ai/plaud-mcp-cli/mcp) · [Plaud CLI](https://docs.plaud.ai/plaud-mcp-cli/cli)
- `@plaud-ai/mcp` on npm — the server this plugin runs

## License

MIT
