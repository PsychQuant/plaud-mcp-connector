---
name: plaud-login
description: |
  檢查 Plaud 連線、登入、重新授權、確認帳號或登出。處理「為什麼 MCP 通了還要登入」、
  「現在能改名嗎」、AUTH_REQUIRED、CLI AUTH_FAILED 和使用者無法在背景確認登入的情況。
  Check Plaud connection status, sign in or out, recover an expired session,
  or explain which MCP permissions and CLI features are available.
argument-hint: "[status | login | logout] [mcp | cli]"
---

# Plaud 連線與授權

先分清楚使用者想查狀態、登入，還是撤銷授權。未指定動作時只查狀態。
讀取錄音的請求不代表同意登入、換帳號或擴大權限。不要要求貼上權杖、
連結或驗證碼，不讀取憑證檔，不代填登入確認。

## 檢查狀態

先檢查本機工具。這一步不連網，也不啟動第二個 MCP 伺服器。

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/connection.py" status
```

- **MCP** 的 `check_in_host` 表示還要向目前用戶端查證。只選使用者指定的連線。
  檢查外掛前綴 `mcp__plugin_plaud-mcp-connector_plaud__` 或官方註冊的
  `mcp__plaud__`。若同時有兩組，先釐清要用哪一組，不混用清單或授權。
  看不到工具時回報「用戶端未載入」，檢查安裝及重新載入，不能直接推論已登出。
- **只問本機設定** 就停在這裡。查詢 MCP 身分時，在選定的連線用 `get_current_user`，
  只摘要必要的帳號或工作區辨識資訊，不貼出整份回覆。取主機可見清單與回覆中
  `available_tools`（若有）的交集。能取得身分不保證能讀特定錄音或執行寫入。
- **CLI** 使用另一份登入。只有使用者要求確認 CLI 或需要它下載時才執行以下檢查。
  `plaud me` 的帳號明細會被捨棄，成功只表示 CLI 認證通過。要跨介面使用同一筆錄音，
  先請使用者在本機核對兩邊身分與工作區。

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/connection.py" status --check-cli
```

| CLI 結果 | 處理方式 |
|---|---|
| `unchecked`、`missing` | 尚未檢查或找不到 CLI。MCP 仍可單獨使用。 |
| `connected` | CLI 回報成功。不要推定 MCP 同樣有效。 |
| `auth_required`（退出碼 5） | 說明 CLI 需要自己的登入。 |
| `unreachable`、`timeout`、`error`（退出碼 4） | 回報連線或執行失敗，不啟動登入。 |

回報時分列 **MCP 身分與工作區、CLI 狀態、可用的讀取方式、寫入限制、下一步**。
只列跟使用者要求相關的資訊。不要為了確認權限試寫資料。

## 選擇工具

- 升級後的 identity 連線優先用 `list_recordings`、`get_recording`、`read_content`。
  舊版 Portal 用 `list_files`、`get_file`、`get_transcript`、`get_note`。
  清單可能同時列出兩組。只在伺服器明示版本替代時，依 `error.alternative_tool`
  或明確的停用訊息，在同一授權內換用可見的對應工具一次，內容須先查清單取得 `content_id`。
- 一般的 `PERMISSION_DENIED` 代表拒絕存取，停止受影響的操作，不改用另一份登入。
  `UNSUPPORTED` 和 `CONFIGURATION_REQUIRED` 分別回報功能或設定限制。
- `write_tools_enabled` 和 `requested_write_scopes` 只描述這個程序看到的環境變數。
  使用者端、執行中的 MCP 及其現有授權可能不同。工具未列出或缺少權限時先停止，
  需要說明設定時參考外掛 README 的寫入選項。檔案操作需要 `files-write`，
  公開連結需要 `share-write`。已獲授權且使用者要變更資料時才交給 `plaud-manage`。

## 連線失效與重新登入

MCP 回 `AUTH_REQUIRED` 或 401 時暫停讀取，說明可能是授權失效或尚未確認身分。
CLI 回 `[AUTH_FAILED]` 時只處理 CLI。如果使用者已明確要求登入，就直接協助該次登入。
若只是操作途中遇到錯誤，先取得重新登入的同意。

1. 遠端 MCP 使用主機的 OAuth 重新連線介面。對本機 MCP，主機支援確認時呼叫
   `login` 一次，由使用者確認及完成瀏覽器授權。使用者拒絕就停止。
2. 本機主機無法顯示確認時，提供互動式終端機指令 `npx -y @plaud-ai/mcp@latest login`。
   若已安裝該執行檔也可用 `plaud-mcp login`。CLI 則使用 `plaud login`。
   不可用管線輸入、模擬按鍵或自動重試。一次只進行一個登入，以免占用相同的回呼連接埠。
3. 在 macOS，若使用者要你協助開啟互動視窗，依選定的介面只執行以下一行。
   第一行適用 MCP，第二行適用 CLI，兩者不可一起執行。

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/connection.py" login mcp --terminal
```

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/connection.py" login cli --terminal
```

4. `terminal_opened` 只表示已請 Terminal 開啟視窗。若回傳 false 或逾時，先確認有沒有
   視窗，避免重複開啟。有自訂授權設定或非 macOS 時，請在原本已設定的互動終端機
   使用回傳的 `command`。等使用者完成。外部登入後須重新啟動本機 MCP 或用戶端。
5. 用同一連線的 `get_current_user` 或 CLI 檢查重新驗證。若身分或工作區改變，清除
   本次選取與游標，確認目標及快取位置後再繼續。若身分相符，只重試原本的讀取一次。
   再失敗就停止。任何寫入都要重新預覽與確認，不自動重送。

## 登出

只在使用者明確要求登出並確認要撤銷哪個連線時，使用該連線的 `logout` 或
CLI 的 `plaud logout`。如實分辨本機已移除憑證與伺服器已確認撤銷。登出不會清除本機快取，
也不保證已發出的連結立即失效。不要自行刪除任何檔案。
