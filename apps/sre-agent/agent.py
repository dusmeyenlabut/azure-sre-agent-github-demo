#!/usr/bin/env python3
"""SRE Auto-Fix Agent — agentic loop with function calling, runs inside GitHub Actions."""

import base64
import json
import logging
import os
import sys

import requests

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

# ── Config ─────────────────────────────────────────────────────────────────────

_ADO_ORG     = os.environ["ADO_ORG"]
_ADO_PAT     = os.environ["ADO_PAT"]
_ADO_PROJECT = os.environ["ADO_PROJECT"]
_BUG_TYPE    = os.environ.get("ADO_BUG_TYPE",   "Issue")
_STORY_TYPE  = os.environ.get("ADO_STORY_TYPE",  "Task")

_AGENT_URL   = os.environ["CODING_AGENT_URL"]
_AGENT_KEY   = os.environ["CODING_AGENT_KEY"]
_AGENT_MODEL = os.environ.get("CODING_AGENT_MODEL", "gpt-4o")

_WI_ID    = int(os.environ["WI_ID"])
_WI_TITLE = os.environ["WI_TITLE"]
_WI_DESC  = os.environ.get("WI_DESCRIPTION", "")

_OUTPUT_FILE = "agent_output.json"

# ── ADO helpers ────────────────────────────────────────────────────────────────

def _ado_headers(patch: bool = False) -> dict:
    token = base64.b64encode(f":{_ADO_PAT}".encode()).decode()
    ct = "application/json-patch+json" if patch else "application/json"
    return {"Authorization": f"Basic {token}", "Content-Type": ct}


def _api(path: str) -> str:
    return f"{_ADO_ORG}/{_ADO_PROJECT}/_apis/{path}"


def task_already_exists(bug_id: int) -> bool:
    r = requests.get(
        _api(f"wit/workitems/{bug_id}?$expand=relations&api-version=7.1"),
        headers=_ado_headers(), timeout=10,
    )
    if not r.ok:
        return False
    for rel in r.json().get("relations", []):
        rel_url = rel.get("url", "")
        if not rel_url:
            continue
        try:
            wi_id = int(rel_url.rstrip("/").split("/")[-1])
            wi = requests.get(
                _api(f"wit/workitems/{wi_id}?fields=System.Tags&api-version=7.1"),
                headers=_ado_headers(), timeout=10,
            ).json()
            if "sre-autofix" in wi.get("fields", {}).get("System.Tags", ""):
                return True
        except Exception:
            pass
    return False


def create_task(bug_id: int, bug_title: str, bug_description: str) -> dict:
    task_title = "Fix: " + (
        bug_title.split("] ", 1)[-1] if bug_title.startswith("[INC-") else bug_title
    )
    body = [
        {"op": "add", "path": "/fields/System.Title",       "value": task_title},
        {"op": "add", "path": "/fields/System.Description", "value": bug_description or ""},
        {"op": "add", "path": "/fields/System.Tags",        "value": "sre-autofix"},
        {
            "op": "add",
            "path": "/relations/-",
            "value": {
                "rel": "System.LinkTypes.Related",
                "url": _api(f"wit/workitems/{bug_id}"),
                "attributes": {"comment": f"Incident tracked in {_BUG_TYPE} #{bug_id}"},
            },
        },
    ]
    r = requests.post(
        _api(f"wit/workitems/${_STORY_TYPE}?api-version=7.1"),
        headers=_ado_headers(patch=True),
        json=body,
        timeout=10,
    )
    r.raise_for_status()
    return r.json()


def add_task_comment(task_id: int, text: str) -> None:
    r = requests.post(
        _api(f"wit/workitems/{task_id}/comments?api-version=7.1-preview.3"),
        headers=_ado_headers(),
        json={"text": text},
        timeout=10,
    )
    if not r.ok:
        logging.warning("Could not comment on Task #%s: %s", task_id, r.text)


# ── Tools (local filesystem) ───────────────────────────────────────────────────

_REPO_ROOT = os.path.abspath(os.getcwd())
_changes: dict[str, str] = {}

_SKIP_DIRS = {".git", "__pycache__", "node_modules", ".terraform", ".venv", "venv"}
_CODE_EXTS  = {".py", ".js", ".ts", ".go", ".java", ".cs", ".rb", ".sh"}


def read_file(path: str) -> str:
    full = os.path.join(_REPO_ROOT, path)
    try:
        with open(full) as f:
            return f.read()
    except FileNotFoundError:
        return f"ERROR: File not found: {path}"
    except Exception as exc:
        return f"ERROR: {exc}"


def list_files(directory: str) -> str:
    full = os.path.join(_REPO_ROOT, directory)
    entries: list[str] = []
    try:
        for root, dirs, files in os.walk(full):
            dirs[:] = [d for d in dirs if d not in _SKIP_DIRS and not d.startswith(".")]
            for f in files:
                entries.append(os.path.relpath(os.path.join(root, f), _REPO_ROOT))
                if len(entries) >= 100:
                    return json.dumps(entries)
    except Exception as exc:
        return f"ERROR: {exc}"
    return json.dumps(entries)


def search_code(query: str) -> str:
    results: list[dict] = []
    for root, dirs, files in os.walk(_REPO_ROOT):
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS and not d.startswith(".")]
        for fname in files:
            if os.path.splitext(fname)[1] not in _CODE_EXTS:
                continue
            full = os.path.join(root, fname)
            try:
                with open(full) as fh:
                    for i, line in enumerate(fh, 1):
                        if query.lower() in line.lower():
                            results.append({
                                "file": os.path.relpath(full, _REPO_ROOT),
                                "line": i,
                                "content": line.rstrip(),
                            })
                            if len(results) >= 30:
                                return json.dumps(results)
            except Exception:
                pass
    return json.dumps(results)


def write_file(path: str, content: str) -> str:
    _changes[path] = content
    return f"Queued change for: {path}"


_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a file from the repository",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path relative to repo root"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "List files in a directory (recursive)",
            "parameters": {
                "type": "object",
                "properties": {
                    "directory": {"type": "string", "description": "Directory path relative to repo root"},
                },
                "required": ["directory"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_code",
            "description": "Search for a keyword or symbol across all source files",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search term or symbol name"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Write the fixed content to a file (applied to disk after the agent finishes)",
            "parameters": {
                "type": "object",
                "properties": {
                    "path":    {"type": "string", "description": "File path relative to repo root"},
                    "content": {"type": "string", "description": "Complete fixed file content"},
                },
                "required": ["path", "content"],
            },
        },
    },
]

# ── Agentic loop ──────────────────────────────────────────────────────────────

def run_agent() -> str:
    messages = [
        {
            "role": "system",
            "content": (
                "You are an SRE code repair agent. You have access to a checked-out GitHub "
                "repository. Analyze the bug report, explore the codebase to find root causes, "
                "fix all affected files using write_file, and when done respond with a summary "
                "of what you changed (no tool calls in the final message)."
            ),
        },
        {
            "role": "user",
            "content": (
                f"Fix the following bug:\n\n"
                f"## Work Item #{_WI_ID}: {_WI_TITLE}\n\n"
                f"{_WI_DESC}\n\n"
                "Use the tools to explore the codebase, identify root causes, fix all affected "
                "files, and summarize the changes you made."
            ),
        },
    ]

    for iteration in range(15):
        resp = requests.post(
            f"{_AGENT_URL}/chat/completions",
            headers={"Authorization": f"Bearer {_AGENT_KEY}", "Content-Type": "application/json"},
            json={
                "model":        _AGENT_MODEL,
                "messages":     messages,
                "tools":        _TOOLS,
                "tool_choice":  "auto",
                "temperature":  0,
            },
            timeout=120,
        )
        resp.raise_for_status()

        choice  = resp.json()["choices"][0]
        message = choice["message"]
        messages.append(message)

        if choice["finish_reason"] != "tool_calls":
            return message.get("content", "Done.")

        tool_results = []
        for tc in message.get("tool_calls", []):
            fn   = tc["function"]["name"]
            args = json.loads(tc["function"]["arguments"])
            logging.info("Tool: %s %s", fn, list(args.values())[:1])

            if fn == "read_file":
                result = read_file(args["path"])
            elif fn == "list_files":
                result = list_files(args["directory"])
            elif fn == "search_code":
                result = search_code(args["query"])
            elif fn == "write_file":
                result = write_file(args["path"], args["content"])
            else:
                result = f"Unknown tool: {fn}"

            tool_results.append({
                "role":         "tool",
                "tool_call_id": tc["id"],
                "content":      result,
            })

        messages.extend(tool_results)

    return "Agent reached iteration limit."


def apply_changes() -> int:
    for path, content in _changes.items():
        full = os.path.join(_REPO_ROOT, path)
        os.makedirs(os.path.dirname(full) or ".", exist_ok=True)
        with open(full, "w") as f:
            f.write(content)
        logging.info("Written: %s", path)
    return len(_changes)


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    logging.info("SRE agent: %s #%s — %s", _BUG_TYPE, _WI_ID, _WI_TITLE)

    if task_already_exists(_WI_ID):
        logging.info("Task already exists for #%s — skipping duplicate", _WI_ID)
        with open(_OUTPUT_FILE, "w") as f:
            json.dump({"skipped": True, "task_id": None, "changed": 0}, f)
        sys.exit(0)

    task    = create_task(_WI_ID, _WI_TITLE, _WI_DESC)
    task_id = task["id"]
    logging.info("Created %s #%s linked to %s #%s", _STORY_TYPE, task_id, _BUG_TYPE, _WI_ID)

    summary = run_agent()
    logging.info("Agent: %s", summary[:200])

    changed = apply_changes()
    logging.info("%d file(s) changed", changed)

    with open(_OUTPUT_FILE, "w") as f:
        json.dump({"skipped": False, "task_id": task_id, "changed": changed, "summary": summary}, f)

    if changed == 0:
        add_task_comment(task_id, f"SRE agent ran but found no changes to commit.\n\n{summary}")


if __name__ == "__main__":
    main()
