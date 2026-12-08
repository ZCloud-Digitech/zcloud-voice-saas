"""FastAPI dependency: refuse agent creation / campaign launch / live calls until the account is ACTIVE."""

from fastapi import Depends

from api.billing.service import ensure_org_billing_active
from api.db.models import UserModel
from api.services.auth.depends import get_user


async def require_billing_active(user: UserModel = Depends(get_user)) -> None:
    await ensure_org_billing_active(user.selected_organization_id)
