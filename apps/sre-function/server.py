"""SRE Webhook Relay — validates ADO Service Hook and dispatches to GitHub Actions."""

import os

import requests
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

app = FastAPI(title="SRE Webhook Relay")

_WEBHOOK_SECRET = os.environ.get("WEBHOOK_SECRET", "")
_GH_TOKEN       = os.environ["GITHUB_TOKEN"]
_GH_OWNER       = os.environ["GITHUB_OWNER"]
_GH_REPO        = os.environ["GITHUB_REPO"]
_BUG_TYPE       = os.environ.get("ADO_BUG_TYPE", "Issue")
_SRE_TAG        = os.environ.get("ADO_SRE_TAG",  "sre-agent")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/api/sre-webhook")
async def sre_webhook(request: Request, code: str = Query(default="")):
    if _WEBHOOK_SECRET and code != _WEBHOOK_SECRET:
        raise HTTPException(status_code=403, detail="Invalid webhook secret")

    try:
        payload = await request.json()
    except Exception:  # noqa: BLE001
        raise HTTPException(status_code=400, detail="Invalid JSON")

    if payload.get("eventType") != "workitem.created":
        return {"skipped": True, "reason": "event type is not workitem.created"}

    resource = payload.get("resource", {})
    fields   = resource.get("fields", {})
    wi_type  = fields.get("System.WorkItemType", "")
    tags     = fields.get("System.Tags", "")

    if wi_type != _BUG_TYPE:
        return {"skipped": True, "reason": f"work item type is {wi_type!r}, expected {_BUG_TYPE!r}"}

    if _SRE_TAG not in tags:
        return {"skipped": True, "reason": f"tag {_SRE_TAG!r} not present"}

    wi_id = resource.get("id")
    title = fields.get("System.Title", "")
    desc  = fields.get("System.Description", "")

    r = requests.post(  # noqa: ASYNC210
        f"https://api.github.com/repos/{_GH_OWNER}/{_GH_REPO}/dispatches",
        headers={
            "Authorization": f"Bearer {_GH_TOKEN}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
        json={
            "event_type": "sre-autofix",
            "client_payload": {
                "wi_id":       wi_id,
                "wi_type":     wi_type,
                "title":       title,
                "description": desc,
                "tags":        tags,
            },
        },
        timeout=10,
    )
    r.raise_for_status()

    return JSONResponse({"dispatched": True, "wi_id": wi_id}, status_code=202)
