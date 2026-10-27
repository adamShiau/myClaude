# cc-status-dashboard

本機 live 網頁，一眼看清楚目前所有 Claude Code 工作資料夾的狀態。

## 目標
- 首頁清楚列出所有工作資料夾，每張卡片只放兩個重點：**執行狀態**（執行中／閒置／未開啟）、**最後使用時間**。
- 點進卡片可以看完整資訊：路徑、session、最後提問，以及 `進度與待辦.md` 全文。

## 怎麼跑
```
python server.py             # http://127.0.0.1:8765，自動開瀏覽器，每 5 秒刷新（--no-open 不開）
```

## 架構
- `server.py`：Python 標準函式庫的 HTTP server，只綁 `127.0.0.1`。
  - `/api/folders`：所有資料夾，排序方式是開著的優先，再依最後使用時間。
  - `/api/folder?key=`：單一資料夾加上進度檔全文。只接受已知工作資料夾的 key，不能拿來讀任意檔案。
  - `POST /api/launch?key=`：在該資料夾開新終端機跑 `claude`（新 session）。用 `wt.exe -d <路徑> claude`；沒有 Windows Terminal 時改開傳統主控台視窗。
    - 卡片和詳細頁上的「▶ 開啟 Claude」按鈕會呼叫這支 API。
    - 狀態是「執行中」或「閒置」（已有 session 開著），或資料夾已不存在時，按鈕會停用；server 端也會重新查一次狀態並擋下，回 409。
    - 因為這支 API 會啟動程式，所以只接受 `Host` 和 `Origin` 都是 `127.0.0.1` 或 `localhost` 加上本 port 的 request。這是為了防止其他網頁對 localhost 發動 CSRF 或 DNS rebinding。路徑只能從已知的 key 查出來。
  - `POST /api/hide?key=`：把**已不存在**的資料夾（改名、搬走）從 dashboard 移除。卡片和詳細頁上的「✕ 移除」按鈕會呼叫這支 API，只有資料夾不存在時才出現。
    - 只是隱藏：key 寫進 `tmp/hidden.json`（已被 `.gitignore` 忽略），不刪 `~/.claude` 裡的 session 記錄。
    - 資料夾重新出現時（例如改回原名）會自動恢復顯示。資料夾還在時 server 端回 409。
    - 與 launch 共用同一套 `Host`／`Origin` 檢查。
- `index.html`：單頁網頁，`#/` 是首頁，`#/f/<key>` 是詳細頁。Markdown 用 [marked](https://marked.js.org/) 12.0.2（jsDelivr CDN）render；離線時改成顯示純文字。
- 資料收集沿用 `..\scripts\cc_status.py`，全部唯讀：
  - `~/.claude/projects`：用過的資料夾。
  - `~/.claude/sessions`：開著的 session。
  - `進度與待辦.md`：進度檔。

## Subagent 偵測
- 首頁頂端有三個數字：主管（session）在做事／開著、員工（subagent）在做事、工作資料夾總數。
- 卡片裡每個 session（主管）一列，顯示「N 員工在做事 · 累計 M」，正在跑的 subagent 列在所屬的 session 底下。
- 資料來源是 `~/.claude/projects/*/<sessionId>/subagents/agent-*.meta.json`，這是 Claude Code **未公開的內部格式**，改版可能失效。
- 判斷規則是：上層 session 的 process 還活著，而且 meta 裡**沒有** `"finished": true`。這條規則是 2026-10-23 實測得出的：subagent 跑的時候 meta 沒有 `finished` 欄位，做完才會寫入。

## 試了什麼／結論
- 2026-10-22：第一版完成。抓一次資料約 0.04 秒（7～8 個資料夾），所以 5 秒輪詢沒有負擔。
- 2026-10-27：加入「✕ 移除」，資料夾改名或搬走後，舊卡片可以從 dashboard 隱藏（不刪 session 記錄）。
  - 已用函式測試與 HTTP 測試驗證：移除後不再列出；資料夾還在時回 409；不明 key 回 404；沒有 Origin 的 request 回 403。
  - 踩到的坑：改完 `server.py` 一定要重開 server。`index.html` 每次 request 都重新讀，所以按鈕會先出現，但舊的 process 沒有新 API，會回 `not found`。
- 已知限制：
  - 偵測 session 是否還開著用的是 Windows API（`ctypes.windll`），只能在 Windows 跑。
  - 沒用過 Claude Code 的資料夾，只掃 `cc_status.py` 的 `WATCH_ROOTS`（目前只有 AP2）。
