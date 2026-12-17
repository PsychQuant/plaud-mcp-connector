---
name: plaud-proofread
description: |
  Correct ASR mishearings in cached Plaud transcripts using bestasr, so that
  searching for a term finds it even when Plaud heard it wrong. Use when the user
  says a name or technical term is transcribed incorrectly, asks to proofread or
  clean up a transcript, mentions 校對逐字稿 / 專有名詞聽錯 / 人名錯字, or when
  a plaud-search lookup for a term the user is certain was said returns nothing.
  Also triggers in the languages Plaud localises for (its own hreflang list):
  "Namen falsch transkribiert", "nombres mal transcritos", "noms mal transcrits", "固有名詞が誤って文字起こしされている", "nomi trascritti male", "namen verkeerd getranscribeerd", "nomes transcritos incorretamente", "tên bị ghi sai", "ชื่อถอดความผิด", "nama tersalah transkrip", "أسماء مكتوبة خطأ".
argument-hint: "<recording id or name> [--context <doc path>]"
---

# Plaud Proofread

Runs `bestasr`'s proofreading pipeline over a cached transcript and stores the
result **alongside** the original, never on top of it.

## Why this is the ceiling on search

`plaud-search` can only find words that made it into the transcript. If Plaud's ASR
heard "Iverson" as "艾佛森", searching `Iverson` returns nothing — and the answer
"that was never discussed" is wrong. No amount of fixing the search fixes this;
the fault is upstream in the text.

## Requirements — checked, not assumed

```bash
ls "$HOME/.claude/plugins/cache/bestasr" >/dev/null 2>&1
```

`bestasr` is **optional**. If it is missing, say so and stop — do not attempt a
hand-rolled substitute:

```
plaud-proofread needs the bestasr plugin, which supplies the proofreading
pipeline (context-ingest → srt-proofread). Install it, or skip proofreading —
plaud-search still works on the raw transcripts, it just cannot find words the
ASR misheard.
```

## Steps

### 1. Build a term list from domain documents

Mishearings cluster on names and jargon, which is exactly what a domain document
contains. Point `bestasr:context-ingest` at whatever the recording is about —
slides, a paper, a roster, meeting notes:

```
/bestasr:context-ingest <path to the domain document>
```

It produces a `context.json` of terms, names and phrases.

**Without a context document there is nothing to correct against**, and the
proofreader is reduced to guessing. If the user has no such document, say that
proofreading will be weak and let them decide whether to continue.

### 2. Proofread against that term list

Before using a recording ID in a command, require a full match of
`[A-Za-z0-9][A-Za-z0-9._-]{0,127}`. An ID is one token of ASCII letters, digits,
`.`, `_` and `-`, at most 128 characters, that starts with a letter or a digit.
Both `of_` and `f_` occur. Reject unsafe IDs and tell the user what was skipped.
Keep names, content IDs, node IDs and all other Plaud text off the command line.

If the user gave a name, use the local `cache.py find` lookup in `plaud-download`.
Ask which recording they mean if several match. A cache miss calls for a separate
download request. Proofreading does not start a login or access the cloud.

```bash
tmp=$(mktemp) && python3 "${CLAUDE_PLUGIN_ROOT}/scripts/cache.py" show "<id>" > "$tmp" && echo "$tmp"
```

`mktemp` and not a fixed `/tmp` path: a name that contains the id is predictable, and
another process could be waiting at it. The command prints the path it made. A shell
variable does not last from one command to the next, so use that printed path wherever
this skill says `<transcript file>`, and delete the file when step 3 is done: it holds a
whole third-party transcript.

Then run `/bestasr:srt-proofread` on `<transcript file>` with the `context.json` from step 1.
Its discipline matters here and should not be relaxed: **timestamps are never
altered**, and a word is only changed when the context file supports it.

### 3. Store beside the original — never over it

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/cache.py" put --id "<id>" --kind proofread < "$proofread_file"
```

`$proofread_file` is the corrected file `/bestasr:srt-proofread` wrote in step 2. `put` stores
it with Unicode in one form and one trailing newline, so it is not a byte copy, and it
refuses a recording that has no cached transcript.

The raw transcript is what was actually captured; the proofread copy is a derived
artefact built from a term list that may itself be wrong. Overwriting the original
throws away the only record of what the ASR really produced, and there is no way
back. Both are searched — `plaud-search` recurses into `proofread/`.

The proofread copy is made from the transcript as it is cached when you proofread. If
that transcript is rewritten later (a recording downloaded again), the cache marks the
copy stale: `cache.py status` counts it and a search hit from it is tagged
`[corrected, stale]`. The copy is kept, because it is the one file here that took work
to make; proofreading again and storing it with the command above clears the mark.

### 4. Confirm the correction landed

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/cache.py" search -- '<the term that was missing>'
```

The `--` makes a pattern that starts with a dash a pattern and not an option. The pattern goes in single quotes, and a `'` in the pattern becomes `.`, which matches any character there (inside `[...]` it is a literal dot instead, so a pattern with a quote in a bracket expression needs rewording).

Hits from the proofread copy print with a `[corrected]` tag. That tag is the point:
a corrected line is **not** a verbatim quote, and anything citing it should say so.

## Honest limits

- **Proofreading can introduce errors.** `srt-proofread` only changes what the
  context file supports, so a wrong term list produces wrong corrections —
  systematically, and in the direction of looking more authoritative.
- **Quality is not measurable here.** With no ground-truth transcript there is no
  accuracy figure. The user will notice "I can find it now"; nobody can state a
  number. Do not imply one.
- **Cost scales with library size.** This is a full extra pass over each
  transcript. Proofread the recordings that matter, not everything.
- **Corrected text is not testimony.** When quoting for anything that matters —
  minutes, a citation, a record of who said what — quote the original and note
  the correction separately.
