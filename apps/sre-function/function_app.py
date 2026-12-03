"""
Azure Function: SRE Webhook
Triggered by an Azure DevOps Service Hook (Work Item Created).
When SRE Agent creates a Bug tagged "sre-agent", opens a linked Story for the fix.
"""

import base64
import json
import logging
import os

import azure.functions as func
import requests

app = func.FunctionApp(http_auth_level=func.AuthLevel.FUNCTION)

_ADO_ORG     = os.environ["ADO_ORG"]                           # https://dev.azure.com/YOUR_ORG
_ADO_PAT     = os.environ["ADO_PAT"]                           # Personal Access Token
_ADO_PROJECT = os.environ["ADO_PROJECT"]                       # ADO project name
_BUG_TYPE    = os.environ.get("ADO_BUG_TYPE",   "Bug")         # "Issue" for Basic process template
_STORY_TYPE  = os.environ.get("ADO_STORY_TYPE", "User Story")  # "Task" for Basic, "PBI" for Scrum
_SRE_TAG     = os.environ.get("ADO_SRE_TAG",    "sre-agent")   # Tag SRE Agent puts on incidents


# ── ADO REST helpers ───────────────────────────────────────────────────────────

def _headers(patch: bool = False) -> dict:
    token = base64.b64encode(f":{_ADO_PAT}".encode()).decode()
    ct = "application/json-patch+json" if patch else "application/json"
    return {"Authorization": f"Basic {token}", "Content-Type": ct}


def _api(path: str) -> str:
    return f"{_ADO_ORG}/{_ADO_PROJECT}/_apis/{path}"


def get_work_item(wi_id: int) -> dict:
    r = requests.get(
        _api(f"wit/workitems/{wi_id}?api-version=7.1"),
        headers=_headers(),
        timeout=10,
    )
    r.raise_for_status()
    return r.json()


def create_story(bug_id: int, bug_title: str, bug_description: str) -> dict:
    # Strip "[INC-xx] " prefix so the Story title reads cleanly
    story_title = "Fix: " + (
        bug_title.split("] ", 1)[-1] if bug_title.startswith("[INC-") else bug_title
    )

    body = [
        {"op": "add", "path": "/fields/System.Title",       "value": story_title},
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
        headers=_headers(patch=True),
        json=body,
        timeout=10,
    )
    r.raise_for_status()
    return r.json()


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

    logging.info("SRE webhook: Bug #%s — %s", wi_id, title)

    story    = create_story(wi_id, title, description)
    story_id = story["id"]

    logging.info("Created %s #%s linked to Bug #%s", _STORY_TYPE, story_id, wi_id)

    return func.HttpResponse(
        json.dumps({"bug_id": wi_id, "story_id": story_id}),
        status_code=201,
        mimetype="application/json",
    )


def _json(body: dict) -> func.HttpResponse:
    return func.HttpResponse(json.dumps(body), status_code=200, mimetype="application/json")
