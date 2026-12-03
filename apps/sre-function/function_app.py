"""
Azure Function: SRE Webhook
Triggered by an Azure DevOps Service Hook (Work Item Created).
When SRE Agent creates a Bug tagged "sre-agent":
  1. Opens a linked Task in ADO
  2. Fetches the broken file from GitHub
  3. Calls the coding agent (OpenAI-compatible) for a fix
  4. Opens a PR on GitHub and links it back to the ADO Task
"""

import base64
import json
import logging
import os
import re

import azure.functions as func
import requests

app = func.FunctionApp(http_auth_level=func.AuthLevel.FUNCTION)

# ── Config ─────────────────────────────────────────────────────────────────────

_ADO_ORG      = os.environ["ADO_ORG"]
_ADO_PAT      = os.environ["ADO_PAT"]
_ADO_PROJECT  = os.environ["ADO_PROJECT"]
_BUG_TYPE     = os.environ.get("ADO_BUG_TYPE",    "Bug")        # "Issue" for Basic template
_STORY_TYPE   = os.environ.get("ADO_STORY_TYPE",  "User Story") # "Task" for Basic, "PBI" for Scrum
_SRE_TAG      = os.environ.get("ADO_SRE_TAG",     "sre-agent")

_GH_TOKEN     = os.environ.get("GITHUB_TOKEN",    "")
_GH_OWNER     = os.environ.get("GITHUB_OWNER",    "")
_GH_REPO      = os.environ.get("GITHUB_REPO",     "")

_AGENT_URL    = os.environ.get("CODING_AGENT_URL",   "")
_AGENT_KEY    = os.environ.get("CODING_AGENT_KEY",   "")
_AGENT_MODEL  = os.environ.get("CODING_AGENT_MODEL", "gpt-4o")


# ── ADO helpers ────────────────────────────────────────────────────────────────

def _ado_headers(patch: bool = False) -> dict:
    token = base64.b64encode(f":{_ADO_PAT}".encode()).decode()
    ct = "application/json-patch+json" if patch else "application/json"
    return {"Authorization": f"Basic {token}", "Content-Type": ct}


def _api(path: str) -> str:
    return f"{_ADO_ORG}/{_ADO_PROJECT}/_apis/{path}"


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
                "attributes": {"comment": f"Incident tracked in Bug #{bug_id}"},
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


# ── GitHub helpers ─────────────────────────────────────────────────────────────

def _gh_headers() -> dict:
    return {
        "Authorization": f"Bearer {_GH_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def gh_get_file(path: str) -> tuple[str, str]:
    """Returns (content, blob_sha)."""
    r = requests.get(
        f"https://api.github.com/repos/{_GH_OWNER}/{_GH_REPO}/contents/{path}",
        headers=_gh_headers(),
        timeout=10,
    )
    r.raise_for_status()
    data = r.json()
    return base64.b64decode(data["content"]).decode(), data["sha"]


def gh_create_pr(branch: str, file_path: str, patched: str, blob_sha: str,
                 title: str, task_id: int) -> str:
    """Creates branch, commits patched file, opens PR. Returns PR URL."""
    # HEAD of main
    head_sha = requests.get(
        f"https://api.github.com/repos/{_GH_OWNER}/{_GH_REPO}/git/ref/heads/main",
        headers=_gh_headers(), timeout=10,
    ).raise_for_status() or None
    head_sha = requests.get(
        f"https://api.github.com/repos/{_GH_OWNER}/{_GH_REPO}/git/ref/heads/main",
        headers=_gh_headers(), timeout=10,
    ).json()["object"]["sha"]

    # Create branch
    requests.post(
        f"https://api.github.com/repos/{_GH_OWNER}/{_GH_REPO}/git/refs",
        headers=_gh_headers(),
        json={"ref": f"refs/heads/{branch}", "sha": head_sha},
        timeout=10,
    ).raise_for_status()

    # Commit patched file
    requests.put(
        f"https://api.github.com/repos/{_GH_OWNER}/{_GH_REPO}/contents/{file_path}",
        headers=_gh_headers(),
        json={
            "message": f"fix: {title} [ADO#{task_id}]",
            "content": base64.b64encode(patched.encode()).decode(),
            "sha": blob_sha,
            "branch": branch,
        },
        timeout=10,
    ).raise_for_status()

    # Open PR
    pr = requests.post(
        f"https://api.github.com/repos/{_GH_OWNER}/{_GH_REPO}/pulls",
        headers=_gh_headers(),
        json={
            "title": f"[SRE Auto-fix] {title}",
            "head": branch,
            "base": "main",
            "body": (
                f"Automated fix generated by SRE coding agent.\n\n"
                f"**ADO Task:** #{task_id}\n\n"
                f"> Review and merge to deploy the fix."
            ),
        },
        timeout=10,
    )
    pr.raise_for_status()
    return pr.json()["html_url"]


# ── Coding agent helpers ───────────────────────────────────────────────────────

def extract_file_path(description: str) -> str | None:
    """Extract the first Python file path from an SRE Agent description."""
    match = re.search(r'([\w/\-]+\.py)', description or "")
    return match.group(1) if match else None


def call_coding_agent(title: str, description: str, file_path: str, source: str) -> str:
    """Call the OpenAI-compatible coding agent. Returns a unified diff."""
    prompt = f"""You are a code repair agent. Fix the bug described below.

## Incident
{title}

## Diagnostic Details
{description}

## File to Fix: {file_path}
```python
{source}
```

Return ONLY a unified diff:
--- a/{file_path}
+++ b/{file_path}
@@ ... @@
...

No explanations. No markdown fences. Just the diff."""

    r = requests.post(
        f"{_AGENT_URL}/chat/completions",
        headers={"Authorization": f"Bearer {_AGENT_KEY}", "Content-Type": "application/json"},
        json={
            "model": _AGENT_MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0,
        },
        timeout=120,
    )
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"].strip()


def apply_diff(source: str, diff: str) -> str:
    """Apply a unified diff to source content using patch-ng."""
    import patch as patch_lib
    pset = patch_lib.fromstring(diff.encode())
    if not pset:
        raise ValueError("Could not parse diff returned by coding agent")
    result = pset.apply(source.encode())
    if result is False:
        raise ValueError("Diff did not apply cleanly")
    return result.decode()


# ── Webhook handler ────────────────────────────────────────────────────────────

@app.route(route="sre-webhook", methods=["POST"])
def sre_webhook(req: func.HttpRequest) -> func.HttpResponse:
    try:
        payload = req.get_json()
    except ValueError:
        return func.HttpResponse("Invalid JSON", status_code=400)

    if payload.get("eventType") != "workitem.created":
        return _json({"skipped": True, "reason": "event type is not workitem.created"})

    resource = payload.get("resource", {})
    fields   = resource.get("fields", {})
    wi_type  = fields.get("System.WorkItemType", "")
    tags     = fields.get("System.Tags", "")
    wi_id    = resource.get("id")

    if wi_type != _BUG_TYPE:
        return _json({"skipped": True, "reason": f"work item type is {wi_type!r}, expected {_BUG_TYPE!r}"})

    if _SRE_TAG not in tags:
        return _json({"skipped": True, "reason": f"tag {_SRE_TAG!r} not present"})

    title       = fields.get("System.Title", "")
    description = fields.get("System.Description", "")

    logging.info("SRE webhook: %s #%s — %s", _BUG_TYPE, wi_id, title)

    # ── Step 1: create ADO Task ────────────────────────────────────────────────
    task    = create_task(wi_id, title, description)
    task_id = task["id"]
    logging.info("Created %s #%s linked to %s #%s", _STORY_TYPE, task_id, _BUG_TYPE, wi_id)

    # ── Step 2: coding agent → GitHub PR (skipped if env vars not set) ─────────
    if not (_GH_TOKEN and _AGENT_URL):
        logging.info("Coding agent env vars not set — skipping PR step")
        return _json({"bug_id": wi_id, "task_id": task_id}, status=201)

    file_path = extract_file_path(description)
    if not file_path:
        logging.warning("Could not extract file path from description — skipping PR step")
        return _json({"bug_id": wi_id, "task_id": task_id}, status=201)

    try:
        source, blob_sha = gh_get_file(file_path)
        diff             = call_coding_agent(title, description, file_path, source)
        patched          = apply_diff(source, diff)
        branch           = f"fix/sre-{wi_id}"
        pr_url           = gh_create_pr(branch, file_path, patched, blob_sha, title, task_id)
        add_task_comment(task_id, f"Fix PR opened: {pr_url}")
        logging.info("PR opened: %s", pr_url)
        return _json({"bug_id": wi_id, "task_id": task_id, "pr_url": pr_url}, status=201)

    except Exception as exc:
        # Task was created — partial success, PR step failed
        logging.error("PR step failed: %s", exc)
        add_task_comment(task_id, f"⚠️ Auto-fix failed: {exc}")
        return _json({"bug_id": wi_id, "task_id": task_id, "pr_error": str(exc)}, status=201)


def _json(body: dict, status: int = 200) -> func.HttpResponse:
    return func.HttpResponse(json.dumps(body), status_code=status, mimetype="application/json")
