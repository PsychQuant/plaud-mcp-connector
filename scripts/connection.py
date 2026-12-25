#!/usr/bin/env python3
"""Check the Plaud tools or direct a user to an interactive login."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys

COMMANDS = {"mcp": "npx -y @plaud-ai/mcp@latest login", "cli": "plaud login"}
# A new Terminal shell need not inherit the host's configuration. Do not
# silently select a different account environment or copy secrets into argv.
AUTH_SETTINGS = (
    "PLAUD_SCOPES", "PLAUD_DEVKITS_URL", "PLAUD_API_BASE", "PLAUD_READ_API_BASE",
    "PLAUD_AUTH_URL", "PLAUD_TOKEN_URL", "PLAUD_REFRESH_URL", "PLAUD_CLIENT_ID",
    "PLAUD_CLI_CLIENT_ID", "PLAUD_MCP_CLIENT_ID", "PLAUD_CLIENT_SECRET",
    "PLAUD_ENV", "PLAUD_REGION",
)


def check_cli(binary: str) -> str:
    """Use the official CLI's exit status. Never collect account details."""
    try:
        result = subprocess.run(
            [binary, "me"], stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15,
        )
    except FileNotFoundError:
        return "missing"
    except subprocess.TimeoutExpired:
        return "timeout"
    except OSError:
        return "error"
    return {0: "connected", 2: "auth_required", 3: "unreachable",
            4: "timeout"}.get(result.returncode, "error")


def open_terminal(target: str) -> bool:
    """Request an interactive Terminal window. This cannot verify a login."""
    if sys.platform != "darwin" or any(os.environ.get(key) for key in AUTH_SETTINGS):
        return False
    # Only these two constants can reach AppleScript. No keystrokes, pasted
    # tokens, session data, custom command or working directory from the caller.
    script = ('tell application "Terminal"\n'
              f'    do script "{COMMANDS[target]}"\n'
              '    activate\n'
              'end tell')
    try:
        result = subprocess.run(
            ["/usr/bin/osascript", "-e", script], stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def report(check: bool) -> int:
    binary = shutil.which("plaud")
    cli = "missing" if binary is None else check_cli(binary) if check else "unchecked"
    # These are launch settings only. The active host can have a different
    # environment and only Plaud can verify the current grant.
    scopes = os.environ.get("PLAUD_SCOPES", "").split()
    enabled = os.environ.get("PLAUD_WRITE_TOOLS_ENABLED", "").strip().lower()
    result = {
        "cli": cli,
        "mcp": "check_in_host",
        "npx_available": shutil.which("npx") is not None,
        "write_tools_enabled": enabled in {"1", "true", "yes", "on"},
        "requested_write_scopes": sorted({"files-write", "share-write"}.intersection(scopes)),
    }
    if cli == "auth_required":
        result["next"] = COMMANDS["cli"]
    print(json.dumps(result))
    if not check or cli == "connected":
        return 0
    return {"missing": 3, "auth_required": 5}.get(cli, 4)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="action", required=True)
    status = commands.add_parser("status", help="Inspect local tools", allow_abbrev=False)
    status.add_argument("--check-cli", action="store_true",
                        help="Run plaud me without displaying its output")
    login = commands.add_parser("login", help="Show an interactive sign-in command",
                                allow_abbrev=False)
    login.add_argument("target", choices=COMMANDS)
    login.add_argument("--terminal", action="store_true",
                       help="Ask macOS Terminal to start the selected login")
    args = parser.parse_args()
    if args.action == "login":
        opened = args.terminal and open_terminal(args.target)
        print(json.dumps({"command": COMMANDS[args.target], "terminal_opened": opened}))
        return 4 if args.terminal and not opened else 0
    return report(args.check_cli)


if __name__ == "__main__":
    raise SystemExit(main())
