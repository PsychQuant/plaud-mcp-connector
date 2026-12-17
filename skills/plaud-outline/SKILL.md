---
name: plaud-outline
description: |
  Get the shape of a recording — what it covered and roughly when — without
  pulling the whole transcript. Use when the user wants an overview rather than
  a search or a full read: "what was that meeting about", "give me the structure
  of the lecture", "which part covers X, roughly", "這場在講什麼", "那個會議的大綱",
  "跳到討論預算的那段". Also triggers in the languages Plaud localises for (its own
  hreflang list): "Worum ging es in der Besprechung", "¿de qué trató la reunión?",
  "de quoi parlait la réunion", "その会議は何の話だったか", "di cosa parlava la riunione",
  "waar ging die opname over", "sobre o que foi a reunião", "cuộc họp đó nói về gì",
  "การประชุมนั้นเกี่ยวกับอะไร", "mesyuarat itu tentang apa", "عمّ كان الاجتماع".
  Not for finding an exact sentence — that is plaud-search.
---

# Plaud Outline — the shape of a recording, cheaply

Plaud produces three views of the same recording. Two of them were already in
use here; this is the third.

| Block | Size, one measured recording | What it is |
|---|---|---|
| `transaction` | 53,060 B, 94 segments | Everything said |
| `transaction_polish` | 50,159 B, 94 segments | Same, filler thinned |
| **`outline`** | **2,502 B, 59 timestamped items** | **Structure** |

Roughly a twentieth the size (21× by bytes, 13× by characters — CJK costs three
bytes each, so the two ratios differ), and still timestamped. That combination is
what makes it useful: a summary tells you what a meeting was about but gives you
nowhere to jump to; a transcript gives you everywhere to jump to at twenty times
the cost of reading it.

## What this fills

| The question | The tool |
|---|---|
| Who said what, at exactly which second | `plaud-search` |
| What was decided | the cached summary (`plaud-search` finds those too, marked `[summary]`) |
| **How this recording is laid out, and where to jump** | **here** |

Cached but deliberately kept out of search — see "What an outline is not" below.

## Choose a source

Check local data first. For remote reads follow `plaud-download`'s account
and tool selection. The official CLI can retrieve the outline alone via
`plaud transcript` with `--block outline`. For an MCP selection stay on the
same connection and workspace.

Follow only an explicit account-version or retirement redirect naming a
visible replacement on the same authorization. Stop on a generic
`PERMISSION_DENIED` or revocation. For `AUTH_REQUIRED` or `[AUTH_FAILED]`,
use `plaud-login` for the affected connection. Never switch accounts or tools
to bypass a failure.

## Steps

### 1. Find the recording

For a name, use the local `cache.py find` command in `plaud-download`.
When the user remembers a topic instead, search the transcript cache.

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/cache.py" search -- '<distinctive words>'
```

The `--` makes a pattern that starts with a dash a pattern and not an option. The pattern goes in single quotes, and a `'` in the pattern becomes `.`, which matches any character there (inside `[...]` it is a literal dot instead, so a pattern with a quote in a bracket expression needs rewording).

Ask which recording if more than one fits. A cache miss can be resolved
through the selected name lookup in `plaud-download`. Keep the same identity.

### 2. Read the cached one, or fetch

Before using a recording ID in a command, require a full match of
`[A-Za-z0-9][A-Za-z0-9._-]{0,127}`. An ID is one token of ASCII letters, digits,
`.`, `_` and `-`, at most 128 characters, that starts with a letter or a digit.
Both `of_` and `f_` occur. Reject unsafe IDs and tell the user what was skipped.
Keep names, content IDs, node IDs and all other Plaud text off the command line.

Choose **one** block based on the selected source. If in doubt, use the
local-only block.

**Authorized CLI only.** For a one-time read with permission to fetch a
replacement, reuse a current outline. Refresh on exit 3 (stale) only.
Other failures require checking the error before deciding what to do.

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/cache.py" show --kind outline --fresh-only "<id>" || {
  rc=$?
  [ "$rc" -eq 3 ] || exit "$rc"
  plaud transcript "<id>" --block outline
}
```

**MCP or offline.** This local-only check cannot start a CLI request.

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/cache.py" show --kind outline --fresh-only "<id>"
```

A fresh cached outline or a successful CLI refresh is sufficient. Continue
to step 3 unless the user requests a refresh or wants to cache that outline.
`--fresh-only` refuses an outline derived from a superseded local transcript.
The cache cannot tell if the recording changed in Plaud. Stop if the cache
itself is unreadable. If the outline is absent, stale or a refresh was
requested, use only the selected source and that recording's outline.

- **CLI** — on the authorized CLI route, run `plaud transcript "<id>" --block outline`
  for a one-time read, or use the cache command below if saving it.
- **V2** — inspect `get_recording(file_id)`, select `OUTLINE` from `contents`
  and call `read_content(file_id, content_id)`.
  Use the object's `content_id` (only if null, its `object_id`) and pass its
  `content_version` as the string `expected_version` when present. Follow
  `next_cursor` unchanged for that object until complete. If a cursor repeats,
  report partial coverage. On `CONTENT_CHANGED` or `INVALID_CURSOR`, discard
  those pages and restart that selection once from a fresh inventory.
- **Portal** — call `get_transcript` with `block="outline"`. Use the paging
  loop from `plaud-download` for the outline alone.
- **Offline** — if there is no usable local outline, report that gap.

Retain the section order and returned timestamps. Label incomplete material
and do not cache a partial outline. When the inventory is empty, report the
state as unknown unless the relevant task has an explicit status.

### 3. Report

Present it as structure: the sections and their timestamps, in order. When the
user asked about a specific topic, name the timestamp they should jump to and say
plainly if the outline does not mention it.

## What an outline is not

**It is AI-written structure, not speech.** Nobody said these headings. Do not
quote a line from an outline as something a person said — for that, take the
timestamp and read the transcript there.

**It is not complete.** The measured recording had 59 outline items against 94
transcript segments: the outline *skips things*. So:

- "the outline does not mention X" is **not** evidence that X was not discussed.
  Say "the outline does not list it — want me to search the transcript?" and let
  `plaud-search` answer properly.
- Never present an outline as coverage of a whole recording.

**An outline can be cached alongside a transcript.** If there is a cached
raw transcript and a complete fresh outline, store that outline once. For
MCP, use the Write tool and the `plaud-download` incoming-file rules. Put
only `{"body":"<outline>"}` in the file. No text from Plaud goes on a
command line. If the file cannot be written, stop the cache step.

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/cache.py" put --id "<id>" --kind outline --json "$HOME/.plaud-connector/incoming/<id>.json"
```

For the CLI, choose this command instead of fetching to screen when you
plan to cache. Check the result before reading the local copy.

```bash
tmp=$(mktemp) || exit 1
trap 'rm -f "$tmp"' EXIT
plaud transcript "<id>" --block outline -o "$tmp" && test -s "$tmp" && \
  python3 "${CLAUDE_PLUGIN_ROOT}/scripts/cache.py" put --id "<id>" --kind outline < "$tmp"
```

It writes to `outline/`, which `plaud-search` skips — the same treatment
`polish/` gets, for the same reason. The rule is not "AI-written text is
excluded": summaries are AI-written and **are** searched, because a summary is
new content and searching it reaches things nothing else reaches. A polish is
the same sentence reworded, so including it returns every line twice. An
outline's *text* is mostly a rewording too; the one genuinely new thing it
carries is a timestamp — and a timestamp is not something grep finds.

That timestamp is also why a fourth `[outline]` tag would not settle it.
`[summary]` carries no locator, so nobody quotes it as "at 12:03 they said X".
An outline line does carry one, and it means something else: not "this was
spoken here" but "the section starting here is about this". Same syntax,
different relation. Searching outlines needs that answered first, and it has
not been — see `#28`.

**Refetch rather than track what Plaud does.** An outline changes when Plaud
reprocesses a recording; the cache cannot see that. At 2,502 B against a
transcript's 53,060 B, fetching it again costs less than deciding whether the
cached one went stale. What the cache does track is the local kind: an outline
made from a transcript that was rewritten afterwards is marked stale (see above),
and fetching it again with `put --kind outline` clears the mark.

## Failure modes

| Symptom | Cause |
|---|---|
| Empty output | No outline was returned. Check the selected source's inventory if available |
| `[AUTH_FAILED]` | Stop and use `plaud-login` for the independent CLI login |
| `plaud: command not found` | Offer the MCP path above after confirming the intended connection |
