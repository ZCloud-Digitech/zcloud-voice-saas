from dataclasses import dataclass
from typing import Annotated, Callable

from fastapi import Depends, Header, HTTPException

from api.db.models import UserModel
from api.hq.permissions import has_permission
from api.hq.service import get_admin_for_user
from api.services.auth.depends import get_user


@dataclass
class HqPrincipal:
    user: UserModel
    admin: dict

    @property
    def role(self) -> str:
        return self.admin["role"]


async def get_hq_principal(
    authorization: Annotated[str | None, Header()] = None,
) -> HqPrincipal:
    """Authenticated platform admin. Anyone else gets 404 so the portal is not discoverable."""
    try:
        user = await get_user(authorization, None)
    except HTTPException:
        raise HTTPException(status_code=404, detail="Not found")
    admin = await get_admin_for_user(user.id)
    if admin is None:
        raise HTTPException(status_code=404, detail="Not found")
    return HqPrincipal(user=user, admin=admin)


def require(permission: str) -> Callable:
    async def dependency(principal: HqPrincipal = Depends(get_hq_principal)) -> HqPrincipal:
        if not has_permission(principal.role, permission):
            raise HTTPException(
                status_code=403, detail=f"Your role ({principal.role}) cannot do this"
            )
        return principal

    return dependency
