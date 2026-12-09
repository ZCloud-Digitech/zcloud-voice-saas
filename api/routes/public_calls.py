"""Public API for clients' own software: ``Authorization: Bearer zc_live_...`` (scoped keys)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

from api.db import db_client
from api.utils.api_key import hash_api_key, is_zcloud_key

router = APIRouter(prefix="/public", tags=["public-api"])


class PublicPrincipal(BaseModel):
    organization_id: int
    created_by: int | None
    scopes: list[str]


def require_scope(scope: str):
    async def dep(authorization: str | None = Header(default=None)) -> PublicPrincipal:
        token = authorization[7:].strip() if authorization and authorization.lower().startswith("bearer ") else ""
        if not is_zcloud_key(token):
            raise HTTPException(401, "Missing or malformed API key")
        key = await db_client.client_key_validate(hash_api_key(token))
        if not key:
            raise HTTPException(401, "Invalid or revoked API key")
        if scope not in key["scopes"]:
            raise HTTPException(403, f"API key lacks the {scope} scope")
        return PublicPrincipal(organization_id=key["organization_id"], created_by=key["created_by"],
                               scopes=key["scopes"])
    return dep


class OutboundCall(BaseModel):
    workflow_id: int
    phone_number: str
    telephony_configuration_id: int | None = None
    from_phone_number_id: int | None = None


@router.post("/calls/outbound")
async def outbound(body: OutboundCall, principal: PublicPrincipal = Depends(require_scope("calls:write"))):
    from api.routes.telephony import InitiateCallRequest, initiate_call  # noqa: PLC0415

    if not principal.created_by:
        raise HTTPException(401, "API key has no owner")
    user = await db_client.get_user_by_id(principal.created_by)
    if not user:
        raise HTTPException(401, "API key owner not found")
    user.selected_organization_id = principal.organization_id
    result = await initiate_call(InitiateCallRequest(**body.model_dump()), user)
    return {"id": result.get("workflow_run_id"), "status": "initiated"}


@router.get("/calls/{call_id}")
async def get_call(call_id: int, principal: PublicPrincipal = Depends(require_scope("calls:read"))):
    run = await db_client.get_workflow_run(call_id, organization_id=principal.organization_id)
    if not run:
        raise HTTPException(404, "Call not found")
    return {"id": run.id, "workflow_id": run.workflow_id, "state": run.state, "completed": bool(run.is_completed),
            "created_at": run.created_at, "direction": (run.initial_context or {}).get("direction"),
            "to": (run.initial_context or {}).get("called_number"),
            "disposition": (run.gathered_context or {}).get("call_disposition"),
            "duration_seconds": (run.usage_info or {}).get("call_duration_seconds"),
            "recording_url": run.recording_url, "transcript_url": run.transcript_url,
            "extracted": run.gathered_context or {}}
