#!/usr/bin/env python3
"""Local transcript cache for plaud-mcp-connector.

The official Plaud MCP matches `query` against recording NAMES only, over the
newest 500 recordings. This cache lands transcript BODIES on disk so they can be
searched in full, with no embedding service and no extra dependencies.

Subcommands
    status            what is already cached (so a download can skip whole recordings)
    put               write one recording's transcript (body on stdin)
    search <pattern>  full-text search across cached transcripts
    show <id>         print one cached transcript, or one derived file with --kind
                      (--fresh-only: exit 3 instead if it is out of date)
    find              resolve a recording by NAME (not full text) -> id, date, state

Cache lives in $PLAUD_CACHE_DIR, default ~/.plaud-connector/cache.

## The line format a producer must write (#40)

`put` takes whatever is on stdin. It does not parse, validate, or normalise a
single line — deliberately, so any source can land content here. That makes
this the only place a producer is told what the shape has to be, and
`tests/test_cache_line_format.py` the only place it is enforced.

For `--kind transcript` and `--kind polish`, one segment per line. The ranged
form carries a real end time; the point form does not, and `to_srt` has to infer
one from where the next segment starts, which leaves the last segment with a
guess. Both are accepted; a producer that has end times should keep them.

Written as a grammar rather than as examples, because prose about field widths
turned out to be readable three incompatible ways at once (#50, twice).

**This grammar is what a producer MUST WRITE, not what the parser tolerates.**
The two differ on purpose: `to_srt` is lenient where strictness would cost
somebody's words. Without that sentence, a reader diffing this against
`SEGMENT` reads every mismatch as the defect #50 was.

    stamp   := ( HH ":" MM ":" SS | TOTALMIN ":" SS ) frac?    [1:02:03.500]
    HH      := 1-2 digits, literal hours
    TOTALMIN:= 1-4 digits, TOTAL minutes not minutes-within-an-hour  [446:12]
    MM, SS  := exactly 2 digits, 00-59
    frac    := ( "." | "," ) 1-3 digits
    line    := "[" stamp ( " - " stamp )? "]" ( speaker ":" )? text
    speaker := optional, 1-60 chars, no colon or bracket

The tolerances are enumerated in `TOLERATED` / `NOT_TOLERATED` in
`tests/test_cache_line_format.py`, not here: a prose list drifts from the parser
the way this paragraph's ancestors did, and a table the suite runs cannot.

Three things the grammar says and earlier prose did not. The bound is on
**magnitude, not digit count** — `[9999:99]` has four legal minute digits and
two legal seconds digits and is still malformed. It applies at **both ends of a
range**, and the leading field means different things in the two forms: four
digits of TOTALMIN is seven days, four digits of HH is 416. And a malformed
**end** costs the timing, not the line, while a malformed **start** costs the
line, because without one there is nowhere to put the words.

**An incomplete contract is not a smaller contract, it is a wrong one.** This
was written from short recordings, so `MM` looked like two digits and `to_srt`
was built to match, while the producer had been writing three for as long as
anyone recorded past 99 minutes. The parser was correct by these words and
silently dropped four fifths of a 7.4-hour transcript — 281 segments in, 57 cues
out — with continuous timecodes and no error (#50). A shape not written here is
that bug again, not a small omission.

**Closed on purpose**, and closed against measurement: both forms are ones a
shipped producer emits, measured 2026-08-09 (then the MCP path wrote the point
form and the CLI the ranged one; since #67 both write the ranged form, except for a
segment that comes back with no `end_time`, and the point form is also what copies
cached before that still hold). A third goes here only once something real emits it, never
because it seems reasonable (#40). Shapes the parser accepts but nothing has
been measured emitting are pinned separately, in `BOUND_PINS` in the contract
test.

`--kind outline` and `--kind summary` are **not covered**. Their line shapes
have not been measured, and writing down an unmeasured shape as if it were
known is the mistake #36 was about.
"""
import argparse
import contextlib
import json
import os
import pathlib
import re
import secrets
import subprocess
import sys
import unicodedata
from datetime import datetime, timezone

try:
    import fcntl
except ImportError:      # no flock on this platform (Windows): see `_manifest_lock`
    fcntl = None

CACHE_DIR = pathlib.Path(
    os.environ.get("PLAUD_CACHE_DIR", pathlib.Path.home() / ".plaud-connector" / "cache")
)
MANIFEST = CACHE_DIR / "manifest.json"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _load_manifest() -> dict:
    if MANIFEST.exists():
        try:
            return _without_legacy_keys(json.loads(MANIFEST.read_text()))
        except json.JSONDecodeError:
            print(f"warn: {MANIFEST} is corrupt — starting a fresh manifest", file=sys.stderr)
    return {"version": "1", "recordings": {}}


LEGACY_TOP_KEY, LEGACY_RECORD_KEY = "full_sweep_at", "single_fetch"   # legacy manifest keys, 0.11


def _without_legacy_keys(man: dict) -> dict:
    """What 0.11 wrote and nothing reads now. A manifest that carries them loads without
    complaint and is not written back with them, so it sheds them the first time it is saved."""
    man.pop(LEGACY_TOP_KEY, None)
    for rec in (man.get("recordings") or {}).values():
        if isinstance(rec, dict):
            rec.pop(LEGACY_RECORD_KEY, None)
    return man


# The two format characters that are part of how text is SPELT: the zero-width joiner holds
# emoji sequences and some scripts together, the non-joiner is orthography in Persian and
# several Indic scripts. Every other format character (tag characters that spell ASCII
# invisibly, zero-width space, word joiner, byte-order mark, soft hyphen, bidi overrides)
# only hides or reorders what a reader or the model sees.
_SPELLING_FORMAT_CHARS = frozenset("\u200c\u200d")


def _clean(text) -> str:
    """Plaud's text reaches a terminal and a YAML header. Control characters, line and
    paragraph separators and every format character except the two that are spelling are
    replaced by a space. The cost is that emoji flags (spelt with tag characters) lose their
    flag; a name that carries a hidden instruction is the worse outcome.

    This is a deny-list by Unicode category, not a full allow-list: invisible characters in
    other categories (variation selectors, filler letters, private use) are not removed, and
    the two joiners kept here can carry hidden bits. It is applied to name, created_at,
    duration and printed lines, not to the transcript body or `last_cursor`."""
    return "".join(
        " " if unicodedata.category(ch) in ("Cc", "Zl", "Zp")
        or (unicodedata.category(ch) == "Cf" and ch not in _SPELLING_FORMAT_CHARS) else ch
        for ch in str(text or ""))


def _save_manifest(data: dict) -> None:
    """Atomic: a crash mid-write must not corrupt the manifest.

    The temporary file has a name of its own for every save. It used to be
    `manifest.json.tmp` for everyone, so of two `put`s saving at the same moment the
    first renamed the file away and the second died with FileNotFoundError, its
    transcript on disk and its record nowhere (#94). Opened with "x", so a name that
    somebody else holds is refused, not shared. A process killed between the write and
    the rename leaves its temporary file behind, and nothing removes it later."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = MANIFEST.with_name(f"{MANIFEST.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
    try:
        with open(tmp, "x") as handle:
            handle.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
        os.replace(tmp, MANIFEST)
    except BaseException:
        # Nothing reads a leftover, and a name per save means nothing overwrites it either.
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise


@contextlib.contextmanager
def _manifest_lock():
    """Held around every read-change-write of the manifest, so two `put`s take turns.

    Renaming a finished file over the manifest keeps a crash from corrupting it and does
    nothing for two writers: both read the same manifest, each adds its record, and the
    one that saves second discards the other's. 24 `put`s at once left as few as 2
    records for 24 transcript files (#94). plaud-download and plaud-to-srt write the same cache, and
    nothing stops them running at the same time.

    The lock is an advisory `flock` on a file beside the manifest. The system lets go of
    it when the process ends, however it ends, so a killed `put` cannot leave the cache
    locked. Readers do not take it: the rename is atomic, so they see the manifest from
    before a save or after it, never half of one.

    Where there is no `flock` (Windows), or the lock file cannot be opened, or the
    filesystem refuses the lock, the write goes ahead without it: that is what every write did before, and a `put` that will
    not write loses a transcript that has already been fetched."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    if fcntl is None:
        yield
        return
    lock = MANIFEST.with_name(f"{MANIFEST.name}.lock")
    # Opening the lock file is inside the refusal too: a directory standing at its name, or
    # a file another user owns, must not turn into a traceback and an uncached transcript.
    try:
        handle = open(lock, "a")
    except OSError as exc:
        _warn_unlocked(lock, exc)
        yield
        return
    with handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX)
        except OSError as exc:
            _warn_unlocked(lock, exc)
        yield


def _warn_unlocked(lock: pathlib.Path, exc: OSError) -> None:
    print(f"warning: could not lock {lock} ({exc.strerror or exc}) — writing "
          f"without it; two downloads at the same time can lose a manifest record",
          file=sys.stderr)


def _safe_id(rec_id: str) -> str:
    """Recording ids come from the API; never let one escape the cache dir."""
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", rec_id or ""):
        sys.exit(f"error: refusing unsafe recording id: {rec_id!r}")
    return rec_id


def _is_cursor_exhausted(raw) -> bool:
    """Is this `next_cursor` value the API's way of saying 'no more pages'?

    This exists because `complete` would otherwise rest entirely on a judgement
    the indexing skill makes at runtime — "does this cursor look empty?" — which
    no test can reach. Putting the rule here makes it a testable function with
    one definition, so a caller claiming `--complete true` can be checked rather
    than believed.

    Treated as exhausted: None, "", whitespace, and the literal strings "null" /
    "none" / "undefined" (JSON serialisers and string coercion produce these).
    Anything else is a real cursor, however odd it looks — "0" and "false" are
    valid opaque cursors and must NOT be read as terminators.
    """
    if raw is None:
        return True
    text = str(raw).strip()
    return text == "" or text.lower() in {"null", "none", "undefined"}


def normalize_pattern(pattern: str) -> str:
    """Make a search pattern reach text in either Unicode normal form.

    `café` has two canonically-equivalent encodings — NFC (`U+00E9`) and NFD
    (`U+0065 U+0301`). grep and ripgrep both compare bytes, so one form silently
    fails to find the other and the answer is "no match" on a transcript that
    plainly contains the word.

    The fix lives here, at the query end, rather than in a migration: a cache
    written before this existed is a mixed bag, and rewriting it would also shift
    every `chars` count in the manifest — a second problem introduced to solve
    the first. Expanding the query reaches old and new entries alike.

    Normalization only affects precomposed/decomposed characters, never ASCII, so
    the caller's regex metacharacters survive untouched. When both forms are
    identical (any pure-ASCII pattern, and CJK, which does not decompose here) the
    pattern is returned as-is — wrapping it would alter a user's regex for nothing.
    """
    nfc = unicodedata.normalize("NFC", pattern)
    nfd = unicodedata.normalize("NFD", pattern)
    if nfc == nfd:
        return pattern
    # Plain `(a|b)` rather than a non-capturing group: BSD grep -E has no `(?:`.
    return f"({nfc}|{nfd})"


def _is_complete(rec: dict) -> bool:
    """A record with no `complete` key was written before paging existed, so its
    transcript may stop at the first page. Absent means incomplete — the opposite
    default to `cmd_put`, where absence means an old caller we still trust."""
    return rec.get("complete", False) is True


def cmd_status(args) -> None:
    man = _load_manifest()
    recs = man["recordings"]
    incomplete = [k for k, v in recs.items() if not _is_complete(v)]
    if args.ids_only:
        # Only fully-fetched ids count as "already cached". Anything partial is
        # omitted so the indexer's diff picks it back up — that is the whole
        # re-fetch mechanism, no --rebuild flag needed.
        print("\n".join(sorted(k for k, v in recs.items() if _is_complete(v))))
        return
    print(f"cache dir : {CACHE_DIR}")
    print(f"cached    : {len(recs)} recordings")
    if incomplete:
        print(f"incomplete: {len(incomplete)} (a download that covers them fetches them again)")
    if recs:
        if any(r.get("created_at") for r in recs.values()):
            print(f"months    : {_month_pieces(recs)}")
        total = sum(r.get("chars", 0) for r in recs.values())
        print(f"transcript: {total:,} characters indexed")
        summarised = sum(1 for r in recs.values() if r.get("has_summary"))
        if summarised:
            print(f"summaries : {summarised} of {len(recs)} recordings")
        polished = sum(1 for r in recs.values() if r.get("has_polish"))
        if polished:
            print(f"polished  : {polished} of {len(recs)} recordings (subtitles only)")
        stale: dict = {}
        for r in recs.values():
            for kind in _stale_set(r):
                stale[kind] = stale.get(kind, 0) + 1
        if stale:
            detail = ", ".join(f"{kind} {n}" for kind, n in sorted(stale.items()))
            print(f"stale     : {detail} — made from a transcript that has been rewritten since")
        start_only = sorted(k for k in recs if _is_start_only(k))
        if start_only:
            named = ", ".join(start_only[:_START_ONLY_NAMED])
            if len(start_only) > _START_ONLY_NAMED:
                named += f" and {len(start_only) - _START_ONLY_NAMED} more"
            print(f"start-only: {len(start_only)} ({named}: no end times, so each subtitle "
                  f"runs until the next starts; fetch_one.py --id <id> --force rewrites one)")


# What a `put --json` file may hold, and the type each field must have. The point of the
# file is that text from Plaud never sits on a shell command line: the model writes it with
# a file tool and the command line carries a path.
PUT_JSON_FIELDS = {"name": str, "created_at": str, "duration": (str, int), "complete": bool,
                   "pages": int, "last_cursor": (str, type(None)), "body": str}
PUT_JSON_DIR = "incoming"


def _read_put_json(path: str, rec_id: str, kind: str) -> dict:
    # Only a file named for THIS recording, in a folder named for the purpose. Without that
    # `--json` would read and then delete any JSON file the caller can name, and a wrong
    # file name would store one recording's text under another's id.
    expected = CACHE_DIR.parent / PUT_JSON_DIR / f"{rec_id}.json"
    # `realpath` on BOTH sides: it resolves `link/..` the way the kernel does, where `abspath`
    # collapses it by text and so approved a path that opened some other folder's file. The file
    # and its folder must also not themselves be links. From here on only `expected`, which this
    # function derived, is read and later removed; the string the caller typed is never opened.
    if (os.path.realpath(path) != os.path.realpath(expected) or os.path.islink(expected)
            or os.path.islink(expected.parent)):
        sys.exit(f"error: --json must be exactly {expected} and neither it nor its folder may be "
                 f"a symbolic link (got {path})")
    path = str(expected)
    try:
        data = json.loads(expected.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        sys.exit(f"error: --json {path}: {exc}")
    if not isinstance(data, dict):
        sys.exit(f"error: --json {path}: expected a JSON object")
    unknown = sorted(set(data) - set(PUT_JSON_FIELDS))
    if unknown:
        sys.exit(f"error: --json {path}: unknown field(s) {', '.join(map(repr, unknown))}; "
                 f"allowed: {', '.join(PUT_JSON_FIELDS)}")
    for key, value in data.items():
        wanted = PUT_JSON_FIELDS[key]
        if not isinstance(value, wanted) or (isinstance(value, bool) and bool not in
                                             (wanted if isinstance(wanted, tuple) else (wanted,))):
            sys.exit(f"error: --json {path}: field {key!r} has the wrong type")
        if isinstance(value, str):
            try:
                value.encode("utf-8")   # a lone surrogate would fail AFTER the file was opened
            except UnicodeEncodeError:
                sys.exit(f"error: --json {path}: field {key!r} is not valid text (a lone surrogate)")
    if "body" not in data:
        sys.exit(f"error: --json {path}: no `body`")
    if kind == "transcript":
        missing = [k for k in ("complete", "last_cursor") if k not in data]
        if missing:
            sys.exit(f"error: --json {path}: a transcript must say {' and '.join(missing)}, "
                     f"so that completeness is checked rather than assumed (`last_cursor` may be null)")
    return data


def cmd_put(args) -> None:
    json_path = getattr(args, "json", None)
    if not json_path:
        _put_record(args, sys.stdin.read())
        return
    rec = _safe_id(args.id)
    data = _read_put_json(json_path, rec, str(getattr(args, "kind", "transcript") or "transcript"))
    json_path = str(CACHE_DIR.parent / PUT_JSON_DIR / f"{rec}.json")
    body = data.pop("body")
    for key, value in data.items():
        setattr(args, key, ("true" if value else "false") if key == "complete" else
                str(value) if key == "duration" else value)
    _put_record(args, body)
    # The file held third-party speech in the clear; once it is in the cache it has no
    # reason to stay anywhere else. A put that failed exits above and keeps it for a retry.
    try:
        pathlib.Path(json_path).unlink()
    except OSError as exc:
        print(f"warning: could not remove {json_path}: {exc}", file=sys.stderr)


# Files written FOR a transcript, describing it: kind -> (folder, manifest flag). Rewriting
# the transcript leaves them on disk, so the manifest has to keep describing them and say
# when the text they were made from is gone (#70).
#
# `proofread` is the one that took model work to produce. It used to be written by a plain
# copy (plaud-proofread), outside `put`, so nothing could clear a stale mark on it; it goes
# through `put --kind proofread` now, and a copy written the old way is still recognised
# because the disk decides (below).
DERIVED = {
    "summary": ("summaries", "has_summary"),
    "polish": ("polish", "has_polish"),
    "outline": ("outline", "has_outline"),
    "proofread": ("proofread", "has_proofread"),
}


def _derived_on_disk(rec_id: str) -> list:
    """Which derived kinds have a file for this recording. The disk decides, not the
    manifest: `fetch_one` removes an old polish before it rewrites the transcript, and a
    flag carried over for a file that is gone would make the manifest say what is not so."""
    return [k for k, (folder, _flag) in DERIVED.items()
            if (CACHE_DIR / folder / f"{rec_id}.md").is_file()]


def _stored_body(rec_id: str):
    """The transcript text on disk without its front matter, or None when there is no
    usable file. A file that does not decode is "no usable file": it is exactly the one a
    refresh has to be able to repair, and `put` used to overwrite it without looking."""
    try:
        text = (CACHE_DIR / f"{rec_id}.md").read_text()
    except (OSError, ValueError):
        return None
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end != -1:
            text = text[end + 5:]
    return text.rstrip("\n")


_LEADING_STAMP = re.compile(r"^\s*\[[^\]]*\]\s*")
_START_ONLY_NAMED = 5

# A line that `to_srt` reads as a cue, and whether its bracket holds a range. This
# must agree with `to_srt.SEGMENT`, or the count below names files the parser reads
# differently: `[Music]` is not a stamp, and `[00:00:01.000-00:00:02.000]` with no
# spaces is a range there. `_STAMP` is `to_srt._STAMP` character for character (a
# test compares them and runs both on the same lines); the shape around it is
# `SEGMENT`'s up to the closing bracket, plus the one non-space character its text
# group needs. It is copied rather than imported because `to_srt` loads two more
# modules at import time and `status` has no other use for it.
_STAMP = r"(?:\d{1,2}:[0-5]\d:[0-5]\d|\d{1,4}:[0-5]\d)(?:[.,]\d{1,3})?"
_CUE_BRACKET = re.compile(rf"^\[\s*(?:{_STAMP})\s*(?:(?P<range>-)[^\]]*)?\]\s*\S")


def _is_start_only(rec_id: str) -> bool:
    """Whether the cached transcript carries no end time at all (#91).

    The MCP path wrote `[HH:MM:SS.fff] Speaker N: …` before #67, and the manifest does
    not say which path wrote a copy, but the lines do: a copy that has cue lines and no
    range in any of them is start-only. One range is enough to say no, because the MCP
    path still writes a point stamp for a segment Plaud returns without an end. A file
    that is missing or does not decode is not counted here."""
    body = _stored_body(rec_id)
    if body is None:
        return False
    stamped = False
    for line in body.split("\n"):
        m = _CUE_BRACKET.match(line)
        if m:
            if m.group("range"):
                return False
            stamped = True
    return stamped


def _speech(text: str) -> list:
    """The transcript reduced to what was said: line by line, without the leading bracket
    stamp, whitespace collapsed (a CR counts as whitespace), Unicode in one form. A rewrite that only changes how the
    times are written (a point stamp became a range, seconds became milliseconds, CRLF
    became LF) did not change what was said, and marking every derived file stale for it
    cries wolf on a mark that then stays on (verify round 1 of #70)."""
    out = []
    for line in unicodedata.normalize("NFC", text).split("\n"):
        line = " ".join(_LEADING_STAMP.sub("", line).split())
        if line:
            out.append(line)
    return out


def _affected_kinds(previous, body: str, was_complete) -> set:
    """Which derived kinds a rewrite from `previous` to `body` leaves out of date."""
    if previous is None:
        return set(DERIVED)
    before, after = _speech(previous), _speech(body)
    if before == after:
        return set()
    if was_complete is False and after[:len(before)] == before:
        # A fetch that stopped early has been completed. What Plaud made for the whole
        # recording (summary, outline, polish) is not older than the text for that; a
        # copy proofread from the short text is.
        return {"proofread"}
    return set(DERIVED)


def _stale_set(rec: dict) -> set:
    """The derived kinds a record says are out of date. Tolerant of a hand-edited manifest."""
    raw = rec.get("stale_derived") if isinstance(rec, dict) else None
    return {k for k in raw if isinstance(k, str)} if isinstance(raw, list) else set()


def _put_record(args, raw_body: str) -> None:
    rec_id = _safe_id(args.id)
    # Converge new writes on one normal form so the cache stops accumulating
    # entropy. This does not make normalize_pattern redundant — entries written
    # before this existed are still whatever the API sent.
    body = unicodedata.normalize("NFC", raw_body)
    if not body.strip():
        sys.exit(f"error: empty transcript body for {rec_id} — refusing to cache a blank entry")

    # One writer at a time, from the look at what is on disk to the manifest that
    # describes it (#94). Taken after the refusals above, which touch nothing and must
    # go on creating nothing. The lock is let go when the block is left, by a return,
    # an exit or an exception alike.
    with _manifest_lock():
        _write_record(args, rec_id, body)


def _write_record(args, rec_id: str, body: str) -> None:
    # getattr, not args.complete: callers that build an argparse.Namespace by hand
    # (the test helpers do) never go through parse_args, so argparse defaults are
    # absent on the object. Reading the attribute directly would AttributeError.
    #
    # Absence here means "an older caller that predates paging" → trust it as
    # complete. That is NOT the same as a manifest record with no `complete` key,
    # which means "written before paging existed" → treat as incomplete. Same word,
    # opposite defaults, on purpose.
    # A summary belongs to a recording; it is not a second recording. It goes to
    # summaries/, leaves the transcript alone, and must not move `chars` or
    # `complete` — those describe the transcript and would start meaning nothing
    # if a summary could change them.
    kind = str(getattr(args, "kind", "transcript") or "transcript")
    if kind in DERIVED:
        man = _load_manifest()
        if rec_id not in man["recordings"]:
            sys.exit(f"error: {rec_id} has no cached transcript — refusing to write an "
                     f"orphan {kind} the manifest would never mention. Download it first.")
        subdir, flag = DERIVED[kind]
        d = CACHE_DIR / subdir
        d.mkdir(parents=True, exist_ok=True)
        path = d / f"{rec_id}.md"
        path.write_text(body.rstrip("\n") + "\n")
        rec = man["recordings"][rec_id]
        rec[flag] = True
        rec[f"{kind}_indexed_at"] = _now()
        # Written again, so it is made from the transcript that is cached now.
        still_stale = _stale_set(rec) - {kind}
        if still_stale:
            rec["stale_derived"] = sorted(still_stale)
        else:
            rec.pop("stale_derived", None)
        _save_manifest(man)
        print(f"cached {kind} for {rec_id} ({len(body):,} chars) → {path}")
        return

    claimed = str(getattr(args, "complete", "true")).lower() == "true"
    pages = int(getattr(args, "pages", 1) or 1)
    last_cursor = getattr(args, "last_cursor", None)

    # Verify the completeness claim instead of taking it on faith. If the caller
    # says "done" but hands back a cursor that is still live, the loop stopped
    # early — downgrade rather than error, so the transcript we did fetch is kept
    # and a later download that names it fetches it again.
    complete = claimed
    warning = ""
    if claimed and last_cursor is not None and not _is_cursor_exhausted(last_cursor):
        complete = False
        warning = (
            f"\n⚠ {rec_id}: caller claimed --complete true but --last-cursor "
            f"{last_cursor!r} is not exhausted — recorded as INCOMPLETE. "
            f"The fetch loop stopped early; a later download that names it fetches it again."
        )

    name, created_at = _clean(args.name).strip(), _clean(args.created_at).strip()
    duration = _clean(args.duration).strip()
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    front = [
        "---",
        f"id: {rec_id}",
        f'name: "{name.replace(chr(34), chr(39)).replace(chr(92), chr(47))}"',
        f"created_at: {created_at}",
        f"duration_ms: {duration}",
        f"complete: {'true' if complete else 'false'}",
        f"pages: {pages}",
        f"indexed_at: {_now()}",
        "---",
        "",
    ]
    path = CACHE_DIR / f"{rec_id}.md"
    # Read BEFORE the file is overwritten: whether the text changed decides what is stale.
    # No file on disk means there is nothing to compare with, which is treated as changed.
    previous = _stored_body(rec_id)
    path.write_text("\n".join(front) + body.rstrip("\n") + "\n")

    man = _load_manifest()
    old = man["recordings"].get(rec_id)
    old = old if isinstance(old, dict) else {}
    affected = _affected_kinds(previous, body, old.get("complete"))
    record = {
        "name": name,
        "created_at": created_at,
        "duration_ms": duration,
        "chars": len(body),
        "complete": complete,
        "pages": pages,
        # Kept so an interrupted fetch can resume from where it stopped instead of
        # replaying every page. Without it a recording longer than the page cap can
        # never finish: each run restarts at page 1, hits the cap, and gives up.
        "last_cursor": None if complete else last_cursor,
        "indexed_at": _now(),
    }
    # Derived files stay on disk when a transcript is rewritten (#70), so the record keeps
    # describing the ones that exist, and says which were made from text that is now gone.
    present = _derived_on_disk(rec_id)
    for kind, (_folder, flag) in DERIVED.items():
        if kind in present:
            record[flag] = True
            if old.get(f"{kind}_indexed_at"):
                record[f"{kind}_indexed_at"] = old[f"{kind}_indexed_at"]
    stale = (_stale_set(old) & set(present)) | (set(present) & affected)
    if stale:
        record["stale_derived"] = sorted(stale)
    man["recordings"][rec_id] = record
    _save_manifest(man)
    state = "complete" if complete else "INCOMPLETE"
    print(f"cached {rec_id} ({len(body):,} chars, {pages} page(s), {state}) → {path}{warning}")


def _have_rg() -> bool:
    return subprocess.run(["which", "rg"], capture_output=True).returncode == 0


# Directory name → what a hit found there actually is. Anything else is the
# transcript itself, which needs no label.
HIT_SOURCES = {"proofread": "corrected", "summaries": "summary"}
# The derived kind behind each of those labels, for the staleness mark (#70).
HIT_KIND = {"corrected": "proofread", "summary": "summary"}

# Subdirectories held back from search. `polish/` is the same speech said more
# tidily — including it would return every line twice, once raw and once
# cleaned. That is not extra reach, it is halved signal.
#
# The contrast with `summaries/` is what makes the rule coherent: a summary is
# NEW content, so searching it finds things findable nowhere else. A polish is a
# rewording, so a term that appears only there was never actually said, and
# surfacing it as a hit would misrepresent the recording.
#
# `outline/` sits on the polish side by that same rule. Its TEXT is mostly a
# rewording of what was said; the one genuinely new thing it carries is a
# timestamp — and a timestamp is not something grep finds.
#
# The timestamp is also why a fourth `[outline]` tag would not have been enough.
# `[summary]` carries no locator, so nobody cites it as "at 12:03 they said X".
# An outline line does carry one, and it means something different: not "this
# was spoken here" but "the section starting here is about this". Same syntax,
# different relation. Searching outlines needs that answered first (#28).
SEARCH_EXCLUDED_DIRS = {"polish", "outline"}


def _hit_source(path: pathlib.Path) -> str:
    """What kind of text a hit came from: "corrected", "summary", or "" for the
    transcript. Empty string means "what was actually said" — the only case that
    needs no caveat."""
    for part in path.parts:
        if part in HIT_SOURCES:
            return HIT_SOURCES[part]
    return ""


def _searched(man: dict) -> dict:
    """The recordings a search can actually reach: in the manifest AND with a file that
    search reads (the transcript, its summary or its proofread copy). A manifest entry whose files were cleared
    away is not searched and must not be counted as if it was."""
    return {k: v for k, v in man.items()
            if any((CACHE_DIR / sub / f"{k}.md").is_file() for sub in ("", "summaries", "proofread"))}


_MONTH = re.compile(r"(?a)([0-9]{4})-(0[1-9]|1[0-2])")


def _month_pieces(recs: dict) -> str:
    """Which months have downloads, as separate pieces: `2026-01 (1), 2026-09 → 2026-10 (2)`.
    Months that follow each other are one piece; a month nothing was downloaded for is
    simply not there. Under range download a cache is a few pieces, so a single
    first-to-last span would read as continuous coverage — and a search that never saw
    March would look as if it had. A recording without a usable date is counted at the end
    instead of vanishing. The month is the one in Plaud's own timestamp, which is UTC."""
    counts: dict = {}
    undated = 0
    for r in recs.values():
        m = _MONTH.match(_clean(r.get("created_at", "")))
        if m:
            key = (int(m.group(1)), int(m.group(2)))
            counts[key] = counts.get(key, 0) + 1
        else:
            undated += 1
    pieces: list = []   # [first, last, count], each a (year, month)
    for key in sorted(counts):
        if pieces and key == ((pieces[-1][1][0] + (pieces[-1][1][1] == 12)),
                              1 if pieces[-1][1][1] == 12 else pieces[-1][1][1] + 1):
            pieces[-1][1] = key
            pieces[-1][2] += counts[key]
        else:
            pieces.append([key, key, counts[key]])
    fmt = lambda k: f"{k[0]:04d}-{k[1]:02d}"  # noqa: E731
    parts = [f"{fmt(a)}{'' if a == b else f' → {fmt(b)}'} ({n})" for a, b, n in pieces]
    if undated:
        parts.append(f"{undated} with no usable date")
    return ", ".join(parts) if parts else "dates unknown"


def _scope_lines(man: dict) -> str:
    """What a search covered, so "no match" cannot be read as "never said".

    The cache holds only what the user chose to download. A search over it is a
    search over that part, and a bare "no match" is a wrong answer that looks like a
    correct one. These lines go out on EVERY path — hit or miss — because the miss is
    where the difference matters."""
    reach = _searched(man)
    partial = sum(1 for r in reach.values() if not _is_complete(r))
    extra = f", {partial} incomplete" if partial else ""
    return (f"searched {len(reach)} cached recordings, covering {_month_pieces(reach)}{extra}\n"
            "(months not listed have nothing downloaded; a listed month holds only the "
            "recordings downloaded from it — the cache holds only what has been downloaded, "
            "not necessarily everything in Plaud)")


def cmd_search(args) -> None:
    if not CACHE_DIR.exists() or not any(CACHE_DIR.rglob("*.md")):
        sys.exit("error: cache is empty — run the plaud-download skill first")

    man = _load_manifest()["recordings"]

    if _have_rg():
        cmd = ["rg", "--line-number", "--no-heading", "--color=never"]
        if not args.case_sensitive:
            cmd.append("--ignore-case")
        cmd += ["--", normalize_pattern(args.pattern), str(CACHE_DIR)]
    else:
        # grep -r is POSIX-ubiquitous; ripgrep is only a speed upgrade here.
        # -E is REQUIRED, not cosmetic: BSD grep (macOS) defaults to basic regex,
        # where `|` is a LITERAL character. Without it, `search "預算|budget"`
        # silently reports no match on a transcript containing both — a wrong
        # answer that looks like a correct one. -E gives ERE, matching ripgrep's
        # alternation semantics so results don't depend on which binary is present.
        cmd = ["grep", "-rnE"]
        if not args.case_sensitive:
            cmd.append("-i")
        cmd += ["--include=*.md", "--", normalize_pattern(args.pattern), str(CACHE_DIR)]

    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode not in (0, 1):
        sys.exit(f"error: search failed: {proc.stderr.strip()}")

    hits: dict = {}
    for line in proc.stdout.splitlines():
        parts = line.split(":", 2)
        if len(parts) < 3:
            continue
        path = pathlib.Path(parts[0])
        rec_id = path.stem
        if rec_id == "manifest":
            continue
        if SEARCH_EXCLUDED_DIRS & set(path.parts):
            continue
        # Which file a hit came from changes what it means. proofread/ holds
        # corrected text and summaries/ holds AI-written prose; neither is what
        # anybody actually said. Marking the difference keeps a caller from
        # quoting either as verbatim speech — and the reader cannot tell by
        # looking, which is exactly why the label has to be on the line.
        #
        # An enum rather than a second boolean: the sources are mutually
        # exclusive, and two booleans would admit a state ("corrected AND
        # summary") that no file can be in.
        source = _hit_source(path)
        # A derived file made from a transcript that was later rewritten says so on the
        # hit line, because the hit would otherwise read as current (#70).
        stale = bool(source) and HIT_KIND[source] in _stale_set(man.get(rec_id, {}))
        hits.setdefault(rec_id, []).append((parts[2].strip(), source, stale))

    if not hits:
        print(f"no match for {args.pattern!r} across {len(_searched(man))} cached recordings")
        print(_scope_lines(man))
        return

    ordered = sorted(
        hits.items(), key=lambda kv: man.get(kv[0], {}).get("created_at", ""), reverse=True
    )
    print(f"{sum(len(v) for v in hits.values())} matches in {len(hits)} recordings")
    print(_scope_lines(man))
    print()
    for rec_id, lines in ordered:
        meta = man.get(rec_id, {})
        print(f"── {_clean(meta.get('name')) or '(unnamed)'}")
        print(f"   id {rec_id}  ·  {_clean(meta.get('created_at') or '?')[:10]}  ·  {len(lines)} hit(s)")
        # Only for records the manifest knows about and marks incomplete. An .md
        # with no manifest entry at all is a different problem (lost manifest, not
        # a half-fetched transcript) and already shows as "(unnamed)" above —
        # labelling it "partially indexed" would point at the wrong cause.
        if rec_id in man and man[rec_id].get("complete") is False:
            print("   ⚠ partially indexed — more transcript may exist; download this recording again")
        for ln, source, stale in lines[: args.max_lines]:
            tag = f" [{source}{', stale' if stale else ''}]" if source else ""
            print(f"   │ {_clean(ln[:200])}{tag}")
        if len(lines) > args.max_lines:
            print(f"   │ … {len(lines) - args.max_lines} more")
        present = {src for _, src, _stale in lines if src}
        if any(stale for _, _src, stale in lines):
            print("   ℹ [stale] marks text made from an earlier version of this transcript — "
                  "it may not match what is cached now")
        if "corrected" in present:
            print("   ℹ [corrected] lines come from a proofread copy — quote them as "
                  "corrected text, not as what was said verbatim")
        if "summary" in present:
            print("   ℹ [summary] lines come from an AI-written summary — nobody said "
                  "these words; open the transcript for the actual wording")
        print()


def _human_duration(raw) -> str:
    """'642000' (ms) -> '10 min'; anything else is shown as it was stored."""
    text = str(raw or "").strip()
    return f"{int(text) // 60000} min" if text.isdigit() else text


def cmd_find(args) -> None:
    """List cached recordings whose NAME contains the query, newest first.

    Names only. `search` is a full-text search in which the name is merely the
    heading above the hits, so a recording whose talk mentions the words becomes
    a "match" for a name it does not have — and a skill that resolves "the
    recording the user named" from it delivers the wrong one (verify R1).

    Exit 3 when nothing matches, the same convention `config.py get` uses for
    "absent", so a caller branches on it instead of parsing prose.
    """
    # NFC on both sides, as `put` does for transcript bodies: `Café` typed as `Cafe`
    # plus a combining accent is the same name and must match.
    nfc = lambda t: unicodedata.normalize("NFC", str(t)).casefold()  # noqa: E731
    needle = nfc((args.name or "").strip())
    if not needle:
        sys.exit("error: find needs a non-empty name — an empty query would match every recording")
    recs = _load_manifest().get("recordings", {})
    hits = sorted(((k, v) for k, v in recs.items() if needle in nfc(v.get("name", ""))),
                  key=lambda kv: str(kv[1].get("created_at", "")), reverse=True)
    if not hits:
        print(f"no cached recording is named like {args.name.strip()!r}", file=sys.stderr)
        sys.exit(3)
    print(f"{len(hits)} cached recording(s) named like {args.name.strip()!r}:")
    for rec_id, rec in hits:
        state = "complete" if _is_complete(rec) else "INCOMPLETE"
        when = _clean(rec.get("created_at", ""))[:10] or "undated"
        print(f"  {rec_id}  ·  {_clean(rec.get('name', ''))}  ·  {when}  ·  "
              f"{_human_duration(rec.get('duration_ms'))}  ·  {state}")


# What to do about a derived file made from a transcript that has been rewritten. Not the
# same for every kind: a proofread copy is made locally and cleared by storing a new one,
# so telling a reader to "fetch it again" would send them to re-download the transcript,
# which rewrites it once more and never reaches the proofreading.
STALE_REMEDY = {
    "proofread": "Proofread it again and store the result with put --kind proofread.",
}
STALE_REMEDY_DEFAULT = "Fetch it again before relying on it."


def _stale_kinds(rec_id: str) -> set:
    """The stale derived kinds recorded for a recording. A read-only caller must not be
    stopped by a manifest it cannot make sense of (`show` never touched the manifest
    before #70): it reports nothing stale, which is what it said before."""
    try:
        return _stale_set(_load_manifest()["recordings"].get(rec_id, {}))
    except (KeyError, TypeError, AttributeError):
        return set()


def cmd_show(args) -> None:
    rec_id = _safe_id(args.id)
    kind = str(getattr(args, "kind", "transcript") or "transcript")
    subdir = DERIVED[kind][0] if kind in DERIVED else None
    path = (CACHE_DIR / subdir / f"{rec_id}.md") if subdir else (CACHE_DIR / f"{rec_id}.md")
    if not path.exists():
        sys.exit(f"error: {args.id} has no cached {kind} — run the plaud-download skill")
    # The transcript is never stale: nothing it was made from can be rewritten under it.
    if kind in DERIVED and kind in _stale_kinds(rec_id):
        remedy = STALE_REMEDY.get(kind, STALE_REMEDY_DEFAULT)
        print(f"warning: this {kind} was made from an earlier version of the transcript "
              f"(the transcript has been rewritten since). {remedy}", file=sys.stderr)
        if getattr(args, "fresh_only", False):
            # Printing nothing and exiting 3 is what lets `show ... || <fetch>` do the
            # right thing; a warning on stderr beside a normal exit cannot.
            sys.exit(3)
    sys.stdout.write(path.read_text())


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("status", help="show what is cached")
    p.add_argument("--ids-only", action="store_true", help="print cached ids, one per line")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("put", help="cache one transcript (body on stdin)")
    p.add_argument("--id", required=True)
    p.add_argument("--name", default="")
    p.add_argument("--created-at", default="", dest="created_at")
    p.add_argument("--duration", default="")
    p.add_argument("--complete", choices=["true", "false"], default="true",
                   help="did the fetch loop run to the end of the transcript?")
    p.add_argument("--pages", type=int, default=1,
                   help="how many get_transcript pages were concatenated")
    p.add_argument("--kind", choices=["transcript", "summary", "polish", "outline", "proofread"],
                   default="transcript",
                   help="summary writes to summaries/ and proofread to proofread/ (both "
                        "searchable, labelled); polish and outline write to polish/ and "
                        "outline/ (NOT searchable — a polish is the same speech reworded, an "
                        "outline is AI-written structure whose timestamps are section starts, "
                        "not citations); all four leave the transcript, chars, and "
                        "completeness untouched, and clear their own 'stale' mark")
    p.add_argument("--json", default=None, metavar="FILE",
                   help="take name, created_at, duration, complete, pages, last_cursor and body "
                        "from this JSON file instead of the flags and stdin, then delete it; "
                        "used so text from Plaud is never on a shell command line")
    p.add_argument("--last-cursor", dest="last_cursor", default=None,
                   help="the last next_cursor seen, verbatim, even when it looked empty — "
                        "lets this tool check the --complete claim and resume later")
    p.set_defaults(func=cmd_put)

    p = sub.add_parser("search", help="full-text search cached transcripts")
    p.add_argument("pattern")
    p.add_argument("--case-sensitive", action="store_true")
    p.add_argument("--max-lines", type=int, default=5, help="context lines per recording")
    p.set_defaults(func=cmd_search)

    p = sub.add_parser("find", help="resolve a recording by NAME; exits 3 when none matches")
    p.add_argument("name", help="a case-insensitive substring of the recording's name")
    p.set_defaults(func=cmd_find)

    p = sub.add_parser("show", help="print one cached transcript, summary, polish, outline "
                                   "or proofread copy")
    p.add_argument("id")
    p.add_argument("--kind", choices=["transcript", "summary", "polish", "outline", "proofread"],
                   default="transcript",
                   help="which cached view to print; a cache written but never read "
                        "saves nothing, which is what #28 was about")
    p.add_argument("--fresh-only", action="store_true", dest="fresh_only",
                   help="print nothing and exit 3 when the file was made from a transcript "
                        "that has been rewritten since, so `show ... || <fetch it>` fetches")
    p.set_defaults(func=cmd_show)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
