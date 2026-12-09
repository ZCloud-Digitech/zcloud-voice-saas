from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from api.billing import zcloud_key
from api.db import db_client
from api.db.models import UserModel
from api.services.auth.depends import get_user

router = APIRouter(prefix="/zcloud-key", tags=["zcloud-key"])


class ActivateRequest(BaseModel):
    api_key: str = Field(min_length=10, max_length=200)
    voice_gender: str | None = Field(default=None, pattern="^(female|male)$")
    language: str | None = Field(default=None, max_length=32)
    speed: float | None = Field(default=None, ge=0.5, le=2.0)
    tone: str | None = Field(default=None, max_length=32)


@router.get("/status")
async def status(user: UserModel = Depends(get_user)):
    if not user.selected_organization_id:
        raise HTTPException(400, "No organization selected")
    return await zcloud_key.key_status(user.selected_organization_id)


@router.post("/activate")
async def activate(body: ActivateRequest, user: UserModel = Depends(get_user)):
    org_id = user.selected_organization_id
    if not org_id:
        raise HTTPException(400, "No organization selected")
    result = await zcloud_key.validate_key(body.api_key.strip(), organization_id=org_id)
    if not result["valid"]:
        raise HTTPException(400, detail={"valid": False, "reason": result["reason"]})
    await db_client.upsert_configuration(
        org_id, "ZCLOUD_MANAGED",
        {"enabled": True, "key_prefix": result["key_prefix"], "voice_gender": body.voice_gender,
         "language": body.language, "speed": body.speed, "tone": body.tone},
    )
    return {"valid": True, "plan_name": result["plan_name"], "key_prefix": result["key_prefix"]}
