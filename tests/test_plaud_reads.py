"""Cross-check the read instructions against the tools and the commands they invoke.

No real CLI, credential or recording is involved. The identifiers are from the
0.3.19 tool schemas. Agreement between skills cannot prove an account's grant.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent


def skill(name):
    return (ROOT / "skills" / f"plaud-{name}" / "SKILL.md").read_text(encoding="utf-8")


class TestReadContracts(unittest.TestCase):
    def test_retired_tool_replacements_reach_all_their_callers(self):
        # Account-specific substitutes in the 0.3.19 local MCP server.
        routes = {
            "list_files": (("list_recordings", "search_files"), ("to-srt", "download")),
            "get_file": (("get_recording", "include_downloads", "download_available",
                          "download_url", "presigned_url"), ("download-audio",)),
            "get_transcript": (("get_recording", "read_content", "content_id"),
                               ("download", "to-srt", "outline")),
            "get_note": (("get_recording", "read_content", "content_id", "SUMMARY"),
                         ("download", "search")),
        }
        for old, (replacement, callers) in routes.items():
            for caller in callers:
                with self.subTest(legacy=old, skill=caller):
                    terms = set(re.findall(r"\b[\w-]+\b", skill(caller)))
                    required = {old, *replacement, "Portal", "PERMISSION_DENIED",
                                "AUTH_REQUIRED", "plaud-login"}
                    self.assertFalse(required - terms, f"missing {required - terms}")

    # spectra-scenario: plaud-connection-controls / Partial or changing content
    # spectra-scenario: plaud-connection-controls / Partial or changing content / Changed object
    def test_content_selection_and_continuation_match_between_skills(self):
        common = {"object_id", "content_id", "next_cursor", "CONTENT_CHANGED",
                  "INVALID_CURSOR", "expected_version"}
        for caller, kinds in {
            "download": {"TRANSCRIPT", "transaction", "SUMMARY"},
            "to-srt": {"TRANSCRIPT", "transaction", "POLISHED_TRANSCRIPT", "transaction_polish"},
            "outline": {"OUTLINE", "outline"},
            "search": {"SUMMARY"},
        }.items():
            with self.subTest(skill=caller):
                terms = set(re.findall(r"\b[\w-]+\b", skill(caller)))
                self.assertFalse((common | kinds) - terms, (common | kinds) - terms)

    # spectra-scenario: plaud-connection-controls / Unknown task state
    # spectra-scenario: plaud-connection-controls / Unknown task state / No visible transcript
    def test_no_transcript_is_visible_to_the_search_reader(self):
        report = (ROOT / "skills/plaud-download/report_template.txt").read_text()
        self.assertIn("plaud-download-audio", report)
        self.assertIn("nothing is written to Plaud", " ".join(report.split()))
        self.assertIn(report.replace("skipped 9", "skipped N").splitlines()[0], skill("search"))
        for caller in ("search", "download"):
            with self.subTest(skill=caller):
                fields = set(re.findall(r"\b[\w-]+\b", skill(caller)))
                self.assertTrue({"get_recording_status", "processing_state", "unknown"} <= fields)

    def test_date_command_preserves_both_date_bounds(self):
        cmd = next((line for line in skill("download").splitlines()
                    if line.startswith("python3 ") and "list_range.py" in line), None)
        self.assertIsNotNone(cmd)
        self.assertEqual(["python3", "${CLAUDE_PLUGIN_ROOT}/scripts/list_range.py",
                          "--since", "YYYY-MM-DD", "--until", "YYYY-MM-DD"], shlex.split(cmd))

    def test_outline_cache_lookup_cannot_contact_the_cli_on_a_miss(self):
        # Run the actual block that an offline or MCP caller is told to use.
        steps = skill("outline").split("**MCP or offline.**", 1)[1]
        blocks = re.findall(r"```bash\n(.*?)```", steps, re.S)
        lookup, = [b for b in blocks if "show --kind outline" in b]
        with tempfile.TemporaryDirectory() as home:
            folder = Path(home)
            (folder / "python3").symlink_to(sys.executable)
            cli = folder / "plaud"
            cli.write_text("#!/bin/sh\necho called > contacted\n")
            cli.chmod(0o700)
            result = subprocess.run(
                ["/bin/sh", "-c", lookup.replace("<id>", "f_12")], cwd=folder,
                env={"PATH": home, "HOME": home, "CLAUDE_PLUGIN_ROOT": str(ROOT),
                     "PLAUD_CACHE_DIR": str(folder / "cache")},
                text=True, capture_output=True, timeout=10)
            self.assertFalse((folder / "contacted").exists())
            self.assertIn("has no cached outline", result.stderr)
            self.assertNotEqual(result.returncode, 0)

    def test_complete_mcp_example_actually_yields_a_complete_cache_entry(self):
        # A non-null cursor in an example claiming completion downgrades
        # the copy, so a later request will fetch it again.
        example = re.search(r"```json\n(.*?)```", skill("download"), re.S)
        payload = json.loads(example.group(1))
        with tempfile.TemporaryDirectory() as home:
            incoming = Path(home) / "incoming/f_12.json"
            incoming.parent.mkdir()
            incoming.write_text(json.dumps(payload), encoding="utf-8")
            args = [sys.executable, str(ROOT / "scripts/cache.py")]
            env = {"HOME": home, "PLAUD_CACHE_DIR": str(Path(home) / "cache")}
            subprocess.run([*args, "put", "--id", "f_12", "--json", str(incoming)],
                           capture_output=True, env=env, check=True, timeout=10)
            completed = subprocess.run([*args, "status", "--ids-only"], env=env,
                                       capture_output=True, text=True, check=True, timeout=10)
            self.assertEqual("f_12", completed.stdout.strip())


class TestFetchGuidance(unittest.TestCase):
    def fetch(self, rec_id, *, logged_out=False):
        with tempfile.TemporaryDirectory() as home:
            if logged_out:
                fake = Path(home) / "plaud"
                fake.write_text("#!/bin/sh\necho '[AUTH_FAILED]' >&2\nexit 2\n")
                fake.chmod(0o700)
            return subprocess.run(
                [sys.executable, str(ROOT / "scripts/fetch_one.py"), f"--id={rec_id}"],
                env={"HOME": home, "PATH": home, "PLAUD_CACHE_DIR": str(Path(home) / "cache")},
                capture_output=True, text=True, timeout=20,
            )

    def test_no_cli_offers_the_route_matching_the_account(self):
        for rec_id in ("f_a0", "of_a0", "A.b-_" + "0" * 123):
            with self.subTest(rec_id=rec_id):
                result = self.fetch(rec_id)
                self.assertEqual(3, result.returncode, result.stderr)
                for tool in ("get_recording", "read_content", "get_transcript"):
                    self.assertIn(tool, result.stderr)

    def test_unsafe_ids_are_rejected_before_any_auth_check(self):
        for rec_id in ("--help", "x/y", "a'b", "x$(echo)", "f_é", ".a", "f" * 129):
            with self.subTest(rec_id=rec_id):
                self.assertEqual(2, self.fetch(rec_id).returncode)

    def test_cli_auth_failure_has_cli_specific_recovery(self):
        result = self.fetch("f_12", logged_out=True)
        self.assertEqual(5, result.returncode)
        self.assertIn("plaud-login", result.stderr)
        self.assertIn("plaud login", result.stderr)
        self.assertNotIn("plaud-mcp login", result.stderr)


class TestAudioCommand(unittest.TestCase):
    """Exercise the command the skill gives the host, using two local stubs."""

    def download(self, reply, *, http="200", shell="/bin/bash"):
        body = skill("download-audio").split("## Fetching", 1)[1]
        block = re.search(r"```bash\n(.*?)```", body, re.S).group(1)
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        root = Path(home.name)
        for name, script in {
            "plaud": 'printf "%s\\n" "$REPLY"',
            "curl": """touch "$HOME/contact"
                case "$*" in *secret*) exit 71 ;; esac
                read -r line || exit 72
                [ "$line" = "url = \\"$REPLY\\"" ] || exit 73
                while [ "$1" != "-o" ]; do [ "$#" -gt 0 ] || exit 74; shift; done
                printf sample > "$2"
                printf "%s" "$HTTP"
            """,
        }.items():
            fake = root / name
            fake.write_text("#!/bin/sh\n" + script)
            fake.chmod(0o700)
        result = subprocess.run(
            [shell, "-xc", block.replace("<file_id>", "f_1")],
            env={"HOME": home.name, "PATH": f"{home.name}:/usr/bin:/bin",
                 "HTTP": http, "REPLY": reply, "PLAUD_CACHE_DIR": str(root / "cache")},
            cwd=home.name, text=True, capture_output=True, timeout=10)
        self.assertNotIn("secret", result.stdout + result.stderr)
        return result, root

    def test_private_link_off_command_line_and_audio_saved(self):
        shells = ["/bin/bash"]
        if Path("/bin/zsh").is_file():
            shells.append("/bin/zsh")
        for shell in shells:
            with self.subTest(shell=shell):
                result, root = self.download("https://example.invalid/file.ogg?signature=secret",
                                             shell=shell)
                self.assertEqual(0, result.returncode, result.stderr)
                self.assertEqual(b"sample", (root / "cache/audio/f_1.ogg").read_bytes())

    def test_partial_or_refused_download_is_not_published(self):
        result, root = self.download("https://example.invalid/file.ogg?signature=secret", http="403")
        self.assertNotEqual(0, result.returncode)
        self.assertFalse(list((root / "cache/audio").glob("*")))

    def test_ambiguous_link_never_reaches_downloader(self):
        for bad in ('https://example.invalid/a"b', 'https://a.invalid/\nhttps://b.invalid/'):
            with self.subTest(reply=bad):
                result, root = self.download(bad)
                self.assertNotEqual(0, result.returncode)
                self.assertFalse((root / "contact").exists())


if __name__ == "__main__":
    unittest.main()
