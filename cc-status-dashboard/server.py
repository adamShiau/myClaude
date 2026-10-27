"""Claude Code 工作資料夾 dashboard：本機 live 網頁。

資料收集沿用 ..\\scripts\\cc_status.py（全部唯讀），這裡只負責轉成 JSON 與提供網頁。
只綁 127.0.0.1，不對外開放。

用法：
  python server.py              啟動在 http://127.0.0.1:8765 並開瀏覽器
  python server.py --no-open    只啟動，不開瀏覽器
  python server.py --port 9000
"""
import argparse
import json
import shutil
import subprocess
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
import cc_status as cs  # noqa: E402

# 使用者從 dashboard 移除的資料夾（norm 後的路徑）。只隱藏，不動 ~/.claude 裡的 session 記錄
HIDDEN_FILE = HERE / "tmp" / "hidden.json"


def load_hidden():
    try:
        return set(json.loads(HIDDEN_FILE.read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError):
        return set()


def collect_sessions():
    """開著的 session（主管）與其 subagent（員工）：cwd → [{name, status, subagents, total}]。

    subagent 依據 ~/.claude/projects/*/<sessionId>/subagents/agent-*.meta.json（Claude Code 內部格式，未公開）：
    跑的時候沒有 finished 欄位，做完會寫入 "finished": true。subagents 只列還在跑的，total 是這個 session 累計派過的。
    """
    out = {}
    for f in (cs.CLAUDE_DIR / "sessions").glob("*.json"):
        try:
            s = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not (s.get("cwd") and s.get("pid") and cs.pid_alive(s["pid"])):
            continue
        metas = []
        if s.get("sessionId"):
            for meta in (cs.CLAUDE_DIR / "projects").glob(f"*/{s['sessionId']}/subagents/agent-*.meta.json"):
                try:
                    metas.append(json.loads(meta.read_text(encoding="utf-8")))
                except (OSError, json.JSONDecodeError):
                    continue
        out.setdefault(cs.norm(s["cwd"]), []).append({
            "name": s.get("name", "?"),
            "status": s.get("status", "?"),
            "subagents": [{"type": m.get("agentType", "?"),
                           "description": m.get("description", ""),
                           "depth": m.get("spawnDepth", 1)} for m in metas if not m.get("finished")],
            "total": len(metas),
        })
    return out


def collect():
    """所有工作資料夾：{key: 資料}，排序同 cc_status（執行中優先，再依最後使用時間）。"""
    projects = cs.collect_projects()
    running = collect_sessions()
    paths = {k: p["path"] for k, p in projects.items()}
    for f in cs.watched_folders():
        paths.setdefault(cs.norm(f), f)

    hidden = load_hidden()
    folders = {}
    for k, path in paths.items():
        exists = Path(path).exists()
        if k in hidden and not exists:  # 資料夾又出現（例如改回原名）就自動恢復顯示
            continue
        p = projects.get(k)
        sess = running.get(k, [])
        statuses = {s["status"] for s in sess}
        folders[k] = {
            "key": k,
            "path": path,
            "name": Path(path).name,
            "parent": str(Path(path).parent),
            "state": "busy" if "busy" in statuses else ("idle" if sess else "off"),
            "running": sess,
            "last_used": p["last_used"].isoformat(timespec="seconds") if p else None,
            "sessions": p["sessions"] if p else 0,
            "last_prompt": p["last_prompt"] if p else None,
            "exists": exists,
        }

    def sort_key(f):
        return (f["state"] == "off", -(cs.dt.datetime.fromisoformat(f["last_used"]).timestamp()
                                       if f["last_used"] else 0), f["key"])

    return sorted(folders.values(), key=sort_key)


def detail(key):
    for f in collect():
        if f["key"] != key:
            continue
        prog = cs.find_progress(f["path"]) if f["exists"] else None
        if prog:
            f["progress"] = {
                "path": str(prog),
                "mtime": cs.dt.datetime.fromtimestamp(prog.stat().st_mtime).isoformat(timespec="seconds"),
                "text": prog.read_text(encoding="utf-8", errors="replace"),
            }
        return f
    return None  # 只允許讀已知工作資料夾的進度檔


def launch(key):
    """在工作資料夾開新終端機跑 claude。回傳 (HTTP code, 訊息)。"""
    f = next((f for f in collect() if f["key"] == key), None)  # 路徑只從已知資料夾查，不接受任意路徑
    if not f:
        return 404, "找不到這個資料夾"
    if not f["exists"]:
        return 404, "資料夾已不存在"
    if f["state"] != "off":
        return 409, f"這個資料夾已有 session 開著（{'執行中' if f['state'] == 'busy' else '閒置'}），不另開新的"
    if shutil.which("wt.exe"):
        subprocess.Popen(["wt.exe", "-d", f["path"], "claude"])
    else:  # 沒裝 Windows Terminal 時退回傳統主控台視窗
        subprocess.Popen(["claude"], cwd=f["path"], creationflags=subprocess.CREATE_NEW_CONSOLE)
    return 200, f"已在 {f['name']} 開啟新的 Claude Code"


def hide(key):
    """從 dashboard 移除已不存在的資料夾。回傳 (HTTP code, 訊息)。"""
    f = next((f for f in collect() if f["key"] == key), None)
    if not f:
        return 404, "找不到這個資料夾"
    if f["exists"]:
        return 409, "資料夾還在，不能移除"
    hidden = load_hidden() | {key}
    HIDDEN_FILE.parent.mkdir(exist_ok=True)
    HIDDEN_FILE.write_text(json.dumps(sorted(hidden), ensure_ascii=False, indent=2), encoding="utf-8")
    return 200, f"已移除 {f['name']}"


class Handler(BaseHTTPRequestHandler):
    def send(self, code, body, ctype):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, obj, code=200):
        self.send(code, json.dumps(obj, ensure_ascii=False), "application/json; charset=utf-8")

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/":
            self.send(200, (HERE / "index.html").read_bytes(), "text/html; charset=utf-8")
        elif url.path == "/api/folders":
            self.send_json({"now": cs.dt.datetime.now().isoformat(timespec="seconds"), "folders": collect()})
        elif url.path == "/api/folder":
            f = detail(parse_qs(url.query).get("key", [""])[0])
            self.send_json(f) if f else self.send_json({"error": "not found"}, 404)
        else:
            self.send_json({"error": "not found"}, 404)

    def do_POST(self):
        url = urlparse(self.path)
        action = {"/api/launch": launch, "/api/hide": hide}.get(url.path)
        if not action:
            return self.send_json({"error": "not found"}, 404)
        # 會啟動程式或寫檔，只接受 dashboard 自己發的 request：擋掉其他網頁對 localhost 的 CSRF 與 DNS rebinding
        port = self.server.server_address[1]
        allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origin = self.headers.get("Origin", "")
        if self.headers.get("Host") not in allowed or origin.removeprefix("http://") not in allowed:
            return self.send_json({"error": "forbidden"}, 403)
        code, msg = action(parse_qs(url.query).get("key", [""])[0])
        self.send_json({"message": msg} if code == 200 else {"error": msg}, code)

    def log_message(self, *args):  # 每 5 秒輪詢一次，不印存取記錄
        pass


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-open", action="store_true", help="啟動後不開瀏覽器")
    args = ap.parse_args()
    url = f"http://127.0.0.1:{args.port}/"
    # Windows 預設允許兩個程序綁同一個 port；關掉，已有 server 在跑時直接報錯
    ThreadingHTTPServer.allow_reuse_address = False
    try:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    except OSError:
        print(f"Port {args.port} 已被占用：dashboard 可能已經在跑，直接開 {url}")
        webbrowser.open(url)
        return
    print(f"Dashboard：{url}（Ctrl+C 結束）")
    if not args.no_open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
