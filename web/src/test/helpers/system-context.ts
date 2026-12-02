import { requestContext } from '../../lib/request-context';

/**
 * Test-only: the test script's own setup/assertion queries run with row-level security
 * bypass (system context). Route handlers under test still create their own contexts via
 * withRls, so tenant isolation of the real request path is exercised.
 */
requestContext.enterWith({ tenantId: null, system: true });
