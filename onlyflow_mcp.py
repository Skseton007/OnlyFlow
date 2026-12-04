"""OnlyFlow MCP server: lets Claude Code (or any MCP client) read your saved recordings and dictations.

It speaks MCP over stdio and only READS the same SQLite files the app writes (%APPDATA%\\OnlyFlow\\recordings.db and
history.db). The MCP client starts it when needed; while idle it sits blocked on stdin and uses no CPU, no GPU and
about 10 MB of memory. It imports no speech or AI libraries.

Connect it to Claude Code (one line, run once):

    claude mcp add onlyflow --scope user -- "C:\\path\\to\\OnlyFlow\\.venv\\Scripts\\python.exe" "C:\\path\\to\\OnlyFlow\\onlyflow_mcp.py"

(The app shows the line with your own paths: Settings -> MCP.)

Tools: list_recordings, search_recordings, get_recording (by id or title), search_dictations.
"""

import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from onlyflow.recstore import DATA_DIR, DB_PATH, RecordingStore  # noqa: E402  (stdlib-only module)

SERVER = {"name": "onlyflow", "version": "1.0.0"}
PROTOCOL = "2025-06-18"

TOOLS = [
    {"name": "list_recordings",
     "description": "List the user's saved OnlyFlow recordings (classes, calls, videos, spoken notes), newest first: "
                    "id, title, date, length and what was recorded.",
     "inputSchema": {"type": "object", "properties": {"limit": {"type": "integer", "description": "How many (default 20)"}}}},
    {"name": "search_recordings",
     "description": "Find recordings whose title, summary or transcript contain all the words of the query.",
     "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}, "limit": {"type": "integer"}},
                     "required": ["query"]}},
    {"name": "get_recording",
     "description": "Read one recording in full: title, summary (bullet points), cleaned-up text, corrections and the "
                    "complete transcript. Give its id, or its title (exact or partial).",
     "inputSchema": {"type": "object", "properties": {"id": {"type": "integer"}, "title": {"type": "string"},
                                                      "part": {"type": "string", "enum": ["all", "summary", "transcript", "clean"],
                                                               "description": "Which part to return (default all)"}}}},
    {"name": "search_dictations",
     "description": "Search the user's OnlyFlow dictation history (text they dictated into other apps), newest first.",
     "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}, "limit": {"type": "integer"}}}},
]


def _store() -> RecordingStore | None:
    return RecordingStore(DB_PATH, readonly=True) if DB_PATH.exists() else None


def _line(row: dict) -> str:
    minutes = int(row["seconds"] // 60)
    return f"#{row['id']}  {row['title']}  ({row['started'][:16].replace('T', ' ')}, {minutes} min, {row['sources']}, {row['status']})"


def _full(row: dict, part: str) -> str:
    if part in ("summary", "transcript", "clean"):
        return f"# {row['title']}\n\n{row[part] or '(empty)'}"
    sections = [f"# {row['title']}", f"id {row['id']} · {row['started'].replace('T', ' ')} · {int(row['seconds'] // 60)} min · "
                f"{row['sources']} · {row['status']}"]
    for heading, key in (("Summary", "summary"), ("Clean text", "clean"), ("What was fixed", "corrections"),
                         ("Transcript", "transcript")):
        if row[key]:
            sections.append(f"## {heading}\n\n{row[key]}")
    return "\n\n".join(sections)


def call_tool(name: str, args: dict) -> str:
    if name == "search_dictations":
        path = DATA_DIR / "history.db"
        if not path.exists():
            return "No dictation history yet."
        db = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
        try:
            words = [w for w in str(args.get("query", "")).split() if w]
            where = " AND ".join("text LIKE ?" for _ in words) or "1"
            rows = db.execute(f"SELECT ts, app, text FROM dictations WHERE {where} ORDER BY id DESC LIMIT ?",
                              (*[f"%{w}%" for w in words], int(args.get("limit") or 20))).fetchall()
        finally:
            db.close()
        return "\n\n".join(f"[{ts[:16].replace('T', ' ')} · {app}] {text}" for ts, app, text in rows) or "Nothing found."
    store = _store()
    if store is None:
        return "No recordings have been saved yet."
    try:
        return _recordings_tool(store, name, args)
    finally:
        store.close()      # nothing stays open between calls


def _recordings_tool(store: RecordingStore, name: str, args: dict) -> str:
    if name == "list_recordings":
        rows = store.recent(int(args.get("limit") or 20))
        return "\n".join(_line(r) for r in rows) or "No recordings have been saved yet."
    if name == "search_recordings":
        rows = store.search(str(args.get("query", "")), int(args.get("limit") or 20))
        return "\n".join(_line(r) for r in rows) or "No recording matches that."
    if name == "get_recording":
        part = args.get("part") or "all"
        if args.get("id") is not None:
            row = store.get(int(args["id"]))
            return _full(row, part) if row else f"There is no recording with id {args['id']}."
        rows = store.find_by_title(str(args.get("title", "")))
        if not rows:
            return "No recording has that title. Use list_recordings or search_recordings to find it."
        if len(rows) > 1 and rows[0]["title"].lower() != str(args.get("title", "")).strip().lower():
            return "Several recordings match; ask for one by id:\n" + "\n".join(_line(r) for r in rows)
        return _full(rows[0], part)
    raise ValueError(f"unknown tool: {name}")


def handle(message: dict) -> dict | None:
    method, msg_id = message.get("method"), message.get("id")
    if msg_id is None:           # a notification (e.g. notifications/initialized): nothing to answer
        return None
    try:
        if method == "initialize":
            version = (message.get("params") or {}).get("protocolVersion") or PROTOCOL
            result = {"protocolVersion": version, "capabilities": {"tools": {}}, "serverInfo": SERVER}
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            params = message.get("params") or {}
            try:
                text, failed = call_tool(params.get("name", ""), params.get("arguments") or {}), False
            except Exception as exc:
                text, failed = f"{type(exc).__name__}: {exc}", True
            result = {"content": [{"type": "text", "text": text}], "isError": failed}
        else:
            return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}
    except Exception as exc:
        return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32603, "message": str(exc)}}


def main() -> None:
    stdin = open(sys.stdin.fileno(), "r", encoding="utf-8", newline="\n", closefd=False)
    stdout = open(sys.stdout.fileno(), "w", encoding="utf-8", newline="\n", closefd=False)
    for line in stdin:                      # blocks here while idle
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            continue
        reply = handle(message)
        if reply is not None:
            stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
            stdout.flush()


if __name__ == "__main__":
    main()
