---
name: plaud-search
description: |
  Search the FULL TEXT of your Plaud transcripts — the actual words spoken, not
  just recording names. Use whenever the user asks which recording mentioned a
  topic, person, decision or number: "哪次會議談到 X", "which meeting did we
  discuss the budget", "找出提到 Kubernetes 的錄音", "search my transcripts for
  X", "Plaud 全文搜尋". Runs on the transcripts `plaud-download` has already put in
  the local cache, so it matches what was said rather than what a file is
  called, and it needs no network. For an explicit cloud search, Plaud's V2
  search_recordings can offer candidates within its authorized index.
  Also triggers in the languages Plaud localises for (its own hreflang list):
  "welche Besprechung ging es ums Budget", "¿en qué reunión hablamos del presupuesto?", "quelle réunion parlait du budget", "どの録音で予算の話をしたか", "quale riunione parlava del budget", "welke opname ging over het budget", "qual gravação falou sobre o orçamento", "cuộc họp nào nói về ngân sách", "การประชุมไหนพูดถึงงบประมาณ", "mesyuarat mana yang bincang bajet", "أي اجتماع تحدث عن الميزانية".
argument-hint: "<search terms>"
---

# Plaud Search — search what was actually said

Search the local cache built by `plaud-download` by default, with no network
or quota use. Only an explicit request for cloud results takes the online
route in step 2.

## Steps

### 1. Search

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/cache.py" search -- '<pattern>'
```

`<pattern>` is a regular expression, case-insensitive by default. Useful forms:

```bash
# any of several terms
... search -- 'budget|預算|經費'

# a phrase, tolerant of spacing
... search -- 'action *item'

# case-sensitive (acronyms, product names)
... search --case-sensitive -- 'MCP'

# more context lines per recording (default 5)
... search --max-lines 15 -- 'onboarding'
```

Results are grouped per recording, newest first, each with the recording name,
id, date and the matching lines. Every run — hit or miss — also prints what it
searched: how many recordings, and which months they fall in.

```
searched 412 cached recordings, covering 2025-03 → 2025-11 (301), 2026-09 → 2026-10 (111), 3 incomplete
(months not listed have nothing downloaded — the cache holds only what has been downloaded, not necessarily everything in Plaud)
```

**Quote that line in your answer, every time.** The cache holds only what the user
chose to download, so a search result describes that part and nothing else. The
months are listed one piece at a time on purpose: 2025-11 and 2026-09 above are not
connected, and nothing in between was searched. The `--` makes a pattern that starts with a dash a pattern and not an option. The pattern goes in single quotes, and a `'` in the pattern becomes `.`, which matches any character there (inside `[...]` it is a literal dot instead, so a pattern with a quote in a bracket expression needs rewording).

### 2. Read the surrounding context

A grep hit is a pointer, not an answer. To see what was actually being discussed,
print the cached transcript and read around the hit.

Before using a recording ID in a command, require a full match of
`[A-Za-z0-9][A-Za-z0-9._-]{0,127}`. An ID is one token of ASCII letters, digits,
`.`, `_` and `-`, at most 128 characters, that starts with a letter or a digit.
Both `of_` and `f_` occur. Reject unsafe IDs and tell the user what was skipped.
Keep names, content IDs, node IDs and all other Plaud text off the command line.

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/cache.py" show "<id>"
```

For a summary, first use `cache.py show --kind summary --fresh-only` with the
checked ID. Keep ordinary searches offline. Only if the user requests cloud
content, verify the intended account and recording and choose the active
route described by `plaud-download`.

- For a V2 summary use `get_recording(file_id)`, select the correct `SUMMARY`
  from `contents` and call `read_content(file_id, content_id)`.
  Use the object's `content_id` (only if null, its `object_id`) and pass its
  `content_version` as the string `expected_version` when present. Follow
  `next_cursor` unchanged for that object until complete. If a cursor repeats,
  report partial coverage. On `CONTENT_CHANGED` or `INVALID_CURSOR`, discard
  those pages and restart that selection once from a fresh inventory.
- On Portal use `get_note` for the recording. When paging one note, keep
  its zero-based `note_index` fixed and follow the returned cursor.
- For a cloud content search, use V2 `search_recordings` if available.
  Verify candidate snippets against source content before quoting. Report
  index or coverage limitations separately from the local search. A Portal
  title search cannot answer a content search.

Follow only an explicit account-version or retirement redirect naming a
visible replacement on the same authorization. Stop on a generic
`PERMISSION_DENIED` or revocation. For `AUTH_REQUIRED` or `[AUTH_FAILED]`,
use `plaud-login` for the affected connection. Never switch accounts or tools
to bypass a failure.

### 3. Answer with citations

Quote the transcript lines you relied on and name the recording and date. If the
transcript is ambiguous, say so rather than smoothing it over — ASR output
contains mishearings, and a confident paraphrase of a misheard line is worse than
a hedged quote.

## When a hit is marked `⚠ partially indexed`

A recording can be cached without being cached *completely* — the fetch loop hit
its page cap or was interrupted. Those hits carry:

```
⚠ partially indexed — more transcript may exist; download this recording again
```

Treat the result as a floor, not a total. Say the recording is only partly
indexed and suggest downloading it again with `plaud-download` before drawing
conclusions from it.
This is not the same as "(unnamed)", which means the manifest lost the entry —
different cause, different fix.

## When there are no matches

Empty results are ambiguous. **Never answer with a bare "no match"** — always say
what was searched, using the `searched …` line, and what that does not cover.
Then distinguish:

- **Cache is empty** → `cache.py` says so; ask the user which range to download
  with `plaud-download`.
- **Cache does not cover the period** → check each month the user is asking about
  against the pieces in the `covering …` list. A month that is not listed was never
  downloaded, even when it falls between two listed ones. Say this explicitly instead
  of reporting "not found", and offer to download that period.
- **A recording in the period has no transcript at Plaud** → check
  `skipped N — no transcript` in the download report. For a skipped recording
  with no cache entry, the `searched …` line does not count it, even in a
  listed month. While the transcript remains unavailable, another download
  will skip it again. For an explicit status request on an authorized V2
  connection, use `get_recording_status` and check the relevant object's
  `processing_state`. With unknown status we cannot say whether transcription
  was never requested, is in progress or failed. If the user wants to request
  it in Plaud and the app offers it, choose 產生 / Generate and then
  立即產生 / Generate now. Mention quota use and the local transcription option
  from `plaud-download`.
- **Genuinely absent** → only after the three above and checking the
  `incomplete:` count from `cache.py status`. Limit the conclusion to
  the transcripts that were searched. A missing match cannot establish
  that the words were never spoken. Try a shorter phrase or likely ASR variants.

Never report "no such recording" when the real cause is that it was never
downloaded.

## Scope limit — be honest about it

The local command searches **cached** transcripts only. Coverage equals what the user has
downloaded with `plaud-download`, which is not kept up to date. Before answering a
question that depends on completeness ("did we *ever* discuss X?"), check
`cache.py status` and state the months it covers alongside the answer.

## Some hits are not what was said

Results carry a source label when the matched line did not come from the
transcript:

| Tag | Where it came from | How to use it |
|---|---|---|
| _(none)_ | The transcript — what was actually said | Quote it |
| `[corrected]` | A proofread copy (`plaud-proofread`) | Quote as corrected text, not as verbatim speech |
| `[summary]` | An AI-written summary | **Nobody said these words.** Open the transcript for the actual wording |
| `[corrected, stale]` / `[summary, stale]` | The same, but made from a transcript that was rewritten after it was stored | Do not quote it as current. Say it may not match the transcript, and offer to proofread or fetch the summary again |

The labels exist because the reader cannot tell by looking. A summary reads like
clean prose precisely because it was written rather than spoken, which makes it
the easiest thing on the page to misquote as a direct quotation.

When a search only matches summaries and never the transcripts, say so — it
usually means the phrasing the user remembers is the summariser's, not the
speaker's, and the transcript wording is different.
