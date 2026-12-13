"""Push call outcomes / lead fields to the client's CRM or ERP after each call."""

from __future__ import annotations

from typing import Any

import httpx
from loguru import logger

from api.db import db_client
from api.services.phase5 import vault, webhooks
from api.services.security.outbound_url import (
    assert_public_destination,
    pinned_transport,
)

PROVIDERS = ("zoho", "hubspot", "odoo", "custom")


def _dig(source: dict, path: str) -> Any:
    cur: Any = source
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def map_fields(mapping: dict[str, str], source: dict) -> dict[str, Any]:
    """``{crm_field: "dotted.source.path"}`` -> ``{crm_field: value}`` (missing values dropped)."""
    out = {}
    for crm_field, path in (mapping or {}).items():
        val = _dig(source, path)
        if val not in (None, ""):
            out[crm_field] = val
    return out


def build_request(
    provider: str, endpoint: str | None, creds: dict, fields: dict
) -> tuple[str, dict, dict]:
    token = creds.get("api_key", "")
    if provider == "zoho":
        return (
            endpoint or "https://www.zohoapis.in/crm/v2/Leads",
            {"Authorization": f"Zoho-oauthtoken {token}"},
            {"data": [fields]},
        )
    if provider == "hubspot":
        return (
            endpoint or "https://api.hubapi.com/crm/v3/objects/contacts",
            {"Authorization": f"Bearer {token}"},
            {"properties": fields},
        )
    if provider == "odoo":
        return (
            endpoint or "",
            {"Authorization": f"Bearer {token}"},
            {"vals_list": [fields]},
        )
    return (
        endpoint or "",
        {"Authorization": f"Bearer {token}", **(creds.get("headers") or {})},
        fields,
    )


async def sync_call(organization_id: int, call: dict) -> list[dict[str, Any]]:
    results = []
    for crm in await db_client.crm_list(
        organization_id, with_secret=True, only_active=True
    ):
        outcomes = crm["sync_on_outcomes"]
        if outcomes and call.get("disposition") not in outcomes:
            continue
        try:
            creds = vault.decrypt(crm["encrypted_credentials"])
            url, headers, body = build_request(
                crm["provider"],
                crm["endpoint_url"],
                creds,
                map_fields(crm["field_mapping"], call),
            )
            if not url:
                raise ValueError("No endpoint configured")
            await assert_public_destination(
                url
            )  # raises before anything leaves the server
            async with httpx.AsyncClient(
                timeout=15, transport=pinned_transport()
            ) as client:
                resp = await client.post(url, json=body, headers=headers)
            err = None if resp.status_code < 400 else f"HTTP {resp.status_code}"
        except Exception as exc:
            err = type(exc).__name__
            logger.warning("CRM sync {} failed: {}", crm["id"], err)
        await db_client.crm_record_sync(crm["id"], err)
        results.append({"crm_id": crm["id"], "ok": err is None, "error": err})
    return results


async def after_call(workflow_run, organization_id: int) -> None:
    """Called when a run finishes: CRM sync + call.completed / lead.captured webhooks. Never raises."""
    try:
        gc = workflow_run.gathered_context or {}
        ic = workflow_run.initial_context or {}
        call = {
            "call_id": workflow_run.id,
            "disposition": gc.get("call_disposition", ""),
            "lead": {k: gc.get(k) for k in ("name", "email", "phone", "interest")}
            | {"phone": ic.get("phone_number")},
            "gathered": gc,
            "initial": ic,
        }
        await sync_call(organization_id, call)
        await webhooks.dispatch_event(
            organization_id,
            "call.completed",
            {"call_id": call["call_id"], "disposition": call["disposition"]},
        )
        if gc.get("lead_captured") or gc.get("email") or gc.get("name"):
            await webhooks.dispatch_event(
                organization_id,
                "lead.captured",
                {"call_id": call["call_id"], "lead": call["lead"]},
            )
    except Exception as exc:
        logger.warning("Phase 5 post-call hooks failed: {}", exc)
