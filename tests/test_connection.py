"""Connection checks use a fake CLI. No account, network, keychain or desktop."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/connection.py"


class ConnectionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        self.env = {"HOME": directory.name, "PATH": directory.name, "PYTHONUTF8": "1"}
        self.calls = self.home / "calls"

    def fake(self, name, code=0):
        executable = self.home / name
        executable.write_text(
            '#!/bin/sh\n'
            'echo "$0 $*" >> "$HOME/calls"\n'
            'echo "PRIVATE email and account"\n'
            'echo "PRIVATE debug info and [AUTH_FAILED]" >&2\n'
            f'exit {code}\n'
        )
        executable.chmod(0o700)

    def invoke(self, *args, code=0):
        proc = subprocess.run([sys.executable, str(SCRIPT), *args], env=self.env,
                              capture_output=True, text=True, timeout=10)
        self.assertEqual(proc.returncode, code, proc.stderr)
        self.assertNotIn("PRIVATE", proc.stdout + proc.stderr)
        self.assertNotIn(str(self.home), proc.stdout + proc.stderr)
        return json.loads(proc.stdout)

    def test_status_never_logs_in_or_contacts_plaud(self):
        self.fake("npx")
        self.fake("plaud")
        result = self.invoke("status")
        self.assertEqual(result["cli"], "unchecked")
        self.assertEqual(result["mcp"], "check_in_host")
        self.assertIs(result["npx_available"], True)
        self.assertIs(result["write_tools_enabled"], False)
        self.assertEqual(result["requested_write_scopes"], [])
        self.assertFalse(self.calls.exists())

    def test_missing_optional_cli_does_not_imply_mcp_disconnected(self):
        result = self.invoke("status")
        self.assertFalse(result["npx_available"])
        self.assertEqual(result["cli"], "missing")
        result = self.invoke("status", "--check-cli", code=3)
        self.assertEqual(result["mcp"], "check_in_host")
        self.assertEqual(result["cli"], "missing")

    # spectra-scenario: plaud-connection-controls / CLI authentication expires independently
    # spectra-scenario: plaud-connection-controls / CLI authentication expires independently / CLI exit 2
    def test_cli_me_is_explicit_private_and_distinguishes_exit_codes(self):
        for rc, status, code in [(0, "connected", 0), (2, "auth_required", 5),
                                 (3, "unreachable", 4), (4, "timeout", 4),
                                 (1, "error", 4), (42, "error", 4)]:
            with self.subTest(rc=rc):
                self.fake("plaud", rc)
                result = self.invoke("status", "--check-cli", code=code)
                self.assertEqual(result["cli"], status)
                self.assertEqual(result["mcp"], "check_in_host")
                if code == 5:
                    self.assertEqual(result["next"], "plaud login")
                else:
                    self.assertNotIn("next", result)
        self.assertEqual(self.calls.read_text().splitlines(), [f"{self.home}/plaud me"] * 6)

    def test_write_settings_are_requests_and_never_echo_arbitrary_values(self):
        self.env.update(PLAUD_WRITE_TOOLS_ENABLED=" YeS ",
                        PLAUD_SCOPES="files-all share-write PRIVATE files-write")
        result = self.invoke("status")
        self.assertTrue(result["write_tools_enabled"])
        self.assertEqual(result["requested_write_scopes"], ["files-write", "share-write"])
        self.assertEqual(result["mcp"], "check_in_host")
        self.env.update(PLAUD_WRITE_TOOLS_ENABLED="enabled", PLAUD_SCOPES="other-files-write")
        self.assertFalse(self.invoke("status")["write_tools_enabled"])
        self.assertEqual(self.invoke("status")["requested_write_scopes"], [])

    def test_login_without_terminal_only_prints_interactive_commands(self):
        self.fake("npx")
        self.fake("plaud")
        self.assertEqual(self.invoke("login", "mcp")["command"], "npx -y @plaud-ai/mcp@latest login")
        self.assertEqual(self.invoke("login", "cli")["command"], "plaud login")
        self.assertFalse(self.calls.exists())

    def test_a_timeout_is_not_a_request_to_reauthenticate(self):
        from scripts import connection
        with patch.object(connection.subprocess, "run",
                          side_effect=subprocess.TimeoutExpired(["plaud", "me"], 15)) as mock:
            self.assertEqual(connection.check_cli("/test/plaud"), "timeout")
            mock.assert_called_once()
            self.assertEqual(mock.call_args.kwargs["stdin"], subprocess.DEVNULL)
            self.assertGreater(mock.call_args.kwargs["timeout"], 0)

    def test_opening_terminal_uses_only_a_fixed_interactive_command(self):
        from scripts import connection
        with patch.dict(os.environ, {"PRIVATE": "never interpolate me"}, clear=True), \
                patch.object(connection.sys, "platform", "darwin"), \
                patch.object(connection.subprocess, "run") as run:
            run.return_value.returncode = 0
            for target, expected in [("mcp", "npx -y @plaud-ai/mcp@latest login"),
                                     ("cli", "plaud login")]:
                with self.subTest(target=target):
                    run.reset_mock()
                    self.assertTrue(connection.open_terminal(target))
                    run.assert_called_once()
                    argv = run.call_args.args[0]
                    self.assertEqual(argv[:2], ["/usr/bin/osascript", "-e"])
                    self.assertIn(f'do script "{expected}"', argv[2])
                    self.assertNotIn("keystroke", argv[2])
                    self.assertNotIn("PRIVATE", argv[2])
                    self.assertFalse(run.call_args.kwargs.get("shell"))
            run.return_value.returncode = 1
            self.assertFalse(connection.open_terminal("cli"))
            run.side_effect = OSError("PRIVATE")
            self.assertFalse(connection.open_terminal("mcp"))

    def test_non_mac_and_custom_auth_environments_keep_login_in_the_existing_terminal(self):
        from scripts import connection
        with patch.object(connection.subprocess, "run") as run:
            with patch.object(connection.sys, "platform", "linux"):
                self.assertFalse(connection.open_terminal("mcp"))
            with patch.object(connection.sys, "platform", "darwin"), \
                    patch.dict(os.environ, {"PLAUD_SCOPES": "files-all files-write"}):
                self.assertFalse(connection.open_terminal("mcp"))
            run.assert_not_called()

    def test_terminal_login_in_a_custom_environment_offers_the_manual_command(self):
        self.env.update(PLAUD_SCOPES="files-write PRIVATE")
        self.fake("npx")
        result = self.invoke("login", "mcp", "--terminal", code=4)
        self.assertFalse(result["terminal_opened"])
        self.assertEqual(result["command"], "npx -y @plaud-ai/mcp@latest login")
        self.assertFalse(self.calls.exists())

    def test_the_recovery_skill_matches_the_hook_and_actual_subcommands(self):
        from scripts import connection
        # Locate the skill through a simulated tool failure, exactly as a host would.
        event = {"hook_event_name": "PostToolUseFailure", "tool_name": "mcp__plaud__get_file",
                 "error": "AUTH_REQUIRED"}
        result = subprocess.run([sys.executable, "-I", str(ROOT / "hooks/plaud-tools.py")],
                                input=json.dumps(event), capture_output=True, text=True,
                                timeout=8, check=True)
        hint = json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
        skill_name = re.search(r"plaud-[a-z-]+", hint).group()
        skill = ROOT / "skills" / skill_name / "SKILL.md"
        self.assertTrue(skill.is_file(), f"hook points to missing {skill_name}")
        guide = skill.read_text(encoding="utf-8")
        for command in connection.COMMANDS.values():
            self.assertIn(f"`{command}`", guide)
        examples = [shlex.split(line)[2:] for line in guide.splitlines()
                    if line.startswith('python3 "${CLAUDE_PLUGIN_ROOT}/scripts/connection.py" ')]
        self.assertIn(["status"], examples)
        self.assertIn(["status", "--check-cli"], examples)
        self.assertIn(["login", "mcp", "--terminal"], examples)
        self.assertIn(["login", "cli", "--terminal"], examples)


class PluginDistributionTests(unittest.TestCase):
    # spectra-scenario: plaud-connection-controls / Inspect an installation
    # spectra-scenario: plaud-connection-controls / Inspect an installation / Matching manifests
    def test_manifests_ship_the_controls_under_the_same_new_version(self):
        manifest = ROOT / ".claude-plugin"
        plugin = json.loads((manifest / "plugin.json").read_text())
        marketplace = json.loads((manifest / "marketplace.json").read_text())
        entry, = [p for p in marketplace["plugins"] if p["name"] == plugin["name"]]
        self.assertEqual(entry["version"], plugin["version"])
        self.assertGreaterEqual(tuple(map(int, plugin["version"].split("."))), (0, 14, 0))
        for metadata in (plugin, entry):
            self.assertIn("recording-management", metadata["keywords"])
            self.assertIn("connection", metadata["keywords"])

    def test_login_and_the_bundled_stdio_server_agree_and_writes_are_opt_in(self):
        from scripts import connection
        server = json.loads((ROOT / ".mcp.json").read_text())["mcpServers"]["plaud"]
        self.assertEqual([server["command"], *server["args"], "login"],
                         shlex.split(connection.COMMANDS["mcp"]))
        for variable in ("PLAUD_WRITE_TOOLS_ENABLED", "PLAUD_SCOPES"):
            self.assertNotIn(variable, server.get("env", {}))

    def test_each_shipped_skill_is_discoverable_in_the_user_and_intent_guides(self):
        for name in ("README.md", "docs/naming.md"):
            doc = (ROOT / name).read_text(encoding="utf-8")
            listed = set(re.findall(r"`(plaud-[a-z0-9-]+)`", doc))
            shipped = {p.parent.name for p in (ROOT / "skills").glob("*/SKILL.md")}
            self.assertFalse(shipped - listed, f"{name} is missing {shipped - listed}")
