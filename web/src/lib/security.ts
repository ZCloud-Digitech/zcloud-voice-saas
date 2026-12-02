import { AuthSession, PlatformRole, TenantRole } from '@/types';
import { bindTenant } from '@/lib/request-context';

export class AuthorizationError extends Error {
  code: string;
  statusCode: number;

  constructor(message: string, code = 'FORBIDDEN', statusCode = 403) {
    super(message);
    this.name = 'AuthorizationError';
    this.code = code;
    this.statusCode = statusCode;
  }
}

/**
 * Validates that the active session is a platform user (Super Admin, Admin, Support).
 */
export function assertPlatformAccess(session: AuthSession | null, allowedRoles?: PlatformRole[]): AuthSession {
  if (!session) {
    throw new AuthorizationError('Authentication required.', 'UNAUTHORIZED', 401);
  }

  if (!session.isPlatformUser || !session.platformRole) {
    throw new AuthorizationError('Platform administrator privileges required.', 'FORBIDDEN_PLATFORM_REQUIRED', 403);
  }

  if (allowedRoles && !allowedRoles.includes(session.platformRole)) {
    throw new AuthorizationError(
      `Insufficient platform permissions. Required: ${allowedRoles.join(', ')}`,
      'FORBIDDEN_ROLE_INSUFFICIENT',
      403
    );
  }

  return session;
}

/**
 * Strictly verifies tenant access and guards against IDOR attacks.
 * Verifies that the user belongs to targetTenantId and holds required tenant roles.
 * Allows Platform Admins in Support/Impersonation Mode.
 */
export function assertTenantAccess(
  session: AuthSession | null,
  targetTenantId: string,
  allowedRoles?: TenantRole[]
): AuthSession {
  if (!session) {
    throw new AuthorizationError('Authentication required.', 'UNAUTHORIZED', 401);
  }

  // Check if this is a platform admin impersonating or operating in support mode
  if (session.isPlatformUser && (session.platformRole === 'SUPER_ADMIN' || session.platformRole === 'ADMIN')) {
    bindTenant(targetTenantId); // row-level security scope for the rest of the request
    return session;
  }

  // Tenant-scoped user: targetTenantId MUST match session.tenantId exactly
  if (session.tenantId !== targetTenantId) {
    throw new AuthorizationError(
      'Access denied: Cross-tenant access is strictly prohibited.',
      'CROSS_TENANT_ACCESS_DENIED',
      403
    );
  }

  if (allowedRoles && session.tenantRole) {
    const roleHierarchy: Record<TenantRole, number> = {
      OWNER: 5,
      ADMIN: 4,
      MANAGER: 3,
      STAFF: 2,
      VIEWER: 1,
    };

    const userLevel = roleHierarchy[session.tenantRole] ?? 0;
    const isAllowed = allowedRoles.some((r) => userLevel >= roleHierarchy[r]);

    if (!isAllowed) {
      throw new AuthorizationError(
        `Insufficient tenant permissions. Required: ${allowedRoles.join(', ')}`,
        'FORBIDDEN_ROLE_INSUFFICIENT',
        403
      );
    }
  }

  bindTenant(targetTenantId); // row-level security scope for the rest of the request
  return session;
}

/**
 * Validates Worker API Secret using timing-safe buffer comparison.
 * In production, strictly requires WORKER_API_SECRET to be configured.
 */
export function assertWorkerSecret(authHeader: string | null): void {
  const expectedSecret = process.env.WORKER_API_SECRET;
  if (process.env.NODE_ENV === 'production' && (!expectedSecret || expectedSecret.length < 16)) {
    throw new AuthorizationError(
      'CRITICAL SECURITY ERROR: WORKER_API_SECRET must be configured in production.',
      'CONFIG_ERROR',
      500
    );
  }

  if (!authHeader) {
    throw new AuthorizationError('Authorization header missing.', 'UNAUTHORIZED', 401);
  }

  const token = authHeader.startsWith('Bearer ') ? authHeader.slice(7).trim() : '';
  if (!token || !expectedSecret) {
    throw new AuthorizationError('Invalid or missing worker secret.', 'UNAUTHORIZED', 401);
  }

  const tokenBuf = Buffer.from(token);
  const expectedBuf = Buffer.from(expectedSecret);

  const crypto = require('crypto');
  if (tokenBuf.length !== expectedBuf.length || !crypto.timingSafeEqual(tokenBuf, expectedBuf)) {
    throw new AuthorizationError('Invalid worker API secret.', 'UNAUTHORIZED', 401);
  }
}
