#!/usr/bin/env python3
"""依本機時區列出指定範圍的 Plaud 錄音，含首尾兩天。只列檔，不下載。

結束碼 0 表示清單已到空頁，2 表示日期參數有誤，3 表示缺少 CLI 或日期
篩選功能，4 表示無法驗證完整清單，5 表示需要重新登入 CLI。
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import subprocess

from fetch_one import ID_RE

MAX_PAGES = 20
PAGE_SIZE = 100
HEADER = f"  {'ID':34}  {'NAME':36}  {'DATE':12}  DURATION"
RULER = "  " + "─" * 98
DURATION = r"(?:-|[1-9][0-9]*h[0-5][0-9]m|[1-5]?[0-9]m[0-5][0-9]s|[1-5]?[0-9]s)"


class ListingError(Exception):
    def __init__(self, reason: str, code: int = 4):
        super().__init__(reason)
        self.code = code


def _day(text: str) -> datetime.date:
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
        raise ValueError
    return datetime.date.fromisoformat(text)


def _files(*args: str) -> str:
    # 避免將彩色控制碼或互動提示帶進資料表。
    try:
        result = subprocess.run(
            ["plaud", "files", *args], stdin=subprocess.DEVNULL,
            capture_output=True, timeout=30, env={**os.environ, "FORCE_COLOR": "0"})
    except FileNotFoundError:
        raise ListingError("cli_missing", 3) from None
    except subprocess.TimeoutExpired:
        raise ListingError("cli_timeout") from None
    except OSError:
        raise ListingError("cli_failed") from None
    if result.returncode:
        # 錄音名稱也可能含此字樣，僅辨識失敗指令的標準錯誤。
        code = re.search(r"^(?:✗ )?\[([A-Z_]+)\]", result.stderr.decode(errors="replace"), re.M)
        if code and code[1] == "AUTH_FAILED":
            raise ListingError("cli_auth_required", 5)
        raise ListingError("cli_failed")
    try:
        return result.stdout.decode("utf-8")
    except UnicodeDecodeError:
        raise ListingError("invalid_encoding") from None


def _row(line: str, since: datetime.date, until: datetime.date) -> dict:
    # 0.3.15 的 ID 只會補到至少 34 格。名稱才是固定 36 個 UTF-16 單位，
    # 且可能包含連續空白，從右邊找日期與長度才能保留這些名稱。
    rec_id = line[2:].partition(" ")[0]
    if not ID_RE.fullmatch(rec_id):
        raise ListingError("invalid_id")
    prefix = f"  {rec_id:34}  "
    fields = re.fullmatch(r"(.{1,36})  (.{10})    (" + DURATION + ")", line[len(prefix):])
    if not line.startswith(prefix) or fields is None:
        raise ListingError("invalid_row")
    name, day, duration = fields.groups()
    if len(name.encode("utf-16-le")) != 72 or re.search(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]", name):
        raise ListingError("invalid_name")
    # 部分區域會忽略日期篩選，且服務端篩選的 created_at_show 與表格的
    # created_at 可能不同。日期不符時不能把這一頁當成指定範圍的結果。
    try:
        date = _day(day)
    except ValueError:
        raise ListingError("invalid_date") from None
    if not since <= date <= until:
        raise ListingError("date_out_of_range")
    return {"id": rec_id, "name_preview": name.rstrip(" "), "date": day,
            "duration_display": duration}


def _page(text: str, number: int) -> list[str]:
    lines = text.strip("\n").split("\n")
    count = re.fullmatch(r"Files on this page: ([0-9]{1,3})", lines[0])
    if (not count or lines[1:4] != ["", HEADER, RULER]
            or lines[-2:] != ["", f"Page {number}"]
            or len(lines) - 6 != int(count[1]) or int(count[1]) > PAGE_SIZE):
        raise ListingError("invalid_page")
    return lines[4:-2]


def list_range(since: datetime.date, until: datetime.date) -> list[dict]:
    help_text = _files("--help")
    flags = set(re.findall(r"^[ \t]*(--date-(?:from|to))[ \t]+<date>(?=\s|$)", help_text, re.M))
    if not {"--date-from", "--date-to"} <= flags:
        raise ListingError("date_filters_unavailable", 3)
    records = []
    seen = set()
    for number in range(1, MAX_PAGES + 1):
        text = _files("--date-from", since.isoformat(), "--date-to", until.isoformat(),
                      "-s", str(PAGE_SIZE), "-p", str(number))
        page = _page(text, number)
        if not page:
            return records
        for line in page:
            record = _row(line, since, until)
            if record["id"] in seen:
                raise ListingError("duplicate_id")
            seen.add(record["id"])
            records.append(record)
    raise ListingError("page_limit")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--since", required=True, metavar="YYYY-MM-DD")
    parser.add_argument("--until", required=True, metavar="YYYY-MM-DD")
    args = parser.parse_args()
    try:
        since, until = _day(args.since), _day(args.until)
    except ValueError:
        parser.error("請輸入有效日期，格式為 YYYY-MM-DD")
    if since > until:
        parser.error("--since 不得晚於 --until")
    try:
        records = list_range(since, until)
    except ListingError as exc:
        print(json.dumps({"complete": False, "recordings": [], "error": str(exc)}))
        return exc.code
    print(json.dumps({"complete": True, "recordings": records}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
