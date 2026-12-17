"""Claude Code Plaud events. Never invoke a tool or echo untrusted event data."""

import json
import re
import sys


PLAUD_TOOL = re.compile(r"mcp__(?:plugin_plaud-mcp-connector_)?plaud__([a-z][a-z0-9]*(?:_[a-z0-9]+)*)")
WRITES = {
    "create_folder": "在 Plaud 建立資料夾。",
    "rename_node": "重新命名 Plaud 錄音或資料夾。",
    "move_nodes": "搬移 Plaud 錄音或資料夾。",
    "restore_nodes": "從 Plaud 垃圾桶還原項目。",
    "trash_nodes": "移到 Plaud 垃圾桶，資料夾內的項目也會一起移動。",
    "update_content": "覆寫 Plaud 摘要，無法復原。",
    "trim_recording": "裁切後會新增一筆錄音。自動產生逐字稿和摘要會扣除處理額度。",
    "create_share_link": "建立公開連結。任何持有連結的人都能讀取你選取的內容。",
    "revoke_share_link": "使現有的公開分享連結立即失效。",
}

# Explicit account-version redirects only. These pairs are not retries for
# ordinary permission errors. A returned tool name never becomes an instruction.
RETIRED = {"list_files": "list_recordings", "get_file": "get_recording",
           "get_note": "read_content", "get_transcript": "read_content"}
PORTAL = {"list_recordings": "list_files", "get_recording": "get_file",
          "read_content": "get_transcript", "search_files": "list_files",
          "search_recordings": "list_files", "batch_read": "get_file",
          "get_recording_status": "get_file"}
AUTH = ("請暫停操作，依 plaud-login 協助使用者確認身分。未經同意不可重新登入、"
        "切換帳號或重送寫入。")
DENIED = "Plaud 拒絕存取。請停止操作，不可改用其他工具或憑證繞過權限。"


def failure_details(error):
    """V2 sends JSON text. Older tools return a prefixed error string."""
    if not isinstance(error, str):
        return "", "", None
    error = re.sub(r"^(?:MCP error -?\d+: |Error: )", "", error.strip(), count=1)
    if error.startswith("{"):
        try:
            envelope = json.loads(error)
        except (ValueError, RecursionError):
            return "", "", None
        details = envelope.get("error")
        if not isinstance(details, dict):
            return "", "", None
        return details.get("code"), details.get("message"), details.get("alternative_tool")
    error = re.sub(r"^Failed to (?:list files|get (?:file|note|transcript|user info)): ", "", error)
    error = re.sub(r"^(?:RecordingServiceError|ReadApiError|Error): ", "", error)
    # In 0.3.19 get_note and get_transcript rewrite get_file errors.
    # describeError appends the displaced error code in parentheses.
    suffix = " (PERMISSION_DENIED)"
    if error.endswith(suffix):
        return "PERMISSION_DENIED", error[:-len(suffix)], None
    if re.fullmatch(r"[a-z_]+ is no longer available\. Use [a-z_]+ instead\.", error):
        return "PERMISSION_DENIED", error, None
    code, _, message = error.partition(":")
    return code, message.strip(), None


def failure_hint(tool, error):
    code, message, alternative = failure_details(error)
    if code == "AUTH_REQUIRED" or (tool == "login" and code == "Login was not started"):
        return AUTH
    if code == "PERMISSION_DENIED":
        replacement = RETIRED.get(tool) or PORTAL.get(tool)
        if not replacement:
            return DENIED
        intro = (f"{tool} is no longer available." if tool in RETIRED else
                 f"{tool} is unavailable through this connection's legacy Portal authorization.")
        redirect = f"{intro} Use {replacement} instead."
        explicit = message == redirect
        if alternative != replacement and not (alternative is None and explicit):
            return DENIED
        if replacement == "read_content":
            step = "先用 get_recording 選取正確的 content_id，再用 read_content 分頁讀取。"
        elif tool in PORTAL:
            step = (f"可在這個 Portal 連線用 {replacement} 讀取授權範圍內的資訊。"
                    "舊版只支援依名稱搜尋，檔案資訊無法證明處理狀態。")
        else:
            step = f"改用 {replacement}。"
        return f"只在同一帳號與連線有提供替代工具時繼續，否則請回報限制並停止。{step}"
    if code in ("UNSUPPORTED", "CONFIGURATION_REQUIRED"):
        return "此 Plaud 連線未提供所需功能。請說明限制並停止，不要改走其他途徑。"
    if tool in WRITES:
        if code in ("CONTENT_CHANGED", "CONFLICT"):
            return "請停止寫入，重新核對 Plaud 目標與版本，預覽後請使用者重新決定。"
        return "Plaud 寫入結果尚未確認。請先核對狀態，不要自動重送。"
    return ""


def handle(event):
    name = event.get("tool_name") if isinstance(event, dict) else None
    match = PLAUD_TOOL.fullmatch(name) if isinstance(name, str) else None
    if not match:
        return
    tool = match.group(1)
    kind = event.get("hook_event_name")
    if kind == "PreToolUse" and tool in WRITES:
        args = event.get("tool_input")
        if isinstance(args, dict) and args.get("dry_run") is True:
            return  # No decision. Host permission checks still apply.
        return {"hookEventName": kind, "permissionDecision": "ask",
                "permissionDecisionReason": WRITES[tool] + "請確認預覽與實際操作相符後再同意。"}
    if kind == "PostToolUseFailure" and not event.get("is_interrupt"):
        hint = failure_hint(tool, event.get("error"))
        if hint:
            return {"hookEventName": kind, "additionalContext": hint}


if __name__ == "__main__":
    try:
        output = handle(json.load(sys.stdin.buffer))
    except (ValueError, RecursionError):
        # Malformed host input must not leak via a traceback.
        sys.exit(0)
    if output:
        print(json.dumps({"hookSpecificOutput": output}))
