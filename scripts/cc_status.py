"""彙整各 Claude Code 工作資料夾的狀態與進度。

資料來源（全部唯讀）：
  - ~/.claude/projects/*/*.jsonl   用過 Claude Code 的資料夾、最後使用時間、最後一句提問
  - ~/.claude/sessions/*.json      目前開著的 session 與 busy／idle 狀態
  - 各資料夾的 進度與待辦.md        「目前狀態」段落與最新一筆記錄點

用法：
  python cc_status.py              印到 terminal
  python cc_status.py --md out.md  另存成 Markdown
  python cc_status.py --full       「目前狀態」整段不截斷
"""
import argparse
import ctypes
import datetime as dt
import json
import sys
from pathlib import Path

CLAUDE_DIR = Path.home() / ".claude"
# 沒用過 Claude Code、但有 進度與待辦.md 的資料夾也要列出來：在這些根目錄下搜尋
WATCH_ROOTS = [Path(r"D:\github\myKicad\prj\AP2")]
PROGRESS_NAME = "進度與待辦.md"
SKIP_PARTS = {"old", ".git", "node_modules"}
STATUS_LINES = 8  # 「目前狀態」預設只印前幾行


def pid_alive(pid):
    """Windows：用 OpenProcess 查 pid 是否還在（不送任何訊號給該程序）。"""
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    code = ctypes.c_ulong()
    ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
    k32.CloseHandle(h)
    return bool(ok) and code.value == 259  # STILL_ACTIVE


def norm(p):
    return str(Path(p)).lower()


def read_jsonl(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def last_prompt(path):
    """回傳 (cwd, 最後一句使用者親自輸入的提問)。"""
    cwd, prompt = None, None
    for rec in read_jsonl(path):
        cwd = cwd or rec.get("cwd")
        if rec.get("type") != "user" or rec.get("origin", {}).get("kind") != "human":
            continue
        content = rec.get("message", {}).get("content")
        if isinstance(content, list):
            content = " ".join(c.get("text", "") for c in content if c.get("type") == "text")
        if isinstance(content, str) and content.strip():
            prompt = content.strip()
    return cwd, prompt


def collect_projects():
    """每個用過 Claude Code 的資料夾：最後使用時間、session 數、最後提問。"""
    out = {}
    for d in (CLAUDE_DIR / "projects").iterdir():
        logs = sorted(d.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not logs:
            continue
        cwd, prompt = None, None
        for log in logs:  # 最新的 log 可能還沒有使用者輸入，往舊的找
            c, p = last_prompt(log)
            cwd = cwd or c
            prompt = prompt or p
            if cwd and prompt:
                break
        if not cwd:
            continue
        out[norm(cwd)] = {
            "path": cwd,
            "last_used": dt.datetime.fromtimestamp(logs[0].stat().st_mtime),
            "sessions": len(logs),
            "last_prompt": prompt,
        }
    return out


def collect_running():
    """目前開著的 session：cwd → [(名稱, 狀態)]。"""
    out = {}
    for f in (CLAUDE_DIR / "sessions").glob("*.json"):
        try:
            s = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if s.get("cwd") and s.get("pid") and pid_alive(s["pid"]):
            out.setdefault(norm(s["cwd"]), []).append((s.get("name", "?"), s.get("status", "?")))
    return out


def find_progress(folder):
    folder = Path(folder)
    for p in (folder / PROGRESS_NAME, folder / "doc" / PROGRESS_NAME):
        if p.is_file():
            return p
    return None


def watched_folders():
    """WATCH_ROOTS 下所有 進度與待辦.md 所屬的工作資料夾（doc\\ 裡的歸給上一層）。"""
    for root in WATCH_ROOTS:
        for p in root.rglob(PROGRESS_NAME):
            if SKIP_PARTS & set(p.parts):
                continue
            yield str(p.parent.parent if p.parent.name.lower() == "doc" else p.parent)


def sections(md_path):
    """把 Markdown 依 ## 標題切段：{標題: [內容行]}。"""
    secs, cur = {}, None
    for line in md_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("## "):
            cur = line[3:].strip()
            secs[cur] = []
        elif cur is not None:
            secs[cur].append(line)
    return secs


def pick(secs, keyword):
    for title, body in secs.items():
        if title.startswith(keyword):
            return [l for l in body if l.strip()]
    return []


def short(text, n=100):
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1] + "…"


def build(full):
    projects = collect_projects()
    running = collect_running()
    keys = set(projects) | {norm(f) for f in watched_folders()}
    paths = {k: projects[k]["path"] if k in projects else None for k in keys}
    for f in watched_folders():
        paths[norm(f)] = paths[norm(f)] or f

    def sort_key(k):
        on = k in running
        t = projects[k]["last_used"] if k in projects else dt.datetime.min
        return (not on, -t.timestamp() if k in projects else 0, k)

    now = dt.datetime.now()
    lines = [f"# Claude Code 工作區狀態（{now:%Y-%m-%d %H:%M}）", ""]
    for k in sorted(keys, key=sort_key):
        path = paths[k]
        lines.append(f"## {path}")
        if k in running:
            lines.append("- 執行中：" + "、".join(f"{n}（{s}）" for n, s in running[k]))
        else:
            lines.append("- 執行中：無")
        if k in projects:
            p = projects[k]
            lines.append(f"- 最後使用：{p['last_used']:%Y-%m-%d %H:%M}（共 {p['sessions']} 個 session）")
            if p["last_prompt"]:
                lines.append(f"- 最後提問：{short(p['last_prompt'])}")
        else:
            lines.append("- 最後使用：從未在此啟動 Claude Code")
        if not Path(path).exists():
            lines.append("- ⚠ 資料夾已不存在（可能已搬移）")
        prog = find_progress(path) if Path(path).exists() else None
        if prog:
            secs = sections(prog)
            mtime = dt.datetime.fromtimestamp(prog.stat().st_mtime)
            lines.append(f"- 進度檔：{prog}（更新於 {mtime:%Y-%m-%d %H:%M}）")
            status = pick(secs, "目前狀態")
            if status:
                shown = status if full else status[:STATUS_LINES]
                lines.append("- 目前狀態：")
                lines += ["  " + l for l in shown]
                if len(shown) < len(status):
                    lines.append(f"  …（還有 {len(status) - len(shown)} 行，加 --full 看全部）")
            log = [l for l in pick(secs, "記錄點") if l.lstrip().startswith(("-", "*", "|"))]
            if log:
                lines.append(f"- 最新記錄點：{short(log[0].lstrip('-* '), 150)}")
        elif Path(path).exists():
            lines.append(f"- 進度檔：無 {PROGRESS_NAME}")
        lines.append("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--md", help="另存成 Markdown 檔")
    ap.add_argument("--full", action="store_true", help="「目前狀態」整段不截斷")
    args = ap.parse_args()
    text = build(args.full)
    if args.md:
        Path(args.md).write_text(text + "\n", encoding="utf-8")
        print(f"已寫入 {args.md}")
    else:
        sys.stdout.reconfigure(encoding="utf-8")
        print(text)


if __name__ == "__main__":
    main()
