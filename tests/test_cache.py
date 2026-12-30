#!/usr/bin/env python3
"""Tests for scripts/cache.py (issue #12).

Stdlib-only (unittest), zero third-party dependencies — this is a Claude Code
plugin repo and must not require users to install pytest/ripgrep/etc. to run
its own test suite.

Every test isolates itself into a tmp directory and monkeypatches the
module-level cache.CACHE_DIR / cache.MANIFEST before touching anything. The
real cache at ~/.plaud-connector is never read or written. See the
"Testability note" in the issue #12 analysis: CACHE_DIR/MANIFEST are resolved
once at import time from PLAUD_CACHE_DIR, so setting the env var *after*
import has no effect on in-process calls — tests that call cache.cmd_* /
cache._* directly must monkeypatch the module attributes. Tests that invoke
the CLI as a subprocess (TestCliSmoke) instead set the env var for that fresh
process, which is the one place it actually takes effect.

Run with:
    python3 -m unittest discover -s tests -v
or:
    python3 tests/test_cache.py
"""
from __future__ import annotations

import argparse
import contextlib
import importlib.util
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

# ---------------------------------------------------------------------------
# Load scripts/cache.py as a module under a private name (it is not part of a
# package, and "cache" is a generic enough name to risk colliding with
# something already on sys.path).
# ---------------------------------------------------------------------------
REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
CACHE_PY = REPO_ROOT / "scripts" / "cache.py"

_spec = importlib.util.spec_from_file_location("plaud_cache_under_test", CACHE_PY)
cache = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(cache)

REAL_CACHE_DIR = pathlib.Path.home() / ".plaud-connector" / "cache"


class CacheTestCase(unittest.TestCase):
    """Base class: gives every test a private tmp cache dir and cleans up."""

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory(prefix="plaud-cache-test-")
        self.addCleanup(self._tmpdir.cleanup)
        self.cache_dir = pathlib.Path(self._tmpdir.name) / "cache"

        # Guard rail: never let a test accidentally point at the real cache.
        self.assertNotEqual(self.cache_dir, REAL_CACHE_DIR)

        patch_dir = mock.patch.object(cache, "CACHE_DIR", self.cache_dir)
        patch_manifest = mock.patch.object(cache, "MANIFEST", self.cache_dir / "manifest.json")
        patch_dir.start()
        patch_manifest.start()
        self.addCleanup(patch_dir.stop)
        self.addCleanup(patch_manifest.stop)

    # -- helpers ------------------------------------------------------------

    def _capture_stdout(self, func, *args, **kwargs) -> str:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            func(*args, **kwargs)
        return buf.getvalue()

    def _put(self, rec_id: str, name: str = "", body: str = "hello\n",
              created_at: str = "", duration: str = "") -> None:
        ns = argparse.Namespace(id=rec_id, name=name, created_at=created_at, duration=duration)
        with mock.patch("sys.stdin", io.StringIO(body)):
            self._capture_stdout(cache.cmd_put, ns)

    def _hit_line(self, out: str, needle: str) -> str:
        """The result line carrying `needle`, excluding the trailing legend.

        Asserting `"[corrected]" in out` would pass on the legend alone — the
        sentence explaining the tag contains the tag. The claim being made is
        that the *hit line* is marked, so the assertion has to look there.
        """
        for line in out.splitlines():
            if line.lstrip().startswith("│") and needle in line:
                return line
        self.fail(f"no hit line containing {needle!r} in:\n{out}")

    def _search(self, pattern: str, have_rg: bool, case_sensitive: bool = False,
                max_lines: int = 5) -> str:
        ns = argparse.Namespace(pattern=pattern, case_sensitive=case_sensitive, max_lines=max_lines)
        with mock.patch.object(cache, "_have_rg", return_value=have_rg):
            return self._capture_stdout(cache.cmd_search, ns)


# ===========================================================================
# _safe_id — path-traversal defense
# ===========================================================================
class TestSafeId(unittest.TestCase):
    def test_rejects_ids_containing_a_slash(self):
        for bad in ("../../etc/passwd", "../secret", "a/b", "/etc/passwd"):
            with self.subTest(bad=bad):
                with self.assertRaises(SystemExit):
                    cache._safe_id(bad)

    def test_rejects_none(self):
        with self.assertRaises(SystemExit):
            cache._safe_id(None)

    def test_rejects_empty_string(self):
        with self.assertRaises(SystemExit):
            cache._safe_id("")

    def test_rejects_over_max_length(self):
        with self.assertRaises(SystemExit):
            cache._safe_id("a" * 129)

    def test_accepts_max_length_boundary(self):
        rec_id = "a" * 128
        self.assertEqual(cache._safe_id(rec_id), rec_id)

    def test_rejects_non_whitelisted_characters(self):
        for bad in ("中文", "a b", "a;rm -rf", "a$(whoami)", "a\nb"):
            with self.subTest(bad=bad):
                with self.assertRaises(SystemExit):
                    cache._safe_id(bad)

    def test_accepts_typical_ids(self):
        for ok in ("abc123", "rec-2026_01.01", "A.B-C_1"):
            self.assertEqual(cache._safe_id(ok), ok)

    def test_dotdot_passes_the_regex_but_stays_confined_by_path_join(self):
        # ".." fullmatches the whitelist (it contains no '/'), so _safe_id
        # alone does NOT reject it. It's only safe because every caller
        # builds the path as CACHE_DIR / f"{id}.md", which turns ".." into
        # the single literal path segment "...md", not a real ".." component.
        # This test pins that accidental safety explicitly.
        rec_id = cache._safe_id("..")
        self.assertEqual(rec_id, "..")
        candidate = pathlib.Path("/tmp/some-cache-root") / f"{rec_id}.md"
        self.assertEqual(candidate.parent, pathlib.Path("/tmp/some-cache-root"))
        self.assertEqual(candidate.name, "...md")


# ===========================================================================
# _save_manifest — atomicity
# ===========================================================================
class TestSaveManifest(CacheTestCase):
    def test_write_then_load_roundtrip(self):
        data = {"version": "1", "recordings": {"rec1": {"name": "中文 test", "chars": 10}}}
        cache._save_manifest(data)
        self.assertEqual(cache._load_manifest(), data)

    def _leftovers(self) -> list:
        return sorted(p.name for p in cache.CACHE_DIR.glob("*.tmp"))

    def test_no_tmp_file_left_behind_after_a_successful_save(self):
        cache._save_manifest({"version": "1", "recordings": {}})
        self.assertTrue(cache.MANIFEST.exists())
        self.assertEqual([], self._leftovers())

    def test_every_save_writes_through_a_temporary_file_of_its_own(self):
        """#94: the name was `manifest.json.tmp` for every writer, so of two
        `put`s saving at once the first renamed the file away and the second
        died in `os.replace` with FileNotFoundError. Two saves from this one
        process stand in for two processes: the name must not depend on who
        is saving being somebody else."""
        used = []
        real_replace = os.replace

        def recording_replace(src, dst):
            used.append(pathlib.Path(src))
            return real_replace(src, dst)

        with mock.patch.object(os, "replace", side_effect=recording_replace):
            cache._save_manifest({"version": "1", "recordings": {"a": {}}})
            cache._save_manifest({"version": "1", "recordings": {"b": {}}})
        self.assertEqual(2, len(set(used)), f"two saves shared a temporary file: {used}")
        for tmp in used:
            # Beside the manifest: a rename is only atomic inside one filesystem.
            self.assertEqual(cache.MANIFEST.parent, tmp.parent)
            self.assertTrue(tmp.name.startswith("manifest.json.") and tmp.name.endswith(".tmp"),
                            tmp.name)
        self.assertEqual({"version": "1", "recordings": {"b": {}}}, cache._load_manifest())

    def test_preexisting_manifest_untouched_when_replace_fails(self):
        cache.CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache.MANIFEST.write_text('{"version": "1", "recordings": {"old": {}}}')
        original = cache.MANIFEST.read_text()

        with mock.patch.object(os, "replace", side_effect=OSError("boom")):
            with self.assertRaises(OSError):
                cache._save_manifest({"version": "1", "recordings": {"new": {}}})

        self.assertEqual(cache.MANIFEST.read_text(), original)
        # The temporary file is removed. It used to be left behind, which did no
        # harm while the following save overwrote it; with a name per save nothing
        # would ever overwrite it, and failed saves would pile up in the cache.
        self.assertEqual([], self._leftovers())


# ===========================================================================
# Two writers at once (#94)
# ===========================================================================
class TestTwoWritersAtOnce(unittest.TestCase):
    """plaud-download and plaud-to-srt write the same cache, and nothing stops
    them running at the same time. Each `put` reads the manifest, adds its
    record and saves: without a lock two of them read the same manifest and the
    second save discards the first one's record, and with one shared temporary
    name the slower one crashed outright. In the issue's run, 24 at once left
    21 records for 24 transcript files and two tracebacks."""

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory(prefix="plaud-cache-race-test-")
        self.addCleanup(self._tmpdir.cleanup)
        self.root = pathlib.Path(self._tmpdir.name)
        self.cache_dir = self.root / "cache"
        self.assertNotEqual(self.cache_dir, REAL_CACHE_DIR)
        self.env = dict(os.environ, PLAUD_CACHE_DIR=str(self.cache_dir))

    def _start_put(self, rec_id: str, *more: str) -> subprocess.Popen:
        # The body comes from a file, not a pipe: a pipe would be fed by this
        # process one child at a time, and the children would take turns for
        # that reason alone.
        body = self.root / f"{rec_id}.body"
        body.write_text(f"[00:00:01.000 - 00:00:02.000] Speaker 1: line for {rec_id}\n")
        with open(body) as handle:
            return subprocess.Popen(
                [sys.executable, str(CACHE_PY), "put", "--id", rec_id, "--name", rec_id, *more],
                stdin=handle, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, env=self.env)

    def _manifest(self) -> dict:
        return json.loads((self.cache_dir / "manifest.json").read_text())["recordings"]

    def test_puts_at_the_same_time_all_reach_the_manifest(self):
        writers = 12
        for attempt in range(3):          # a race: one clean pass proves little
            ids = [f"rec{attempt}x{n:02d}" for n in range(writers)]
            procs = [self._start_put(rec_id) for rec_id in ids]
            results = [(proc, *proc.communicate(timeout=60)) for proc in procs]
            crashed = [err.strip().splitlines()[-1] for proc, _out, err in results
                       if proc.returncode != 0]
            self.assertEqual([], crashed, f"attempt {attempt}: a put died")
            recorded = self._manifest()
            missing = [rec_id for rec_id in ids if rec_id not in recorded]
            self.assertEqual(
                [], missing,
                f"attempt {attempt}: {len(missing)} of {writers} transcripts are on disk "
                f"and missing from the manifest")
            for rec_id in ids:
                self.assertTrue((self.cache_dir / f"{rec_id}.md").is_file(), rec_id)
        self.assertEqual(3 * writers, len(self._manifest()))
        self.assertEqual([], sorted(p.name for p in self.cache_dir.glob("*.tmp")))

    def test_a_put_waits_for_the_writer_that_got_there_first(self):
        """The lock itself, without leaving it to chance: this process holds
        it, so a `put` started now may not touch the manifest until it is let
        go."""
        try:
            import fcntl
        except ImportError:
            self.skipTest("no flock on this platform; writes are not serialised here")
        self.cache_dir.mkdir(parents=True)
        with open(self.cache_dir / "manifest.json.lock", "a") as holder:
            fcntl.flock(holder, fcntl.LOCK_EX)
            proc = self._start_put("waiting")
            try:
                with self.assertRaises(
                        subprocess.TimeoutExpired,
                        msg="the put finished while another writer held the lock"):
                    proc.wait(timeout=1.5)
                self.assertFalse((self.cache_dir / "manifest.json").exists(),
                                 "the manifest was written while the lock was held")
            finally:
                fcntl.flock(holder, fcntl.LOCK_UN)
                _out, err = proc.communicate(timeout=60)
        self.assertEqual(0, proc.returncode, err)
        self.assertIn("waiting", self._manifest())

    def test_a_derived_file_takes_the_same_turn(self):
        """`put --kind summary` changes the manifest too, through a different
        branch of the same function."""
        first = self._start_put("rec1")
        self.assertEqual(0, first.wait(timeout=60), first.stderr.read())
        first.stdout.close()
        first.stderr.close()
        procs = [self._start_put("rec1", "--kind", "summary"),
                 self._start_put("rec2"), self._start_put("rec3")]
        for proc in procs:
            _out, err = proc.communicate(timeout=60)
            self.assertEqual(0, proc.returncode, err)
        recorded = self._manifest()
        self.assertEqual(["rec1", "rec2", "rec3"], sorted(recorded))
        self.assertTrue(recorded["rec1"].get("has_summary"), recorded["rec1"])


class TestTheLockIsNotAllowedToStopAWrite(CacheTestCase):
    """A `put` that refuses to write loses a transcript that has already been
    fetched. So where the lock cannot be had, the write goes ahead the way
    every write did before there was a lock."""

    def test_a_platform_without_flock_still_writes(self):
        with mock.patch.object(cache, "fcntl", None):
            self._put("rec1", name="no flock here")
        self.assertIn("rec1", cache._load_manifest()["recordings"])

    def test_a_filesystem_that_refuses_the_lock_still_writes_and_says_so(self):
        if cache.fcntl is None:
            self.skipTest("no flock on this platform")
        err = io.StringIO()
        with mock.patch.object(cache.fcntl, "flock",
                               side_effect=OSError(37, "No locks available")), \
                contextlib.redirect_stderr(err):
            self._put("rec1", name="refused")
        self.assertIn("rec1", cache._load_manifest()["recordings"])
        self.assertIn("could not lock", err.getvalue())
        self.assertIn("No locks available", err.getvalue())

    def test_a_lock_file_that_cannot_be_opened_still_writes_and_says_so(self):
        # A directory standing where the lock file goes: open() refuses it as it would a
        # lock file owned by another user, and this reproduction works as root too.
        if cache.fcntl is None:
            self.skipTest("no flock on this platform")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        (self.cache_dir / "manifest.json.lock").mkdir()
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self._put("rec1", name="no lock file")
        self.assertIn("rec1", cache._load_manifest()["recordings"])
        self.assertTrue((self.cache_dir / "rec1.md").exists())
        self.assertIn("could not lock", err.getvalue())


# ===========================================================================
# _load_manifest — corrupt-JSON handling vs. wrong-shape-but-valid-JSON gap
# ===========================================================================
class TestLoadManifest(CacheTestCase):
    def test_missing_file_returns_default_shape(self):
        self.assertFalse(cache.MANIFEST.exists())
        self.assertEqual(cache._load_manifest(), {"version": "1", "recordings": {}})

    def test_corrupt_json_falls_back_to_default_with_stderr_warning(self):
        cache.CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache.MANIFEST.write_text("{not json")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            man = cache._load_manifest()
        self.assertEqual(man, {"version": "1", "recordings": {}})
        self.assertIn("corrupt", err.getvalue())

    def test_valid_json_wrong_shape_is_not_caught_here_but_breaks_the_caller(self):
        # Documents a real contract gap: _load_manifest only validates that
        # the file *parses* as JSON, not that it has the expected
        # {"recordings": {...}} shape. Valid-but-wrong-shape JSON degrades
        # ungracefully at the call site (KeyError), unlike the corrupt-JSON
        # path above which degrades cleanly.
        cache.CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache.MANIFEST.write_text("{}")
        with self.assertRaises(KeyError):
            cache.cmd_status(argparse.Namespace(ids_only=False))


# ===========================================================================
# cmd_status
# ===========================================================================
class TestCmdStatus(CacheTestCase):
    def test_empty_cache(self):
        out = self._capture_stdout(cache.cmd_status, argparse.Namespace(ids_only=False))
        self.assertIn("cached    : 0 recordings", out)
        self.assertNotIn("range", out)
        self.assertNotIn("transcript", out)

    def test_populated_cache_totals_and_date_range(self):
        self._put("rec1", name="One", body="hello world\n", created_at="2026-01-01T00:00:00+00:00")
        self._put("rec2", name="Two", body="foo bar baz\n", created_at="2026-03-01T00:00:00+00:00")
        out = self._capture_stdout(cache.cmd_status, argparse.Namespace(ids_only=False))
        self.assertIn("cached    : 2 recordings", out)
        self.assertIn("2026-01 (1), 2026-03 (1)", out)
        self.assertIn("characters indexed", out)

    def test_entry_missing_chars_field_silently_undercounts(self):
        self._put("rec1", name="One", body="hello world\n")
        man = cache._load_manifest()
        del man["recordings"]["rec1"]["chars"]
        cache._save_manifest(man)
        out = self._capture_stdout(cache.cmd_status, argparse.Namespace(ids_only=False))
        self.assertIn("0 characters indexed", out)

    def test_ids_only_flag_prints_sorted_ids(self):
        self._put("rec_b", body="x\n")
        self._put("rec_a", body="y\n")
        out = self._capture_stdout(cache.cmd_status, argparse.Namespace(ids_only=True))
        self.assertEqual(out.strip().splitlines(), ["rec_a", "rec_b"])


    # -- start-only copies (#91) ---------------------------------------------
    # The MCP path cached `[HH:MM:SS.fff] Speaker N: …` lines before #67, with no
    # end time inside the brackets, and nothing in a run said so. The content is
    # the record: a copy none of whose leading brackets holds ` - ` is start-only.

    START_ONLY = "[00:00:01.000] Speaker 1: hello\n[00:00:04.500] Speaker 2: hi there\n"
    RANGED = "[00:00:01.000 - 00:00:03.000] Speaker 1: hello\n"

    def _status_line(self, out: str, key: str):
        return next((l for l in out.splitlines() if l.startswith(key)), None)

    def test_start_only_copies_are_counted_and_named(self):
        self._put("old1", body=self.START_ONLY)
        self._put("old2", body=self.START_ONLY)
        self._put("new1", body=self.RANGED)
        out = self._capture_stdout(cache.cmd_status, argparse.Namespace(ids_only=False))
        line = self._status_line(out, "start-only:")
        self.assertIsNotNone(line, out)
        self.assertTrue(line.startswith("start-only: 2 ("), line)
        self.assertIn("fetch_one.py --id <id> --force rewrites one", line)
        self.assertIn("old1, old2", line)
        self.assertNotIn("new1", line)

    def test_one_range_is_enough_to_not_be_start_only(self):
        # The MCP path writes a point stamp for a segment Plaud returns with no
        # end_time, so a mixed copy has end times and is not what #91 is about.
        self._put("mixed", body=self.RANGED + "[00:00:05] Speaker 1: no end here\n")
        out = self._capture_stdout(cache.cmd_status, argparse.Namespace(ids_only=False))
        self.assertIsNone(self._status_line(out, "start-only:"), out)

    def test_no_line_when_nothing_is_start_only(self):
        self._put("new1", body=self.RANGED)
        self._put("prose", body="no stamps in this one at all\n")
        out = self._capture_stdout(cache.cmd_status, argparse.Namespace(ids_only=False))
        self.assertIsNone(self._status_line(out, "start-only:"), out)

    def test_a_missing_or_unreadable_transcript_is_not_start_only(self):
        self._put("gone", body=self.START_ONLY)
        (self.cache_dir / "gone.md").unlink()
        self._put("bad", body=self.START_ONLY)
        (self.cache_dir / "bad.md").write_bytes(b"\xff\xfe[00:00:01] x\n")
        out = self._capture_stdout(cache.cmd_status, argparse.Namespace(ids_only=False))
        self.assertIsNone(self._status_line(out, "start-only:"), out)

    def test_a_long_list_of_ids_is_cut_and_says_how_many_more(self):
        for i in range(7):
            self._put(f"old{i}", body=self.START_ONLY)
        line = self._status_line(
            self._capture_stdout(cache.cmd_status, argparse.Namespace(ids_only=False)),
            "start-only:")
        self.assertTrue(line.startswith("start-only: 7 ("), line)
        self.assertIn("old0, old1, old2, old3, old4 and 2 more", line)
        self.assertNotIn("old5", line)

    def test_bracketed_sound_labels_are_not_stamps(self):
        # `[Music]` and `[Applause]` hold no time, so `to_srt` does not read them as
        # cues; a copy of only such lines and prose has no start-only cue in it.
        self._put("sounds", body="[Music]\n[Applause] \nsome prose\n")
        out = self._capture_stdout(cache.cmd_status, argparse.Namespace(ids_only=False))
        self.assertIsNone(self._status_line(out, "start-only:"), out)

    def test_a_range_written_without_spaces_is_a_range(self):
        # `to_srt.SEGMENT` reads `[a-b]` as a range, spaces or not.
        self._put("tight", body="[00:00:01.000-00:00:02.000] Speaker 1: hello\n"
                                "[00:00:02.000-00:00:04.500] Speaker 2: hi there\n")
        out = self._capture_stdout(cache.cmd_status, argparse.Namespace(ids_only=False))
        self.assertIsNone(self._status_line(out, "start-only:"), out)

    def test_sound_labels_beside_point_stamps_do_not_hide_a_start_only_copy(self):
        self._put("old1", body="[Music]\n" + self.START_ONLY)
        out = self._capture_stdout(cache.cmd_status, argparse.Namespace(ids_only=False))
        self.assertTrue((self._status_line(out, "start-only:") or "").startswith(
            "start-only: 1 (old1"), out)

    def test_the_detector_reads_lines_the_way_to_srt_does(self):
        """The count is only right if it agrees with the parser that makes the
        subtitles, so the same lines go through both."""
        spec = importlib.util.spec_from_file_location(
            "plaud_to_srt_for_cache_test", REPO_ROOT / "scripts" / "to_srt.py")
        to_srt = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(to_srt)
        self.assertEqual(to_srt._STAMP, cache._STAMP,
                         "cache.py's copy of the stamp pattern drifted from to_srt's")
        lines = ["[00:00:01.000] S: x", "[00:00:01.000 - 00:00:02.000] S: x",
                 "[00:00:01.000-00:00:02.000] S: x", "[ 00:01 -00:02] x", "[00:01 - ] x",
                 "[446:12] long", "[1:02:03,5] comma", "[00:01]x", "[00:01]", "[00:01]   ",
                 "[Music]", "[Applause] clapping", "  [00:01] indented", "[00:01 junk] x",
                 "[99:99] bad", "no bracket", "", "[00:01] S:"]
        for line in lines:
            with self.subTest(line=line):
                m = to_srt._match_segment(line)
                mine = cache._CUE_BRACKET.match(line)
                self.assertEqual(bool(m), bool(mine), "cue or not")
                if m:
                    self.assertEqual(m.group("end") is not None, bool(mine.group("range")),
                                     "range or point")

    def test_ids_only_is_unchanged_by_start_only_copies(self):
        # A start-only copy is still a whole transcript; --ids-only drives what a
        # download skips, and a missing end time is not a reason to fetch again.
        self._put("old1", body=self.START_ONLY)
        out = self._capture_stdout(cache.cmd_status, argparse.Namespace(ids_only=True))
        self.assertEqual(["old1"], out.split())


# ===========================================================================
# cmd_put
# ===========================================================================
class TestCmdPut(CacheTestCase):
    def test_rejects_empty_body_and_creates_no_cache_dir(self):
        ns = argparse.Namespace(id="rec1", name="", created_at="", duration="")
        with mock.patch("sys.stdin", io.StringIO("")):
            with self.assertRaises(SystemExit) as ctx:
                cache.cmd_put(ns)
        self.assertIn("empty transcript body", str(ctx.exception))
        self.assertFalse(cache.CACHE_DIR.exists())

    def test_rejects_whitespace_only_body(self):
        ns = argparse.Namespace(id="rec1", name="", created_at="", duration="")
        with mock.patch("sys.stdin", io.StringIO("   \n\n   ")):
            with self.assertRaises(SystemExit) as ctx:
                cache.cmd_put(ns)
        # Assert the message too, not just that *something* exited — otherwise a
        # refactor that raised SystemExit for an unrelated reason would still pass.
        self.assertIn("empty transcript body", str(ctx.exception))
        self.assertFalse(cache.CACHE_DIR.exists())

    def test_writes_file_and_manifest_entry(self):
        self._put("rec1", name="Meeting", body="hello world\n",
                   created_at="2026-01-01T00:00:00+00:00", duration="1000")
        path = cache.CACHE_DIR / "rec1.md"
        self.assertTrue(path.exists())
        man = cache._load_manifest()
        self.assertIn("rec1", man["recordings"])
        self.assertEqual(man["recordings"]["rec1"]["name"], "Meeting")
        self.assertEqual(man["recordings"]["rec1"]["duration_ms"], "1000")

    def test_name_with_double_quote_is_sanitized_to_single_quote(self):
        self._put("rec1", name='Say "hi"', body="hello\n")
        content = (cache.CACHE_DIR / "rec1.md").read_text()
        self.assertIn("name: \"Say 'hi'\"", content)

    def test_leading_blank_lines_in_body_survive_verbatim(self):
        self._put("rec1", name="X", body="\n\nhello\n\n")
        content = (cache.CACHE_DIR / "rec1.md").read_text()
        # front matter always ends with a "---\n" delimiter line immediately
        # followed by the body.
        body_part = content.split("---\n", 2)[-1]
        self.assertTrue(body_part.startswith("\n\nhello"))

    def test_recache_same_id_overwrites_not_appends(self):
        self._put("rec1", name="First", body="version one\n")
        self._put("rec1", name="Second", body="version two\n")
        content = (cache.CACHE_DIR / "rec1.md").read_text()
        self.assertIn("version two", content)
        self.assertNotIn("version one", content)
        man = cache._load_manifest()
        self.assertEqual(man["recordings"]["rec1"]["name"], "Second")
        self.assertEqual(len(man["recordings"]), 1)


# ===========================================================================
# cmd_search — the sharpest risk: rg / grep -rnE dual-path parity
# ===========================================================================
class TestCmdSearch(CacheTestCase):
    def test_empty_cache_exits_cleanly(self):
        ns = argparse.Namespace(pattern="x", case_sensitive=False, max_lines=5)
        with self.assertRaises(SystemExit) as ctx:
            cache.cmd_search(ns)
        self.assertIn("cache is empty", str(ctx.exception))

    def test_no_match_reports_cleanly_not_as_an_error(self):
        self._put("rec1", name="One", body="nothing relevant here\n")
        out = self._search("zzz_not_present_anywhere", have_rg=False)
        self.assertIn("no match for", out)

    def test_grep_and_rg_agree_on_alternation_pattern(self):
        """Regression test for the historical bug: BSD grep without -E treats
        '|' as a LITERAL character (basic regex), so
        search("預算|budget") against a transcript containing only "budget"
        used to silently report zero hits — a wrong answer indistinguishable
        from a correct empty result. Both engines must find the hit.

        The fixture deliberately contains only ONE arm of the alternation
        ("budget", not "預算|budget" as a literal string): a correct
        alternation match succeeds, a broken literal-'|' match finds nothing.
        """
        # name deliberately avoids either alternation arm ("預算" / "budget")
        # so the only possible hit is in the body — front matter must not
        # accidentally contribute a second match and muddy the count.
        self._put("rec1", name="Recording One", body="the budget was approved\n")
        pattern = "預算|budget"

        grep_out = self._search(pattern, have_rg=False)
        self.assertNotIn("no match for", grep_out)
        self.assertIn("1 matches in 1 recordings", grep_out)
        self.assertIn("budget", grep_out)

        if shutil.which("rg") is None:
            self.skipTest(
                "ripgrep is not installed on this machine (real, subprocess-level "
                "PATH lookup) — only the grep fallback path could be exercised. "
                "This is the required skip, not a failure: per issue #12 req #8."
            )

        rg_out = self._search(pattern, have_rg=True)
        self.assertNotIn("no match for", rg_out)
        self.assertIn("1 matches in 1 recordings", rg_out)
        self.assertIn("budget", rg_out)

    def test_grep_fallback_command_includes_dash_E_flag(self):
        """Cheap companion pin: a future refactor that accidentally drops -E
        (reintroducing the historical bug) fails this test immediately,
        without needing a real grep subprocess round-trip."""
        self._put("rec1", body="hello\n")
        fake_result = subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr="")
        with mock.patch.object(cache, "_have_rg", return_value=False):
            with mock.patch.object(cache.subprocess, "run", return_value=fake_result) as mock_run:
                self._capture_stdout(
                    cache.cmd_search,
                    argparse.Namespace(pattern="hello", case_sensitive=False, max_lines=5),
                )
        cmd = mock_run.call_args[0][0]
        self.assertEqual(cmd[0], "grep")
        self.assertIn("-rnE", cmd)

    def test_max_lines_truncation(self):
        body = "\n".join(f"needle line {i}" for i in range(5)) + "\n"
        self._put("rec1", name="Many", body=body)
        out = self._search("needle", have_rg=False, max_lines=2)
        self.assertIn("… 3 more", out)

    def test_malformed_pattern_surfaces_as_a_real_error_not_a_silent_empty_result(self):
        self._put("rec1", body="hello world\n")
        with mock.patch.object(cache, "_have_rg", return_value=False):
            ns = argparse.Namespace(pattern="(", case_sensitive=False, max_lines=5)
            try:
                self._capture_stdout(cache.cmd_search, ns)
            except SystemExit as exc:
                self.assertIn("search failed", str(exc))
            else:
                self.skipTest(
                    "this machine's grep treats a bare '(' as a literal character "
                    "instead of an invalid-regex error; nothing to assert here"
                )

    def test_orphaned_md_file_without_manifest_entry_shows_unnamed_and_sorts_last(self):
        self._put("rec1", name="Known", body="needle here\n",
                   created_at="2026-05-01T00:00:00+00:00")
        # Simulates cmd_put's documented partial-failure gap: a .md file can
        # exist on disk with no corresponding manifest entry (e.g. if
        # _save_manifest failed after the file write already succeeded).
        (cache.CACHE_DIR / "rec2.md").write_text("---\nid: rec2\n---\nneedle here too\n")

        out = self._search("needle", have_rg=False)
        self.assertIn("(unnamed)", out)
        idx_known = out.index("Known")
        idx_unnamed = out.index("(unnamed)")
        self.assertLess(idx_known, idx_unnamed)


# ===========================================================================
# cmd_show
# ===========================================================================
class TestCmdShow(CacheTestCase):
    def test_nonexistent_id_exits_cleanly(self):
        with self.assertRaises(SystemExit) as ctx:
            cache.cmd_show(argparse.Namespace(id="ghost"))
        # Wording changed when `show` learned --kind: it now names WHICH view
        # is missing, because "not cached" was ambiguous once a recording could
        # have a transcript and no outline.
        self.assertIn("no cached transcript", str(ctx.exception))

    def test_unsafe_id_rejected_before_any_filesystem_check(self):
        with self.assertRaises(SystemExit) as ctx:
            cache.cmd_show(argparse.Namespace(id="../../etc/passwd"))
        self.assertIn("unsafe", str(ctx.exception))

    def test_existing_id_prints_exact_file_content(self):
        self._put("rec1", name="One", body="hello world\n")
        expected = (cache.CACHE_DIR / "rec1.md").read_text()
        out = self._capture_stdout(cache.cmd_show, argparse.Namespace(id="rec1"))
        self.assertEqual(out, expected)


# ===========================================================================
# CLI-level smoke tests — real subprocess, real PLAUD_CACHE_DIR env var
# ===========================================================================
class TestCliSmoke(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory(prefix="plaud-cache-cli-test-")
        self.addCleanup(self._tmpdir.cleanup)
        cache_dir = pathlib.Path(self._tmpdir.name) / "cache"
        self.assertNotEqual(cache_dir, REAL_CACHE_DIR)
        self.env = dict(os.environ)
        self.env["PLAUD_CACHE_DIR"] = str(cache_dir)

    def _run(self, *args: str, input_text: str | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(CACHE_PY), *args],
            input=input_text,
            capture_output=True,
            text=True,
            env=self.env,
            timeout=30,
        )

    def test_missing_required_pattern_arg_exits_nonzero_with_usage(self):
        proc = self._run("search")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("pattern", proc.stderr.lower())

    def test_status_on_a_fresh_cache_dir(self):
        proc = self._run("status")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("cached    : 0 recordings", proc.stdout)

    def test_full_round_trip_put_then_search_then_show(self):
        put = self._run("put", "--id", "rec1", "--name", "Meeting",
                         input_text="the budget was approved\n")
        self.assertEqual(put.returncode, 0, put.stderr)

        search = self._run("search", "budget")
        self.assertEqual(search.returncode, 0, search.stderr)
        self.assertIn("1 matches in 1 recordings", search.stdout)

        show = self._run("show", "rec1")
        self.assertEqual(show.returncode, 0, show.stderr)
        self.assertIn("the budget was approved", show.stdout)


# ===========================================================================
# Paging completeness (issue #8)
#
# `complete` decides whether plaud-search warns that a search may have missed
# text. If it can be set wrongly without anything noticing, the warning never
# fires and a truncated cache looks authoritative — the same silent-wrong-answer
# shape as the grep BRE bug these tests exist for.
# ===========================================================================
class TestCursorExhaustion(unittest.TestCase):
    """The rule for 'is this cursor finished?', pinned as a function.

    Kept here rather than in the indexing skill so it is testable at all: a
    judgement made in skill prose at runtime cannot be asserted on.
    """

    def test_treats_empty_forms_as_exhausted(self) -> None:
        for raw in (None, "", "   ", "\n", "null", "NULL", "None", "undefined"):
            with self.subTest(raw=raw):
                self.assertTrue(cache._is_cursor_exhausted(raw))

    def test_falsy_looking_strings_are_still_real_cursors(self) -> None:
        # An opaque cursor may be "0" or "false". Reading those as terminators
        # would stop paging one page in and mark the result complete.
        for raw in ("0", "false", "False", "nil", "abc123", " x "):
            with self.subTest(raw=raw):
                self.assertFalse(cache._is_cursor_exhausted(raw))


class TestCompletenessTracking(CacheTestCase):
    def _put_paged(self, rec_id: str, *, complete: str = "true", pages: int = 1,
                   last_cursor=None, body: str = "hello\n", name: str = "") -> str:
        ns = argparse.Namespace(id=rec_id, name=name, created_at="", duration="",
                                complete=complete, pages=pages, last_cursor=last_cursor)
        with mock.patch("sys.stdin", io.StringIO(body)):
            return self._capture_stdout(cache.cmd_put, ns)

    def _manifest(self) -> dict:
        return cache._load_manifest()["recordings"]

    def _status(self, ids_only: bool = False) -> str:
        return self._capture_stdout(cache.cmd_status, argparse.Namespace(ids_only=ids_only))

    # -- the two meanings of "absent" ---------------------------------------

    def test_put_without_complete_attr_defaults_to_complete(self) -> None:
        # Regression guard for the AttributeError this nearly shipped with: the
        # bare `_put` helper builds a Namespace by hand, so argparse defaults are
        # not there. cmd_put must read it defensively, and absence means "an old
        # caller we trust", not "incomplete".
        self._put("rec1")
        self.assertIs(self._manifest()["rec1"]["complete"], True)

    def test_manifest_record_without_complete_key_counts_as_incomplete(self) -> None:
        # Opposite default, on purpose: a record written before paging existed
        # may stop at page one, so it must be re-fetched.
        self._put("old1")
        man = cache._load_manifest()
        del man["recordings"]["old1"]["complete"]          # simulate a v0.1.0 record
        cache._save_manifest(man)
        self.assertNotIn("old1", self._status(ids_only=True).split())
        self.assertIn("incomplete: 1", self._status())

    # -- the completeness claim is checked, not believed ---------------------

    def test_claiming_complete_with_a_live_cursor_is_downgraded(self) -> None:
        out = self._put_paged("liar", complete="true", last_cursor="still-alive")
        self.assertIs(self._manifest()["liar"]["complete"], False)
        self.assertIn("not exhausted", out)
        self.assertIn("INCOMPLETE", out)

    def test_claiming_complete_with_an_exhausted_cursor_is_honoured(self) -> None:
        for cursor in ("", None, "null"):
            with self.subTest(cursor=cursor):
                self._put_paged("ok1", complete="true", last_cursor=cursor)
                self.assertIs(self._manifest()["ok1"]["complete"], True)

    def test_incomplete_record_keeps_last_cursor_for_resume(self) -> None:
        # Without this a recording longer than the page cap can never finish:
        # every run would restart at page 1 and hit the cap again.
        self._put_paged("part1", complete="false", pages=3, last_cursor="cur-42")
        rec = self._manifest()["part1"]
        self.assertEqual(rec["last_cursor"], "cur-42")
        self.assertEqual(rec["pages"], 3)

    def test_complete_record_clears_last_cursor(self) -> None:
        self._put_paged("done1", complete="true", last_cursor="")
        self.assertIsNone(self._manifest()["done1"]["last_cursor"])

    # -- downstream consumers ------------------------------------------------

    def test_ids_only_omits_incomplete_so_the_indexer_refetches_them(self) -> None:
        self._put_paged("done1", complete="true", last_cursor="")
        self._put_paged("part1", complete="false", last_cursor="cur-1")
        self.assertEqual(self._status(ids_only=True).split(), ["done1"])

    def test_search_warns_only_for_records_marked_incomplete(self) -> None:
        self._put_paged("done1", complete="true", last_cursor="", body="budget talk\n")
        self._put_paged("part1", complete="false", last_cursor="c", body="budget again\n")
        out = self._search("budget", have_rg=False)
        self.assertEqual(out.count("partially indexed"), 1)
        # anchor the warning to the right recording, not just "it appears somewhere"
        self.assertIn("id part1", out.split("partially indexed")[0])

    def test_search_does_not_call_an_orphaned_md_partially_indexed(self) -> None:
        # No manifest entry at all is a lost manifest, not a half-fetched
        # transcript. Same falsy `.get("complete")`, different cause — labelling
        # it "partially indexed" would send the reader after the wrong problem.
        cache.CACHE_DIR.mkdir(parents=True, exist_ok=True)
        (cache.CACHE_DIR / "orphan.md").write_text("---\nid: orphan\n---\n\nbudget\n")
        out = self._search("budget", have_rg=False)
        self.assertIn("orphan", out)
        self.assertNotIn("partially indexed", out)


class TestProofreadAttribution(CacheTestCase):
    """Hits from proofread/ must be distinguishable from verbatim transcript.

    A corrected line reads exactly like a real one. If search does not say which
    it is, a caller quoting it presents an edit as testimony — the failure the
    proofreading pass itself is meant to make visible, not hide.
    """

    def _write_proofread(self, rec_id: str, body: str) -> None:
        d = cache.CACHE_DIR / "proofread"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{rec_id}.md").write_text(body)

    def test_hit_only_in_proofread_copy_still_finds_the_recording(self) -> None:
        # The whole point: ASR heard it wrong, so the raw transcript cannot match.
        self._put("rec1", name="Research", body="[00:01] A: 艾佛森 similarity\n")
        self._write_proofread("rec1", "[00:01] A: Iverson similarity\n")
        out = self._search("Iverson", have_rg=False)
        self.assertIn("Research", out)
        self.assertIn("[corrected]", self._hit_line(out, "Iverson similarity"))

    def test_the_tag_is_on_the_line_not_only_in_the_legend(self) -> None:
        # Regression guard for a false-passing assertion: dropping the per-line
        # tag left the legend behind, so a bare `assertIn` stayed green while the
        # thing it claimed to check was gone.
        self._put("rec1", name="Research", body="[00:01] A: verbatim budget\n")
        self._write_proofread("rec1", "[00:01] A: corrected budget\n")
        out = self._search("budget", have_rg=False)
        self.assertIn("[corrected]", self._hit_line(out, "corrected budget"))
        self.assertNotIn("[corrected]", self._hit_line(out, "verbatim budget"))

    def test_verbatim_hits_are_not_tagged(self) -> None:
        self._put("rec1", name="Research", body="[00:01] A: budget talk\n")
        out = self._search("budget", have_rg=False)
        self.assertNotIn("[corrected]", out)

    def test_explains_the_tag_when_one_is_shown(self) -> None:
        self._put("rec1", name="Research", body="[00:01] A: 艾佛森\n")
        self._write_proofread("rec1", "[00:01] A: Iverson\n")
        out = self._search("Iverson", have_rg=False)
        self.assertIn("not as what was said verbatim", out)

    def test_proofread_copy_groups_under_the_original_recording(self) -> None:
        # Same stem in a subdirectory must resolve to the same recording, not a
        # second "(unnamed)" entry.
        self._put("rec1", name="Research", body="[00:01] A: shared word\n")
        self._write_proofread("rec1", "[00:01] A: shared word\n")
        out = self._search("shared word", have_rg=False)
        self.assertIn("1 recordings", out)
        self.assertNotIn("(unnamed)", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)


# --------------------------------------------------------------------------
# Unicode canonical equivalence (#15)
#
# grep and ripgrep both compare bytes. `café` has two canonically-equivalent
# encodings — NFC (U+00E9) and NFD (U+0065 U+0301) — whose bytes differ, so a
# byte comparison reports "no match" on text that plainly contains the word.
# Byte equality was standing in for meaning equality; it is only ever correct
# for pure ASCII, which is why 174 tests passed over it.
#
# Both engines are exercised (`have_rg` True and False): the defect is in what
# we hand the engine, so a fix that only covers the grep path would leave every
# machine with ripgpre installed still wrong.
# --------------------------------------------------------------------------
import unicodedata  # noqa: E402

NFC = unicodedata.normalize("NFC", "café")
NFD = unicodedata.normalize("NFD", "café")


def _engines():
    """Which search engines this machine can actually exercise.

    `rg` is commonly a shell function or alias, which an interactive `command -v`
    finds and `subprocess` does not — the same trap that made an earlier
    root-cause read of the grep bug wrong. Only a real PATH executable counts;
    otherwise the ripgrep variant is reported as skipped rather than passing on
    a path that never ran.
    """
    engines = [False]
    if shutil.which("rg") is not None:
        engines.append(True)
    return engines


class TestNormalizePattern(unittest.TestCase):
    def test_ascii_pattern_is_returned_unchanged(self):
        """No pointless alternation: an ASCII pattern has one normal form, and
        rewriting it would change the user's regex for nothing."""
        self.assertEqual("budget", cache.normalize_pattern("budget"))

    def test_accented_pattern_expands_to_both_forms(self):
        out = cache.normalize_pattern(NFC)
        self.assertIn(NFC, out)
        self.assertIn(NFD, out)
        self.assertTrue(out.startswith("(") and out.endswith(")"), out)

    def test_expansion_is_the_same_whichever_form_is_given(self):
        """Someone typing NFD must get the same coverage as someone typing NFC."""
        self.assertEqual(
            sorted(cache.normalize_pattern(NFC).strip("()").split("|")),
            sorted(cache.normalize_pattern(NFD).strip("()").split("|")),
        )

    def test_regex_metacharacters_survive(self):
        """Normalization touches precomposed/decomposed characters only; it must
        not disturb ASCII metacharacters, or the user's regex changes meaning."""
        self.assertEqual("^bud.*get$", cache.normalize_pattern("^bud.*get$"))

    def test_alternation_pattern_stays_correct(self):
        """`a|b` wrapped becomes `(a|b|...)` — redundant but still correct."""
        out = cache.normalize_pattern(NFC + "|budget")
        self.assertIn("budget", out)
        self.assertIn(NFD, out)

    def test_empty_pattern_does_not_crash(self):
        self.assertEqual("", cache.normalize_pattern(""))

    def test_cjk_pattern_unchanged(self):
        """CJK here has no combining-mark decomposition; must not be rewritten."""
        self.assertEqual("預算", cache.normalize_pattern("預算"))


class TestSearchAcrossNormalizations(CacheTestCase):
    def test_nfc_query_finds_nfd_content(self):
        self._put("rec_nfd", body="on est allés au " + NFD + " hier")
        for rg in _engines():
            with self.subTest(have_rg=rg):
                self.assertIn("1 matches", self._search(NFC, have_rg=rg))

    def test_nfd_query_finds_nfc_content(self):
        self._put("rec_nfc", body="on est allés au " + NFC + " hier")
        for rg in _engines():
            with self.subTest(have_rg=rg):
                self.assertIn("1 matches", self._search(NFD, have_rg=rg))

    def test_both_forms_on_disk_are_both_found(self):
        """A cache written before this fix is a mixed bag; one query must reach
        all of it, which is why the fix is at the query end and not a migration.

        The NFD entry is written straight to disk, bypassing cmd_put, because
        cmd_put now normalises on write — going through it would produce two NFC
        files and quietly test nothing."""
        self._put("rec_a", body="le " + NFC + " du matin")
        cache.CACHE_DIR.mkdir(parents=True, exist_ok=True)
        (cache.CACHE_DIR / "rec_b.md").write_text("le " + NFD + " du soir\n")
        for rg in _engines():
            with self.subTest(have_rg=rg):
                self.assertIn("2 recordings", self._search(NFC, have_rg=rg))

    def test_unrelated_text_still_does_not_match(self):
        """The expansion must not become a catch-all."""
        self._put("rec_x", body="nothing relevant here")
        self.assertIn("no match", self._search(NFC, have_rg=False))


class TestPutNormalizesOnWrite(CacheTestCase):
    def test_body_is_stored_as_nfc(self):
        """Converging new writes on one form keeps entropy from growing; the
        query-side expansion is what keeps older mixed entries reachable."""
        self._put("rec_w", body="un " + NFD + " serré")
        stored = (cache.CACHE_DIR / "rec_w.md").read_text()
        self.assertIn(NFC, stored)


class TestRipgrepBranchGetsTheFix(CacheTestCase):
    """ripgrep is not installed here — `rg` on this machine is a shell function,
    invisible to subprocess — so the end-to-end tests above only ever exercise
    the grep branch. An acid test proved the consequence: deleting the fix from
    the ripgrep branch left the entire suite green.

    The remedy is not to install ripgrep but to assert on the property we
    actually own — the argv we hand the engine. That is verifiable anywhere,
    and it is what would be wrong if the branch were missed again.
    """

    def _captured_argv(self, pattern: str, have_rg: bool) -> list:
        captured = {}

        def fake_run(cmd, **kwargs):
            captured["cmd"] = cmd
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="")

        self._put("rec_argv", body="le " + NFC + " du matin")
        ns = argparse.Namespace(pattern=pattern, case_sensitive=False, max_lines=5)
        with mock.patch.object(cache, "_have_rg", return_value=have_rg), \
             mock.patch.object(cache.subprocess, "run", side_effect=fake_run):
            self._capture_stdout(cache.cmd_search, ns)
        return captured["cmd"]

    def test_ripgrep_argv_carries_both_forms(self):
        argv = self._captured_argv(NFC, have_rg=True)
        self.assertEqual("rg", argv[0])
        joined = " ".join(argv)
        self.assertIn(NFC, joined)
        self.assertIn(NFD, joined)

    def test_grep_argv_carries_both_forms(self):
        argv = self._captured_argv(NFC, have_rg=False)
        self.assertEqual("grep", argv[0])
        joined = " ".join(argv)
        self.assertIn(NFC, joined)
        self.assertIn(NFD, joined)

    def test_ascii_argv_is_left_alone_on_both_engines(self):
        """A pattern with one normal form must reach the engine untouched."""
        for rg in (True, False):
            with self.subTest(have_rg=rg):
                self.assertIn("budget", self._captured_argv("budget", have_rg=rg))


# --------------------------------------------------------------------------
# Summaries in the cache (#20)
#
# What a person remembers is usually closer to the summary (the point) than to
# the transcript (speech with all its filler). Summaries were never cached, so
# plaud-search could not reach them.
#
# A hit in a summary is AI-rewritten text, not something anybody said. It is
# labelled for the same reason `[corrected]` is: quoting it as verbatim speech
# would be wrong, and the reader cannot tell by looking.
# --------------------------------------------------------------------------
class TestSummaryAttribution(CacheTestCase):
    def _put_summary(self, rec_id: str, body: str) -> None:
        d = cache.CACHE_DIR / "summaries"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{rec_id}.md").write_text(body + "\n")

    def test_summary_hit_is_labelled(self):
        self._put("rec_s", body="lots of filler words here")
        self._put_summary("rec_s", "Decision: split the budget across two quarters")
        out = self._search("budget", have_rg=False)
        line = self._hit_line(out, "budget")
        self.assertIn("[summary]", line, out)

    def test_transcript_hit_is_not_labelled(self):
        self._put("rec_t", body="we should split the budget")
        out = self._search("budget", have_rg=False)
        line = self._hit_line(out, "budget")
        self.assertNotIn("[summary]", line, out)

    def test_summary_only_term_is_findable(self):
        """The whole point: a word that exists only in the summary."""
        self._put("rec_u", body="um so anyway yeah")
        self._put_summary("rec_u", "Key topic: quarterly forecasting")
        self.assertIn("1 matches", self._search("forecasting", have_rg=False))

    def test_transcript_and_summary_count_as_one_recording(self):
        """Both files carry the same stem, so the hits must group under one
        recording — otherwise every summarised recording double-counts."""
        self._put("rec_v", body="the budget question again")
        self._put_summary("rec_v", "Budget was discussed")
        out = self._search("budget", have_rg=False)
        self.assertIn("in 1 recordings", out, out)

    def test_summary_and_corrected_labels_do_not_bleed(self):
        d = cache.CACHE_DIR / "proofread"
        d.mkdir(parents=True, exist_ok=True)
        (d / "rec_w.md").write_text("Kubernetes migration meeting\n")
        self._put("rec_w", body="placeholder body")
        self._put_summary("rec_w", "Kubernetes rollout decision")
        out = self._search("Kubernetes", have_rg=False)
        for line in out.splitlines():
            if line.lstrip().startswith("│"):
                self.assertFalse("[summary]" in line and "[corrected]" in line,
                                 f"a single hit claimed two sources: {line}")

    def test_cache_without_summaries_dir_behaves_exactly_as_before(self):
        self._put("rec_x", body="plain transcript, no summary anywhere")
        out = self._search("transcript", have_rg=False)
        self.assertIn("1 matches", out)
        self.assertNotIn("[summary]", out)


class TestPutSummary(CacheTestCase):
    """Writing summaries. A summary belongs to a recording — it is not a second
    recording — so it must not create its own manifest entry or disturb the
    transcript's completeness bookkeeping."""

    def _put_kind(self, rec_id: str, body: str, kind: str = "summary") -> str:
        ns = argparse.Namespace(id=rec_id, name="", created_at="", duration="", kind=kind)
        with mock.patch("sys.stdin", io.StringIO(body)):
            return self._capture_stdout(cache.cmd_put, ns)

    def test_summary_lands_in_the_summaries_dir(self):
        self._put("rec_a", body="transcript text")
        self._put_kind("rec_a", "Decision: ship on Friday")
        self.assertTrue((cache.CACHE_DIR / "summaries" / "rec_a.md").exists())

    def test_summary_does_not_overwrite_the_transcript(self):
        self._put("rec_b", body="the actual spoken words")
        self._put_kind("rec_b", "A summary")
        self.assertIn("the actual spoken words", (cache.CACHE_DIR / "rec_b.md").read_text())

    def test_summary_does_not_create_a_second_manifest_entry(self):
        self._put("rec_c", body="transcript")
        self._put_kind("rec_c", "summary")
        man = json.loads((cache.CACHE_DIR / "manifest.json").read_text())
        self.assertEqual(["rec_c"], list(man["recordings"]))

    def test_summary_does_not_touch_completeness_or_char_count(self):
        """`chars` and `complete` describe the transcript. A summary landing must
        not move numbers that mean something else."""
        self._put("rec_d", body="transcript body here")
        before = json.loads((cache.CACHE_DIR / "manifest.json").read_text())["recordings"]["rec_d"]
        self._put_kind("rec_d", "a much much longer summary than the transcript ever was")
        after = json.loads((cache.CACHE_DIR / "manifest.json").read_text())["recordings"]["rec_d"]
        self.assertEqual(before["chars"], after["chars"])
        self.assertEqual(before["complete"], after["complete"])

    def test_summary_is_recorded_on_the_manifest_entry(self):
        self._put("rec_e", body="transcript")
        self._put_kind("rec_e", "summary text")
        man = json.loads((cache.CACHE_DIR / "manifest.json").read_text())
        self.assertTrue(man["recordings"]["rec_e"].get("has_summary"))

    def test_summary_for_an_unknown_recording_is_refused(self):
        """A summary with no transcript would be an orphan the manifest never
        mentions — invisible to status, uncountable, and impossible to refresh."""
        with self.assertRaises(SystemExit):
            self._put_kind("rec_ghost", "summary with no transcript")

    def test_kind_defaults_to_transcript_for_older_callers(self):
        ns = argparse.Namespace(id="rec_f", name="", created_at="", duration="")
        with mock.patch("sys.stdin", io.StringIO("body")):
            self._capture_stdout(cache.cmd_put, ns)
        self.assertTrue((cache.CACHE_DIR / "rec_f.md").exists())

    def test_summary_is_normalised_like_transcripts(self):
        self._put("rec_g", body="transcript")
        self._put_kind("rec_g", "un " + NFD + " serré")
        self.assertIn(NFC, (cache.CACHE_DIR / "summaries" / "rec_g.md").read_text())


# --------------------------------------------------------------------------
# Polished transcripts (#22)
#
# Plaud returns two versions of the same speech: raw, and a filler-thinned
# "polish" with identical segments and timings. Subtitles want the second;
# search wants the first, because search answers "what was said".
#
# The dividing line between polish/ and summaries/ is the point of this block:
# a summary is NEW content (words that exist nowhere else, so searching it finds
# things), while a polish is the SAME sentence said more tidily. Including
# polish in search would return every line twice — once raw, once cleaned —
# which is not extra reach, it is halved signal.
# --------------------------------------------------------------------------
class TestPolishIsExcludedFromSearch(CacheTestCase):
    def _put_polish(self, rec_id: str, body: str) -> None:
        d = cache.CACHE_DIR / "polish"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{rec_id}.md").write_text(body + "\n")

    def test_polish_hit_does_not_appear(self):
        self._put("rec_p", body="呃 那個 我們要把預算拆成兩期")
        self._put_polish("rec_p", "我們要把預算拆成兩期")
        out = self._search("預算", have_rg=False)
        self.assertIn("1 matches", out, out)   # not 2

    def test_transcript_is_still_found(self):
        self._put("rec_q", body="我們要把預算拆成兩期")
        self._put_polish("rec_q", "我們要把預算拆成兩期")
        self.assertIn("1 matches", self._search("預算", have_rg=False))

    def test_a_term_only_in_polish_is_not_findable(self):
        """Deliberate. Polish is a rewording of speech, not a source of new
        content — a word that exists only there was never actually said, and
        surfacing it as a hit would misrepresent the recording."""
        self._put("rec_r", body="something else entirely")
        self._put_polish("rec_r", "quarterly forecasting")
        self.assertIn("no match", self._search("forecasting", have_rg=False))

    def test_summaries_remain_searchable(self):
        """The contrast that makes the rule coherent — summaries stay in."""
        d = cache.CACHE_DIR / "summaries"
        d.mkdir(parents=True, exist_ok=True)
        (d / "rec_s.md").write_text("Decision: quarterly forecasting\n")
        self._put("rec_s", body="um so anyway")
        self.assertIn("1 matches", self._search("forecasting", have_rg=False))

    def test_polish_and_summary_together_behave_as_specified(self):
        self._put("rec_t", body="呃 就是 預算的事")
        self._put_polish("rec_t", "預算的事")
        (cache.CACHE_DIR / "summaries").mkdir(parents=True, exist_ok=True)
        (cache.CACHE_DIR / "summaries" / "rec_t.md").write_text("決議：預算拆兩期\n")
        out = self._search("預算", have_rg=False)
        self.assertIn("2 matches", out, out)   # transcript + summary, not polish
        self.assertIn("[summary]", out)


class TestPutPolish(CacheTestCase):
    def _put_kind(self, rec_id: str, body: str, kind: str) -> str:
        ns = argparse.Namespace(id=rec_id, name="", created_at="", duration="", kind=kind)
        with mock.patch("sys.stdin", io.StringIO(body)):
            return self._capture_stdout(cache.cmd_put, ns)

    def test_polish_lands_in_its_own_dir(self):
        self._put("rec_a", body="raw text")
        self._put_kind("rec_a", "tidy text", "polish")
        self.assertTrue((cache.CACHE_DIR / "polish" / "rec_a.md").exists())

    def test_polish_does_not_overwrite_the_transcript(self):
        self._put("rec_b", body="the actual spoken words")
        self._put_kind("rec_b", "tidied", "polish")
        self.assertIn("the actual spoken words", (cache.CACHE_DIR / "rec_b.md").read_text())

    def test_polish_does_not_move_chars_or_completeness(self):
        self._put("rec_c", body="raw body here")
        before = json.loads((cache.CACHE_DIR / "manifest.json").read_text())["recordings"]["rec_c"]
        self._put_kind("rec_c", "a very much longer tidied version than the raw ever was", "polish")
        after = json.loads((cache.CACHE_DIR / "manifest.json").read_text())["recordings"]["rec_c"]
        self.assertEqual(before["chars"], after["chars"])
        self.assertEqual(before["complete"], after["complete"])

    def test_polish_is_recorded_on_the_manifest(self):
        self._put("rec_d", body="raw")
        self._put_kind("rec_d", "tidy", "polish")
        man = json.loads((cache.CACHE_DIR / "manifest.json").read_text())
        self.assertTrue(man["recordings"]["rec_d"].get("has_polish"))

    def test_orphan_polish_is_refused(self):
        with self.assertRaises(SystemExit):
            self._put_kind("rec_ghost", "tidy with no transcript", "polish")



class TestOutlineCaching(CacheTestCase):
    """Outlines are cached so `plaud-outline` stops refetching — and excluded
    from search, for the same reason `polish/` is (issue #28).

    The rule that decides this is not "AI-written text is excluded" — summaries
    are AI-written and ARE searched. It is **is what you find here findable
    anywhere else**: a summary is new content, so searching it reaches things
    nothing else reaches; a polish is the same sentence reworded, so including
    it returns every line twice.

    An outline sits on the polish side. Its *text* is mostly a rewording of
    what was said; the one genuinely new thing it carries is a timestamp — and
    a timestamp is not something grep finds.

    That timestamp is also why a fourth `[outline]` tag would not have been
    enough. `[summary]` carries no locator, so nobody cites it as "at 12:03
    they said X". An outline line does carry one, and it means something else:
    not "this was spoken here" but "the section starting here is about this".
    Same syntax, different relation. If outlines are ever searched, that needs
    answering first — and it has not been.
    """

    def test_outline_is_written_beside_the_transcript(self):
        self._put("rec_o", body="what was actually said")
        ns = argparse.Namespace(id="rec_o", kind="outline")
        with mock.patch("sys.stdin", io.StringIO("[00:00] Opening remarks\n")):
            self._capture_stdout(cache.cmd_put, ns)
        self.assertTrue((cache.CACHE_DIR / "outline" / "rec_o.md").is_file())

    def test_outline_does_not_disturb_the_transcript_or_its_counts(self):
        self._put("rec_p", body="raw body here")
        before = json.loads((cache.CACHE_DIR / "manifest.json").read_text())["recordings"]["rec_p"]
        ns = argparse.Namespace(id="rec_p", kind="outline")
        with mock.patch("sys.stdin", io.StringIO("[00:00] A much longer outline than the raw\n")):
            self._capture_stdout(cache.cmd_put, ns)
        after = json.loads((cache.CACHE_DIR / "manifest.json").read_text())["recordings"]["rec_p"]
        self.assertEqual(before["chars"], after["chars"])
        self.assertEqual(before["complete"], after["complete"])

    def test_outline_is_recorded_on_the_manifest(self):
        self._put("rec_q", body="raw")
        ns = argparse.Namespace(id="rec_q", kind="outline")
        with mock.patch("sys.stdin", io.StringIO("[00:00] Structure\n")):
            self._capture_stdout(cache.cmd_put, ns)
        man = json.loads((cache.CACHE_DIR / "manifest.json").read_text())
        self.assertTrue(man["recordings"]["rec_q"].get("has_outline"))

    def test_an_orphan_outline_is_refused(self):
        ns = argparse.Namespace(id="rec_ghost", kind="outline")
        with mock.patch("sys.stdin", io.StringIO("[00:00] nothing to attach to\n")):
            with self.assertRaises(SystemExit):
                self._capture_stdout(cache.cmd_put, ns)

    def test_outline_is_excluded_from_search(self):
        """The claim this whole issue turned on."""
        # The transcript must NOT contain the word, or a legitimate transcript
        # hit masks whether the outline was excluded. (First draft of this test
        # put "zebras" in the transcript and a case-insensitive search found it
        # there — the test failed while the exclusion worked fine.)
        self._put("rec_r", body="the transcript is about something else entirely")
        ns = argparse.Namespace(id="rec_r", kind="outline")
        with mock.patch("sys.stdin", io.StringIO("[00:12:03] Zebras and other topics\n")):
            self._capture_stdout(cache.cmd_put, ns)
        out = self._search("Zebras", have_rg=False)
        self.assertIn("no match", out,
                      "an outline heading must not surface as a search hit — it carries a "
                      "timestamp that reads like a citation and is not one")

    def test_outline_is_named_in_the_exclusion_set(self):
        self.assertIn("outline", cache.SEARCH_EXCLUDED_DIRS)


class TestShowKind(CacheTestCase):
    """A cache nobody reads back saves nothing (issue #28, found in verify).

    `plaud-outline`'s flow fetched, wrote the cache, and fetched again next
    time — the file was produced and never consumed. Cross-model review caught
    the contradiction between "cache it so the next run does not pay again" and
    a flow that always refetches.
    """

    def test_show_reads_the_outline_not_the_transcript(self):
        self._put("rec_s", body="what was said")
        ns = argparse.Namespace(id="rec_s", kind="outline")
        with mock.patch("sys.stdin", io.StringIO("[00:00] The structure\n")):
            self._capture_stdout(cache.cmd_put, ns)
        out = self._capture_stdout(cache.cmd_show, argparse.Namespace(id="rec_s", kind="outline"))
        self.assertIn("The structure", out)
        self.assertNotIn("what was said", out)

    def test_show_without_kind_still_prints_the_transcript(self):
        """Old callers pass no --kind at all."""
        self._put("rec_t", body="the transcript")
        out = self._capture_stdout(cache.cmd_show, argparse.Namespace(id="rec_t"))
        self.assertIn("the transcript", out)

    def test_a_missing_outline_exits_naming_the_kind(self):
        self._put("rec_u", body="transcript only")
        with self.assertRaises(SystemExit) as ctx:
            self._capture_stdout(cache.cmd_show, argparse.Namespace(id="rec_u", kind="outline"))
        self.assertIn("outline", str(ctx.exception))
