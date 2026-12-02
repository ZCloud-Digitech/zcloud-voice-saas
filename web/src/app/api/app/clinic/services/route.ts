import { withRls } from '@/lib/with-rls';
import { NextRequest, NextResponse } from 'next/server';
import { getSession } from '@/lib/auth';
import { assertTenantAccess } from '@/lib/security';
import { clinicService } from '@/services/clinic.service';

async function GETHandler(req: NextRequest) {
  try {
    const session = await getSession();
    if (!session?.tenantId) {
      return NextResponse.json({ success: false, error: { message: 'Unauthorized' } }, { status: 401 });
    }
    assertTenantAccess(session, session.tenantId);

    const { searchParams } = new URL(req.url);
    const activeOnly = searchParams.get('active') === 'true';

    const services = await clinicService.listServices(session.tenantId, activeOnly);
    return NextResponse.json({ success: true, data: { services } });
  } catch (err: any) {
    return NextResponse.json(
      { success: false, error: { code: err.code || 'ERROR', message: err.message } },
      { status: err.statusCode || 500 }
    );
  }
}

async function POSTHandler(req: NextRequest) {
  try {
    const session = await getSession();
    if (!session?.tenantId) {
      return NextResponse.json({ success: false, error: { message: 'Unauthorized' } }, { status: 401 });
    }
    assertTenantAccess(session, session.tenantId, ['OWNER', 'ADMIN', 'MANAGER']);

    const body = await req.json();
    const service = await clinicService.createService(session.tenantId, body);
    return NextResponse.json({ success: true, data: { service } });
  } catch (err: any) {
    return NextResponse.json(
      { success: false, error: { code: err.code || 'BAD_REQUEST', message: err.message } },
      { status: err.statusCode || 400 }
    );
  }
}

async function PUTHandler(req: NextRequest) {
  try {
    const session = await getSession();
    if (!session?.tenantId) {
      return NextResponse.json({ success: false, error: { message: 'Unauthorized' } }, { status: 401 });
    }
    assertTenantAccess(session, session.tenantId, ['OWNER', 'ADMIN', 'MANAGER']);

    const body = await req.json();
    const { id, ...data } = body;
    if (!id) {
      return NextResponse.json({ success: false, error: { message: 'service id is required' } }, { status: 400 });
    }

    const service = await clinicService.updateService(session.tenantId, id, data);
    return NextResponse.json({ success: true, data: { service } });
  } catch (err: any) {
    return NextResponse.json(
      { success: false, error: { code: err.code || 'BAD_REQUEST', message: err.message } },
      { status: err.statusCode || 400 }
    );
  }
}

async function DELETEHandler(req: NextRequest) {
  try {
    const session = await getSession();
    if (!session?.tenantId) {
      return NextResponse.json({ success: false, error: { message: 'Unauthorized' } }, { status: 401 });
    }
    assertTenantAccess(session, session.tenantId, ['OWNER', 'ADMIN', 'MANAGER']);

    const { searchParams } = new URL(req.url);
    const id = searchParams.get('id');
    if (!id) {
      return NextResponse.json({ success: false, error: { message: 'service id is required' } }, { status: 400 });
    }

    await clinicService.deleteService(session.tenantId, id);
    return NextResponse.json({ success: true, data: { deleted: true } });
  } catch (err: any) {
    return NextResponse.json(
      { success: false, error: { code: err.code || 'BAD_REQUEST', message: err.message } },
      { status: err.statusCode || 400 }
    );
  }
}

export const GET = withRls(GETHandler, 'session');
export const POST = withRls(POSTHandler, 'session');
export const PUT = withRls(PUTHandler, 'session');
export const DELETE = withRls(DELETEHandler, 'session');
