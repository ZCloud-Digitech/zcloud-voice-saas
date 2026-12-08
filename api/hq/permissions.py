"""Role -> permission matrix for the Z Cloud Voice HQ portal."""

SUPER_ADMIN = "SUPER_ADMIN"
FULL_ADMIN = "FULL_ADMIN"
BILLING_ONLY = "BILLING_ONLY"
SUPPORT_READONLY = "SUPPORT_READONLY"

# Roles a Super Admin may grant to a partner. SUPER_ADMIN is never invitable: those
# accounts come from HQ_SUPER_ADMIN_EMAILS only.
PARTNER_ROLES = (FULL_ADMIN, BILLING_ONLY, SUPPORT_READONLY)
ALL_ROLES = (SUPER_ADMIN, *PARTNER_ROLES)

PERMISSIONS = (
    "clients:read",
    "clients:write",  # onboard, activate, suspend
    "usage:read",
    "calls:read",
    "demo:read",
    "demo:write",
    "billing:write",  # plans, quota, expiry
    "webhooks:manage",
    "audit:read",
    "partners:manage",
)

ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    SUPER_ADMIN: frozenset(PERMISSIONS),
    FULL_ADMIN: frozenset(p for p in PERMISSIONS if p != "partners:manage"),
    BILLING_ONLY: frozenset({"clients:read", "usage:read", "billing:write"}),
    SUPPORT_READONLY: frozenset(
        {"clients:read", "usage:read", "calls:read", "demo:read"}
    ),
}


def has_permission(role: str | None, permission: str) -> bool:
    return bool(role) and permission in ROLE_PERMISSIONS.get(role, frozenset())


def permissions_for(role: str | None) -> list[str]:
    return sorted(ROLE_PERMISSIONS.get(role or "", frozenset()))
