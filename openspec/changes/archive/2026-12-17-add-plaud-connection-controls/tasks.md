## 1. 連線、讀取與錄音管理

- [x] 1.1 [P] 分開檢查兩種登入（Connection diagnosis and consent）。提供本機狀態、選用的 CLI 登入檢查及互動登入說明，驗證 tests/test_connection.py 中未安裝、失效、逾時、不輸出個資與明確登入的案例。
- [x] 1.2 [P] 實作日期列檔（Bounded CLI date listing）。以 tests/test_list_range.py 的模擬 CLI 驗證含首尾日、非英文名稱、舊版不支援、空結果、重複頁、異常輸入及登入失效。
- [x] 1.3 [P] 保留官方寫入選項（Explicit recording management）。新增管理技能、寫入確認與錯誤提示，以 tests/test_plaud_hooks.py 驗證兩種工具前綴、預覽與實際寫入、錯誤分流及無敏感輸出。
- [x] 1.4 [P] 按工具和帳號選擇讀取方式（Account-aware reads）。更新六個技能和相關提示，以 tests/test_plaud_reads.py 和原有回歸測試驗證新舊工具、日期來源、識別碼、完整分頁、未知狀態與時間欄位。

## 2. 整合和驗收

- [x] 2.1 [after: 1.1, 1.2, 1.3, 1.4] 同步外掛版本與能力（Accurate distribution metadata）。比對兩份資訊清單、說明及網站三個語系，測試工具清單與版本一致性。
- [x] 2.2 [after: 2.1] 用隔離使用者環境核對官方工具清單，執行完整的 make check、外掛驗證及 Spectra 分析。核對未啟用寫入、未修改帳號，列出需要真實授權的測試。
