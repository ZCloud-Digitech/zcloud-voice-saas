from fastapi import APIRouter, Depends, HTTPException, Request

from api.constants import ENABLE_SIGNUP, HQ_SUPER_ADMIN_EMAILS
from api.db import db_client
from api.db.models import UserModel
from api.enums import PostHogEvent
from api.hq.events import publish_event
from api.schemas.auth import (
    AuthResponse,
    FirebaseSessionRequest,
    FirebaseSessionResponse,
    LoginRequest,
    SignupRequest,
    UserResponse,
)
from api.services import gsheets
from api.services.auth.depends import get_user, require_local_auth
from api.services.auth.security_email import schedule_signin_alert
from api.services.organization_bootstrap import ensure_organization_bootstrapped
from api.services.phase5 import firebase_adapter
from api.services.posthog_client import capture_event
from api.services.posthog_tenant import tenant_properties
from api.services.security.rate_limit import client_ip as real_client_ip
from api.utils.auth import create_jwt_token, hash_password, verify_password

router = APIRouter(
    prefix="/auth",
    tags=["auth"],
)


@router.post(
    "/signup",
    response_model=AuthResponse,
    dependencies=[Depends(require_local_auth)],
)
async def signup(request: SignupRequest):
    if not ENABLE_SIGNUP:
        raise HTTPException(status_code=403, detail="Signup is disabled")

    if (
        request.email.lower() in HQ_SUPER_ADMIN_EMAILS
    ):  # these accounts are provisioned, never self-registered
        raise HTTPException(status_code=409, detail="Email already registered")

    # Check if email is already taken
    existing_user = await db_client.get_user_by_email(request.email)
    if existing_user:
        raise HTTPException(status_code=409, detail="Email already registered")

    # Hash password and create user
    hashed = hash_password(request.password)
    user = await db_client.create_user_with_email(
        email=request.email,
        password_hash=hashed,
        name=request.name,
    )

    # Create organization for the user
    org_provider_id = f"org_{user.provider_id}"
    organization, _ = await db_client.get_or_create_organization_by_provider_id(
        org_provider_id=org_provider_id, user_id=user.id
    )

    # Link user to organization
    await db_client.add_user_to_organization(user.id, organization.id)
    await db_client.update_user_selected_organization(user.id, organization.id)

    # Self-signed-up clients start PENDING: profile and billing are reachable, but creating
    # agents, launching campaigns and live calls stay blocked until payment or HQ activation.
    await db_client.hq_update_organization(organization.id, account_status="PENDING")

    # Create default service configuration. This never raises, so signup still
    # succeeds if MPS is down; `_handle_oss_auth` re-enters bootstrap on the
    # user's subsequent authenticated requests, so a failure here is recovered
    # rather than permanent. Doing it here anyway means the common case has a
    # model configuration and SIP connectivity by the time the UI first loads.
    await ensure_organization_bootstrapped(
        organization.id,
        created_by=user.provider_id,
    )

    await publish_event(
        "tenant.onboarded",
        organization.id,
        {"owner_email": request.email, "source": "self_signup"},
    )

    # Create JWT token
    token = create_jwt_token(user.id, request.email)

    record_user = await db_client.get_user_by_id(user.id)
    await gsheets.record_auth_for_user("signup", "email", record_user or user)

    capture_event(
        distinct_id=str(user.provider_id),
        event=PostHogEvent.SIGNED_UP,
        properties={
            **await tenant_properties(organization.id),
            "auth_provider": "local",
        },
    )

    return AuthResponse(
        token=token,
        user=UserResponse(
            id=user.id,
            email=user.email,
            name=request.name,
            organization_id=organization.id,
            provider_id=user.provider_id,
        ),
    )


@router.post(
    "/login",
    response_model=AuthResponse,
    dependencies=[Depends(require_local_auth)],
)
async def login(request: LoginRequest):
    # Look up user by email
    user = await db_client.get_user_by_email(request.email)
    if not user or not user.password_hash:
        raise HTTPException(status_code=401, detail="Invalid email or password")

    # Verify password
    if not verify_password(request.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password")

    # Create JWT token
    token = create_jwt_token(user.id, user.email)

    capture_event(
        distinct_id=str(user.provider_id),
        event=PostHogEvent.SIGNED_IN,
        properties={
            **await tenant_properties(user.selected_organization_id),
            "auth_provider": "local",
        },
    )

    await gsheets.record_auth_for_user("login", "email", user)

    return AuthResponse(
        token=token,
        user=UserResponse(
            id=user.id,
            email=user.email,
            organization_id=user.selected_organization_id,
            provider_id=user.provider_id,
        ),
    )


@router.post("/logout")
async def logout(user: UserModel = Depends(get_user)):
    """Tokens are stateless; this only records the sign-out for analytics."""
    await gsheets.record_auth_for_user("logout", "email", user)
    return {"success": True}


@router.get("/me", response_model=UserResponse)
async def get_current_user(user: UserModel = Depends(get_user)):
    return UserResponse(
        id=user.id,
        email=user.email,
        organization_id=user.selected_organization_id,
        provider_id=user.provider_id,
    )


@router.post("/firebase/session", response_model=FirebaseSessionResponse)
async def firebase_session(body: FirebaseSessionRequest, request: Request):
    """Exchange a Firebase Web SDK ID token for a Dograh JWT session (customer or HQ portal)."""
    try:
        claims = await firebase_adapter.verify_id_token(body.id_token)
    except firebase_adapter.FirebaseAuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    uid = str(claims.get("uid") or claims.get("sub") or "").strip()
    if not uid:
        raise HTTPException(status_code=401, detail="Firebase token missing subject")

    email_raw = claims.get("email")
    email = str(email_raw).strip().lower() if email_raw else None
    email_verified = bool(claims.get("email_verified", False))
    phone_raw = claims.get("phone_number")
    phone_number = str(phone_raw).strip() if phone_raw else None
    name = claims.get("name")
    fb_meta = claims.get("firebase") if isinstance(claims.get("firebase"), dict) else {}
    sign_in_provider = str(fb_meta.get("sign_in_provider") or "firebase")

    client_ip = real_client_ip(request.scope) if request.client else None
    user_agent = request.headers.get("user-agent")
    portal = (body.portal or "customer").strip().lower()

    if portal == "hq":
        from api.hq import service as hq_service
        from api.hq.permissions import permissions_for

        if not email:
            raise HTTPException(
                status_code=403, detail="An email address is required for HQ access."
            )
        if not email_verified:  # an unverified address proves nothing about who owns it
            raise HTTPException(
                status_code=403, detail="Please verify your email address first."
            )

        user = await db_client.get_user_by_email(email)
        if email in HQ_SUPER_ADMIN_EMAILS:
            if user is None:
                user = await db_client.create_user_with_firebase(
                    uid=uid, email=email, phone_number=phone_number
                )
            await db_client.hq_ensure_super_admin(user.id)
            admin = await hq_service.get_admin_for_user(user.id)
        else:
            admin = await hq_service.get_admin_for_user(user.id) if user else None
            if admin is None and body.invite_token:
                try:
                    user = await hq_service.accept_invite_for_verified_email(
                        body.invite_token, email
                    )
                    admin = await hq_service.get_admin_for_user(user.id)
                except hq_service.HqError as exc:
                    raise HTTPException(
                        status_code=exc.status_code, detail=exc.message
                    ) from exc

        if user is None or admin is None:
            raise HTTPException(
                status_code=403, detail="This account is not authorised for HQ access."
            )

        await hq_service.audit(
            user, "hq.login.firebase", details={"provider": sign_in_provider}
        )
        await gsheets.record_auth_for_user(
            "login", f"firebase:{sign_in_provider}", user
        )
        if sign_in_provider in ("google.com", "phone"):
            schedule_signin_alert(
                recipient_email=user.email,
                method=sign_in_provider,
                portal="hq",
                ip_address=client_ip,
                user_agent=user_agent,
            )

        return FirebaseSessionResponse(
            token=create_jwt_token(user.id, user.email),
            email=user.email,
            role=admin["role"],
            permissions=permissions_for(admin["role"]),
            is_super_admin=admin["role"] == "SUPER_ADMIN",
        )

    # Customer portal: find or provision user & organization
    user: UserModel | None = None
    if email:
        user = await db_client.get_user_by_email(email)
        # Linking by email needs proof of ownership, or anyone could register a victim's address.
        if not email_verified and (
            email in HQ_SUPER_ADMIN_EMAILS
            or (user and user.provider_id != f"firebase:{uid}")
        ):
            raise HTTPException(
                status_code=403, detail="Please verify your email address first."
            )
    if user is None and phone_number:
        phone_row = await db_client.otp_get_user_by_phone(phone_number)
        if phone_row:
            user = await db_client.get_user_by_id(phone_row["id"])
    if user is None:
        user = await db_client.get_user_by_provider_id(f"firebase:{uid}")

    was_created = False
    if user is None:
        if not ENABLE_SIGNUP:
            raise HTTPException(status_code=403, detail="Signup is disabled")
        user = await db_client.create_user_with_firebase(
            uid=uid,
            email=email,
            phone_number=phone_number,
        )
        was_created = True

    org_id = user.selected_organization_id
    if org_id is None:
        org_provider_id = f"org_{user.provider_id}"
        organization, _ = await db_client.get_or_create_organization_by_provider_id(
            org_provider_id=org_provider_id, user_id=user.id
        )
        await db_client.add_user_to_organization(user.id, organization.id)
        await db_client.update_user_selected_organization(user.id, organization.id)
        if was_created:
            await db_client.hq_update_organization(
                organization.id, account_status="PENDING"
            )
        await ensure_organization_bootstrapped(
            organization.id, created_by=user.provider_id
        )
        org_id = organization.id
        if was_created:
            await publish_event(
                "tenant.onboarded",
                organization.id,
                {
                    "owner_email": email or phone_number or uid,
                    "source": f"firebase_{sign_in_provider}",
                },
            )

    if email and email in HQ_SUPER_ADMIN_EMAILS:
        await db_client.hq_ensure_super_admin(user.id)

    token = create_jwt_token(user.id, user.email)
    await gsheets.record_auth_for_user(
        "signup" if was_created else "login", f"firebase:{sign_in_provider}", user
    )
    capture_event(
        distinct_id=str(user.provider_id),
        event=PostHogEvent.SIGNED_UP if was_created else PostHogEvent.SIGNED_IN,
        properties={
            **await tenant_properties(org_id),
            "auth_provider": f"firebase:{sign_in_provider}",
        },
    )

    if sign_in_provider in ("google.com", "phone") and (user.email or email):
        schedule_signin_alert(
            recipient_email=user.email or email,
            method=sign_in_provider,
            portal="customer",
            ip_address=client_ip,
            user_agent=user_agent,
        )

    return FirebaseSessionResponse(
        token=token,
        user=UserResponse(
            id=user.id,
            email=user.email,
            name=name if isinstance(name, str) else None,
            organization_id=org_id,
            provider_id=user.provider_id,
        ),
        is_super_admin=bool(
            (user.email or email)
            and (user.email or email).lower() in HQ_SUPER_ADMIN_EMAILS
        ),
    )
