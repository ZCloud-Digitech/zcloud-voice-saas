"""Phone + WhatsApp OTP auth: /api/v1/auth/phone/... (e-mail/password and Google stay as they are)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from api.auth_phone import service, whatsapp
from api.auth_phone.service import PhoneAuthError
from api.db import db_client
from api.db.models import UserModel
from api.schemas.auth import AuthResponse, UserResponse
from api.services.auth.depends import get_user, require_local_auth
from api.utils.auth import create_jwt_token, hash_password

router = APIRouter(prefix="/auth/phone", tags=["auth"])


def _raise(err: PhoneAuthError):
    raise HTTPException(status_code=err.status_code, detail=err.message)


class OtpRequest(BaseModel):
    phone: str = Field(max_length=32)
    purpose: str = "login"  # login | reset


class OtpVerifyBody(BaseModel):
    phone: str = Field(max_length=32)
    code: str = Field(min_length=4, max_length=8)


class ResetBody(OtpVerifyBody):
    new_password: str = Field(min_length=8, max_length=200)


@router.get("/config")
async def phone_config():
    """Lets the UI hide the tab (or explain why) instead of failing at submit time."""
    return {"enabled": whatsapp.is_configured()}


@router.post("/request-otp", dependencies=[Depends(require_local_auth)])
async def request_otp(body: OtpRequest):
    purpose = {"login": "LOGIN", "reset": "RESET"}.get(body.purpose.lower())
    if purpose is None:
        raise HTTPException(status_code=422, detail="purpose must be login or reset")
    try:
        return {"message": await service.request_otp(body.phone, purpose)}
    except PhoneAuthError as e:
        _raise(e)


@router.post("/login", response_model=AuthResponse, dependencies=[Depends(require_local_auth)])
async def phone_login(body: OtpVerifyBody):
    try:
        user_id = await service.verify_otp(body.phone, "LOGIN", body.code)
    except PhoneAuthError as e:
        _raise(e)
    user = await db_client.get_user_by_id(user_id)
    if user is None:
        raise HTTPException(status_code=400, detail="Invalid or expired code")
    from api.services import gsheets
    from api.services.auth.security_email import schedule_signin_alert

    await gsheets.record_auth_for_user("login", "whatsapp_otp", user)
    schedule_signin_alert(recipient_email=user.email, method="whatsapp", portal="customer")
    return AuthResponse(
        token=create_jwt_token(user.id, user.email),
        user=UserResponse(
            id=user.id, email=user.email, organization_id=user.selected_organization_id,
            provider_id=user.provider_id,
        ),
    )


@router.post("/reset-password", dependencies=[Depends(require_local_auth)])
async def phone_reset_password(body: ResetBody):
    try:
        user_id = await service.verify_otp(body.phone, "RESET", body.code)
    except PhoneAuthError as e:
        _raise(e)
    await db_client.hq_set_user_password_hash(user_id, hash_password(body.new_password))
    return {"message": "Password updated. You can now sign in."}


@router.post("/link/request-otp")
async def link_request_otp(body: OtpRequest, user: UserModel = Depends(get_user)):
    try:
        return {"message": await service.request_otp(body.phone, "LINK", user_id=user.id)}
    except PhoneAuthError as e:
        _raise(e)


@router.post("/link/verify")
async def link_verify(body: OtpVerifyBody, user: UserModel = Depends(get_user)):
    try:
        user_id = await service.verify_otp(body.phone, "LINK", body.code)
        if user_id != user.id:
            raise PhoneAuthError("Invalid or expired code")
    except PhoneAuthError as e:
        _raise(e)
    if not await db_client.otp_set_user_phone(user.id, service.normalize_phone(body.phone)):
        raise HTTPException(status_code=409, detail="This number is already linked to another account")
    return {"message": "Phone number linked. You can now sign in with WhatsApp."}
