"""Exercise the inclusive-date listing entry point with a fake plaud on PATH."""
from __future__ import annotations

import contextlib
import datetime
import io
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


LIST_RANGE = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "list_range.py"
with patch.object(sys, "path", [str(LIST_RANGE.parent), *sys.path]):
    import list_range

DATES = ("--since", "2026-10-01", "--until", "2026-10-02")
HELP = "Options:\n  --date-from <date>  Start date\n  --date-to <date>    End date\n"
# Synthetic output in the format shipped by @plaud-ai/cli 0.3.15. The display
# pads shorter IDs, but doesn't cut longer IDs (including of_ + 32 hex) to 34.
HEADER = "  ID                                  NAME                                  DATE          DURATION"


def table(number, *rows):
    return "\n".join(["", f"Files on this page: {len(rows)}", "", HEADER,
                      "  " + "─" * 98, *rows, "", f"Page {number}", ""])


def row(rec_id="f_12", name="會議", day="2026-10-01", duration="5m03s"):
    width = len(name.encode("utf-16-le")) // 2
    return f"  {rec_id:34}  {name}{' ' * (36 - width)}  {day:12}  {duration}"


FAKE_CLI = """
import json, pathlib, sys
args = sys.argv[1:]
with open("calls", "a") as stream:
    stream.write(json.dumps(args) + "\\n")
index = 0 if args == ["files", "--help"] else int(args[args.index("-p") + 1])
out, err, code = json.loads(pathlib.Path("responses").read_text())[index]
sys.stdout.write(out)
sys.stderr.write(err)
sys.exit(code)
"""


class TestListRange(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        self.cli = self.root / "plaud"
        self.cli.write_text(f"#!{sys.executable}\n" + FAKE_CLI, encoding="utf-8")
        self.cli.chmod(0o700)

    def listed(self, *pages, args=DATES, help_text=HELP, status=0, real_process=False):
        responses = [(item, "", 0) if isinstance(item, str) else item
                     for item in (help_text, *pages)]
        if real_process:
            result = self.run_fake(responses, args)
        else:
            stdout = io.StringIO()
            stderr = io.StringIO()
            replies = [subprocess.CompletedProcess([], code, out.encode(), err.encode())
                       for out, err, code in responses]
            with patch.object(list_range.subprocess, "run", side_effect=replies) as run, \
                    patch.object(sys, "argv", [str(LIST_RANGE), *args]), \
                    contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                try:
                    code = list_range.main()
                except SystemExit as exc:
                    code = exc.code
            self.calls = [call.args[0][1:] for call in run.call_args_list]
            result = subprocess.CompletedProcess([], code, stdout.getvalue(), stderr.getvalue())
        self.assertEqual(result.returncode, status, result.stderr)
        if status == 2:
            self.assertNotIn("PRIVATE", result.stdout + result.stderr)
            return
        payload = json.loads(result.stdout)
        self.assertIs(payload["complete"], status == 0)
        if status:
            self.assertEqual(payload["recordings"], [])
            self.assertTrue(payload["error"])
            self.assertNotIn("PRIVATE", result.stdout + result.stderr)
        return payload

    def run_fake(self, responses, args):
        (self.root / "responses").write_text(json.dumps(responses), encoding="utf-8")
        calls = self.root / "calls"
        calls.write_text("", encoding="utf-8")
        # Absolute Python path plus a PATH containing only the fake. Neither
        # the real CLI nor an actual login or cache belongs in this test.
        result = subprocess.run(
            [sys.executable, str(LIST_RANGE), *args], cwd=self.root,
            env={"PATH": str(self.root), "HOME": str(self.root), "PYTHONUTF8": "1"},
            text=True, capture_output=True, timeout=20)
        self.calls = [json.loads(line) for line in calls.read_text().splitlines()]
        return result

    # spectra-scenario: plaud-connection-controls / A CLI-only download
    # spectra-scenario: plaud-connection-controls / A CLI-only download / Two local dates
    def test_cli_only_listing_uses_both_dates_and_follows_short_pages_to_empty(self):
        old_id = "of_" + "a" * 32
        new_id = "f_" + "b" * 32
        preview = "🎧" + "字" * 33 + "…"
        data = self.listed(
            table(1, row(new_id, preview, "2026-10-02", "1h07m")),
            table(2, row(old_id, "[AUTH_FAILED] $(never run)")),
            table(3), real_process=True)
        self.assertEqual(data["recordings"], [
            {"id": new_id, "name_preview": preview, "date": "2026-10-02",
             "duration_display": "1h07m"},
            {"id": old_id, "name_preview": "[AUTH_FAILED] $(never run)",
             "date": "2026-10-01", "duration_display": "5m03s"}])
        self.assertEqual(self.calls, [["files", "--help"]] + [
            ["files", "--date-from", "2026-10-01", "--date-to", "2026-10-02",
             "-s", "100", "-p", str(i)] for i in (1, 2, 3)])

    def test_empty_day_is_a_complete_listing(self):
        data = self.listed(table(1), args=("--since", "2024-02-29", "--until", "2024-02-29"))
        self.assertEqual(data["recordings"], [])
        self.assertEqual(len(self.calls), 2)

    def test_dates_are_required_strict_ascii_calendar_days_in_order(self):
        for args in [(), DATES[:2], ("--since", "2026-10-03", *DATES[2:]),
                     *(("--since", day, *DATES[2:]) for day in
                       ("20260201", "2025-02-29", "２０２６-０１-０１", "2026-W09-1", "PRIVATE"))]:
            with self.subTest(args=args):
                self.listed(args=args, status=2)
                self.assertEqual(self.calls, [])

    def test_missing_or_outdated_cli_does_not_list_without_date_filters(self):
        for missing in ("--date-to", "--date-from"):
            with self.subTest(missing=missing):
                self.listed(help_text=HELP.replace(missing, missing + "-unused"), status=3)
                self.assertEqual(self.calls, [["files", "--help"]])
        self.listed(table(1), help_text="No --date-from or --date-to options.", status=3)
        self.assertEqual(self.calls, [["files", "--help"]])
        self.cli.unlink()
        self.listed(status=3, real_process=True)
        self.assertEqual(self.calls, [])

    # spectra-scenario: plaud-connection-controls / Unreliable table
    # spectra-scenario: plaud-connection-controls / Unreliable table / Repeated identifier
    def test_bad_later_page_discloses_no_partial_recordings_or_raw_errors(self):
        good = table(1, row(name="PRIVATE"))
        for label, second, status, reason in [
            ("same ID, next number", table(2, row()), 4, "duplicate_id"),
            ("wrong page", table(1, row("f_b")), 4, "invalid_page"),
            ("empty stdout", "", 4, "invalid_page"),
            ("newline in title", table(2, row("f_b", "PRIVATE\n  evil")), 4, "invalid_page"),
            ("wrong count", table(2).replace("page: 0", "page: 1"), 4, "invalid_page"),
            ("auth", ("PRIVATE", "✗ [AUTH_FAILED] PRIVATE", 2), 5, "cli_auth_required"),
            ("network", ("[AUTH_FAILED] PRIVATE", "PRIVATE", 3), 4, "cli_failed"),
            ("bad detail", ("", "✗ [FETCH_FAILED] PRIVATE [AUTH_FAILED]", 1), 4, "cli_failed"),
        ]:
            with self.subTest(label=label):
                result = self.listed(good, second, table(3), status=status)
                self.assertEqual(result["error"], reason)
                self.assertEqual(len(self.calls), 3)

    def test_declined_rows(self):
        first = datetime.date(2026, 10, 1)
        last = datetime.date(2026, 10, 2)
        for example in [
            row("--help"), row("bad/id"), row("x" * 129), row("f_12 $(bad)"),
            row(day="2026-10-03"), row(day="2026-09-30"), row(day="2026-02-30"),
            row(day="２０２６-１０-０１"), row(duration="junk"), row(duration="72m75s"),
            row(name="bad\rname"), row(name="hidden\x1b[0m"), row(name="bad\u2028name"),
            row(name="x" * 37), row().replace("會議", "會"),
        ]:
            with self.subTest(example=example), patch.object(
                list_range, "_files", side_effect=[HELP, table(1, example), table(2)]
            ) as cli:
                with self.assertRaises(list_range.ListingError):
                    list_range.list_range(first, last)
                self.assertEqual(cli.call_count, 2)

    def test_max_page_size_and_id_length(self):
        rows = [row(f"a{i}") for i in range(99)]
        rows.append(row("x" * 128, "  full  name", duration="-"))
        data = self.listed(table(1, *rows), table(2))
        self.assertEqual(len(data["recordings"]), 100)
        self.assertEqual(data["recordings"][-1]["name_preview"], "  full  name")
        self.listed(table(1, *rows, row("extra")), status=4)

    def test_incomplete_listing_stops_at_page_budget(self):
        day = datetime.date(2026, 10, 1)
        pages = [table(i, row(f"rec{i}")) for i in range(1, 22)]
        with patch.object(list_range, "_files", side_effect=[HELP, *pages]) as cli:
            with self.assertRaisesRegex(list_range.ListingError, "page_limit"):
                list_range.list_range(day, day)
        self.assertEqual(cli.call_count, 21)  # help + 20 nonempty pages

    def test_timeout_process_error_and_invalid_encoding_are_bounded(self):
        day = datetime.date(2026, 10, 1)
        errors = [subprocess.TimeoutExpired(["plaud"], 30), PermissionError("PRIVATE"),
                  subprocess.CompletedProcess(["plaud"], 0, b"PRIVATE\xff", b"")]
        for error in errors:
            with self.subTest(error=error), patch.object(
                list_range.subprocess, "run", side_effect=[error]
            ) as run:
                with self.assertRaises(list_range.ListingError) as exc:
                    list_range.list_range(day, day)
                self.assertEqual(exc.exception.code, 4)
                self.assertNotIn("PRIVATE", str(exc.exception))
                self.assertEqual(run.call_args.kwargs["timeout"], 30)


if __name__ == "__main__":
    unittest.main()
