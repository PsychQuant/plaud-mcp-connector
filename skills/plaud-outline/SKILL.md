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

## Prerequisites

```bash
command -v plaud >/dev/null || {
  echo "The official CLI gets the outline in one call, off the model context."
  echo "  npm install -g @plaud-ai/cli && plaud login"
}
```

Without the CLI, the MCP path works: `get_transcript` with `block="outline"`,
same cursor loop as any other block. It costs model context, but an outline is
small enough that this is tolerable — unlike a full transcript.

## Steps

### 1. Find the recording

If the user gave a name rather than an id, resolve it against the local cache —
that matches on what was *said*, not just on the filename:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/cache.py" search -- '<distinctive words>'
```

The `--` makes a pattern that starts with a dash a pattern and not an option. The pattern goes in single quotes, and a `'` in the pattern becomes `.`, which matches any character there (inside `[...]` it is a literal dot instead, so a pattern with a quote in a bracket expression needs rewording).

Falling back to `plaud search` matches names only, across the newest 500.

### 2. Read the cached one, or fetch

Check the id before it goes into a command: an id is one token of ASCII letters, digits,
`.`, `_` and `-`, at most 128 characters, that starts with a letter or a digit. The ids
seen so far are `of_` or `f_` followed by hexadecimal characters; the prefix is not what
is checked. Anything else (a space, a quote, a slash, a dollar sign, a leading `-`), do
not put it in a command; tell the user which recording was skipped and why.

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/cache.py" show --kind outline --fresh-only "<id>" 2>/dev/null \
  || plaud transcript "<id>" --block outline
```

Cache first. That is the whole cost saving this skill was missing — fetching
every time is what `#28` was filed about, and a cache that is written but never
read does not fix it.

Refetch when the user asks for the current version, or when the recording was
reprocessed. The cache knows one reason by itself: if the transcript was rewritten
after the outline was cached, the outline was made from text that is gone.
`--fresh-only` makes `show` print nothing and exit 3 in that case (it says why on
stderr, which the command above discards), so the command falls through to fetching.
Without the flag `show` prints the old outline with a warning on stderr and exits 0,
and `cache.py status` counts it as stale. It cannot know that Plaud reprocessed a
recording on its side; for that, fetching again is the check: at 2,502 B against a
transcript's 53,060 B, it costs less than deciding whether the cached copy went stale.

Either way it is small. Reading it into the conversation is fine — that is the
point of this skill. A full transcript is not, and `plaud-download` exists so you
never have to.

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

**It is cached, and it is not searched.** Cache it after fetching so the next
run does not pay for it again:

```bash
tmp=$(mktemp)
plaud transcript "<id>" --block outline -o "$tmp" 2>/dev/null && \
  python3 "${CLAUDE_PLUGIN_ROOT}/scripts/cache.py" put --id "<id>" --kind outline < "$tmp"
rm -f "$tmp"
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
| Empty output | The recording has no outline yet. `plaud file <id>` shows what it does have |
| `[AUTH_FAILED]` | The CLI holds its own token, separate from the MCP's. `plaud login` |
| `plaud: command not found` | Use the MCP path above — `get_transcript` with `block="outline"` |
