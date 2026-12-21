import type { Client } from '@/client/client';
import type { CreateClientConfig } from '@/client/client.gen';

export function getServerBackendUrl() {
    return process.env.BACKEND_URL || 'http://api:8000';
}

/**
 * Base URL for every browser HTTP call: always the UI's own origin.
 *
 * `/api/v1/[...path]` proxies these to BACKEND_URL on the server, so the browser
 * never makes a cross-origin API request and CORS never applies.
 */
export function resolveBrowserBackendUrl(): string {
    return typeof window !== 'undefined' ? window.location.origin : '';
}

/**
 * Public URL of the backend itself, for addresses handed to external clients
 * (MCP, webhooks). Never use it for the browser's own HTTP calls.
 */
export function resolvePublicBackendUrl(backendApiEndpoint?: string | null): string {
    return (
        process.env.NEXT_PUBLIC_BACKEND_URL ||
        backendApiEndpoint ||
        resolveBrowserBackendUrl()
    );
}

/**
 * Base ws(s):// URL for live audio signaling sockets. These go straight to the
 * backend because the Next.js route handler cannot proxy a WebSocket upgrade.
 */
export function resolveBrowserWebSocketUrl(backendApiEndpoint?: string | null): string {
    const url =
        process.env.NEXT_PUBLIC_WS_BACKEND_URL || resolvePublicBackendUrl(backendApiEndpoint);
    return url.replace(/^http/, 'ws').replace(/\/+$/, '');
}

export const createClientConfig: CreateClientConfig = (config) => {
    // Use different URLs for server-side vs client-side
    const isServer = typeof window === 'undefined';
    let baseUrl: string;

    if (isServer) {
        baseUrl = getServerBackendUrl();
    } else {
        baseUrl = resolveBrowserBackendUrl();
    }

    return {
        ...config,
        baseUrl,
    };
};

let interceptorRegistered = false;

/**
 * Register a request interceptor that attaches a fresh access token
 * to every outgoing SDK request. Idempotent — safe for React strict mode.
 */
export function setupAuthInterceptor(apiClient: Client, getAccessToken: () => Promise<string>) {
    if (interceptorRegistered) return;
    interceptorRegistered = true;

    apiClient.interceptors.request.use(async (request) => {
        if (request.headers.get('Authorization')) {
            return request;
        }
        try {
            const token = await getAccessToken();
            request.headers.set('Authorization', `Bearer ${token}`);
        } catch {
            // If token retrieval fails, let the request proceed without auth
        }
        return request;
    });
}
