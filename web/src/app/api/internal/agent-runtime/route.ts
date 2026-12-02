import { withRls } from '@/lib/with-rls';
import { NextRequest, NextResponse } from 'next/server';
import { db } from '@/lib/db';
import { buildRuntimeConfig } from '@/services/runtime-config.service';
import { checkEntitlement } from '@/services/entitlement.service';

/**
 * Internal Machine-to-Machine Agent Runtime API
 * Authenticated strictly via Authorization: Bearer <WORKER_API_SECRET>.
 * Never uses browser cookies or exposes secrets.
 * Provides complete, tenant-isolated clinic profile, business hours, rules, and knowledge.
 */
async function GETHandler(req: NextRequest) {
  try {
    // 1. Authenticate via WORKER_API_SECRET
    const authHeader = req.headers.get('authorization') || '';
    const token = authHeader.startsWith('Bearer ') ? authHeader.slice(7).trim() : '';
    const expectedSecret = process.env.WORKER_API_SECRET;

    const crypto = await import('crypto');
    const tokenBuf = Buffer.from(token);
    const expectedBuf = Buffer.from(expectedSecret || '');
    const isSecretValid =
      Boolean(expectedSecret) &&
      Boolean(token) &&
      tokenBuf.length === expectedBuf.length &&
      crypto.timingSafeEqual(tokenBuf, expectedBuf);

    if (!isSecretValid) {
      return NextResponse.json(
        {
          success: false,
          error: {
            code: 'UNAUTHORIZED',
            message: 'Invalid or missing worker API secret.',
          },
        },
        { status: 401 }
      );
    }

    // 2. Parse query parameters
    const { searchParams } = new URL(req.url);
    const tenantId = searchParams.get('tenantId');
    const agentId = searchParams.get('agentId');
    const agentVersionId = searchParams.get('agentVersionId');

    if (!tenantId || !agentId) {
      return NextResponse.json(
        {
          success: false,
          error: {
            code: 'BAD_REQUEST',
            message: 'Both tenantId and agentId are required query parameters.',
          },
        },
        { status: 400 }
      );
    }

    // 3. Verify tenant exists and fetch clinic details, knowledge, and BYOK connections
    const tenant = await db.tenant.findUnique({
      where: { id: tenantId },
      select: {
        id: true,
        name: true,
        phone: true,
        email: true,
        country: true,
        timezone: true,
        address: true,
        city: true,
        state: true,
        postalCode: true,
        status: true,
      },
    });

    if (!tenant) {
      return NextResponse.json(
        {
          success: false,
          error: {
            code: 'TENANT_NOT_FOUND',
            message: `Tenant ${tenantId} not found.`,
          },
        },
        { status: 404 }
      );
    }

    if (tenant.status !== 'ACTIVE' && tenant.status !== 'TRIAL') {
      return NextResponse.json(
        {
          success: false,
          error: {
            code: 'TENANT_INACTIVE',
            message: `Tenant ${tenantId} is ${tenant.status}.`,
          },
        },
        { status: 403 }
      );
    }

    // 4. Verify agent exists and belongs to tenant
    const agent = await db.agent.findFirst({
      where: { id: agentId, tenantId },
      select: {
        id: true,
        name: true,
        status: true,
        currentVersionId: true,
      },
    });

    if (!agent) {
      return NextResponse.json(
        {
          success: false,
          error: {
            code: 'AGENT_NOT_FOUND',
            message: `Agent ${agentId} not found for tenant ${tenantId}.`,
          },
        },
        { status: 404 }
      );
    }

    // 5. Resolve target version
    let version;
    if (agentVersionId) {
      version = await db.agentVersion.findFirst({
        where: { id: agentVersionId, agentId },
      });
      if (!version) {
        return NextResponse.json(
          {
            success: false,
            error: {
              code: 'VERSION_NOT_FOUND',
              message: `AgentVersion ${agentVersionId} not found for agent ${agentId}.`,
            },
          },
          { status: 404 }
        );
      }
    } else {
      // Fall back to active published version
      if (agent.currentVersionId) {
        version = await db.agentVersion.findFirst({
          where: { id: agent.currentVersionId, agentId },
        });
      }
      if (!version) {
        version = await db.agentVersion.findFirst({
          where: { agentId, isPublished: true },
          orderBy: { versionNumber: 'desc' },
        });
      }
    }

    if (!version) {
      return NextResponse.json(
        {
          success: false,
          error: {
            code: 'VERSION_NOT_FOUND',
            message: `No published version found for agent ${agentId}.`,
          },
        },
        { status: 404 }
      );
    }

    // 6. Verify version is published
    if (!version.isPublished) {
      return NextResponse.json(
        {
          success: false,
          error: {
            code: 'VERSION_UNPUBLISHED',
            message: `Version v${version.versionNumber} is not published.`,
          },
        },
        { status: 400 }
      );
    }

    // 7. Quota gate: reject instead of running the agent for free
    const entitlement = await checkEntitlement(tenantId, 'VOICE_MINUTES');
    if (!entitlement.allowed) {
      return NextResponse.json(
        {
          success: false,
          error: {
            code: 'QUOTA_EXCEEDED',
            message: 'Monthly voice minutes quota exceeded for this tenant.',
          },
        },
        { status: 402 }
      );
    }

    // 8. Shared builder (identical to the inbound SIP path)
    const runtimeConfig = await buildRuntimeConfig({ tenant, agent, version });

    return NextResponse.json({
      success: true,
      data: runtimeConfig,
    });
  } catch (err: any) {
    return NextResponse.json(
      {
        success: false,
        error: {
          code: 'INTERNAL_ERROR',
          message: err.message || 'An unexpected error occurred.',
        },
      },
      { status: 500 }
    );
  }
}

export const GET = withRls(GETHandler, 'request');
