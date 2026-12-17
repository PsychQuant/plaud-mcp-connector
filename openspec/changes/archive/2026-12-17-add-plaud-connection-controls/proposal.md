## Why

Plaud Connector 0.13.0 的說明仍指定舊版讀取工具。升級帳號可能把工具停用當成授權過期，使用者也無法判斷目前能否查詢處理狀態或整理錄音。官方 MCP 0.3.19 已提供這些操作，實際可用性取決於工具清單與授權。

## What Changes

- 加入登入與連線檢查，區分 MCP 與選用的 CLI，對明確的工具替代、授權失效與權限不足分別處理。預設不開啟登入視窗或請求寫入權限。
- 六個既有技能依帳號能力使用新版和舊版讀取方式，處理錄音識別碼、時間、分頁、檔案下載與沒有逐字稿的情形。允許已登入的 CLI 單獨列出指定日期範圍。
- 加入錄音管理技能，先查資料夾、節點版本與處理狀態，依使用者已啟用的官方寫入工具預覽變更，確認後才執行。輔以 Claude Code 工具呼叫前後的檢查。
- 同步更新外掛與市集版本、說明及網站原始碼，將使用實際帳號才可驗證的部分列為後續驗收項目。

## Capabilities

### New Capabilities

- `plaud-connection-controls`: 依連線現況選擇讀取工具、協助重新登入、查詢可用操作，透過官方介面預覽與確認錄音管理動作。

## Impact

- 新增 scripts/connection.py、scripts/list_range.py、hooks/plaud-tools.py、skills/plaud-login/SKILL.md、skills/plaud-manage/SKILL.md 與對應的離線測試。
- 更新 hooks/hooks.json、skills/ 下既有操作說明、scripts/fetch_one.py 的提示與 tests/ 中對應的行為驗證。
- 更新 README.md、docs/official-surface.md、docs/naming.md、site/index.html、.claude-plugin/plugin.json 與 .claude-plugin/marketplace.json。
- 沿用 .mcp.json 的官方伺服器、既有快取格式與 Python 標準函式庫。
