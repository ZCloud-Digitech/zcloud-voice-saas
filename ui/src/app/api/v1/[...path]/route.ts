import { NextRequest, NextResponse } from "next/server";

import { getServerBackendUrl } from "@/lib/apiClient";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

const HOP_BY_HOP_HEADERS = [
  "connection",
  "keep-alive",
  "proxy-authenticate",
  "proxy-authorization",
  "te",
  "trailer",
  "transfer-encoding",
  "upgrade",
];

function trimTrailingSlash(url: string) {
  return url.endsWith("/") ? url.slice(0, -1) : url;
}

function buildBackendUrl(request: NextRequest) {
  const backendUrl = trimTrailingSlash(getServerBackendUrl());
  return `${backendUrl}${request.nextUrl.pathname}${request.nextUrl.search}`;
}

function createRequestHeaders(request: NextRequest) {
  const headers = new Headers(request.headers);

  for (const header of HOP_BY_HOP_HEADERS) {
    headers.delete(header);
  }

  headers.delete("accept-encoding");
  headers.delete("content-length");
  headers.delete("host");

  setClientIpHeaders(headers);

  return headers;
}

// Every proxied request reaches the backend from this server's address, so tell
// it who the real caller is. The backend only believes this with the shared secret.
function setClientIpHeaders(headers: Headers) {
  headers.delete("x-zcv-client-ip");
  headers.delete("x-zcv-proxy-secret");

  const secret = process.env.PROXY_SHARED_SECRET;
  const chain = (headers.get("x-forwarded-for") ?? "")
    .split(",")
    .map((part) => part.trim())
    .filter(Boolean);
  if (!secret || chain.length === 0) return;

  // Count from the right: entries the caller can forge are on the left.
  const hops = Math.max(Number(process.env.PROXY_CLIENT_IP_HOPS) || 1, 1);
  headers.set("x-zcv-client-ip", chain[chain.length - Math.min(hops, chain.length)]);
  headers.set("x-zcv-proxy-secret", secret);
}

function createResponseHeaders(response: Response) {
  const headers = new Headers(response.headers);
  const setCookies = response.headers.getSetCookie();

  for (const header of HOP_BY_HOP_HEADERS) {
    headers.delete(header);
  }

  headers.delete("content-encoding");
  headers.delete("content-length");
  headers.delete("set-cookie");

  for (const cookie of setCookies) {
    headers.append("set-cookie", cookie);
  }

  return headers;
}

async function getRequestBody(request: NextRequest) {
  if (request.method === "GET" || request.method === "HEAD") {
    return undefined;
  }

  return request.arrayBuffer();
}

// Redirects within the backend are followed here (the browser cannot reach its
// internal address); redirects elsewhere, e.g. to Google sign-in, go to the browser.
async function fetchBackend(url: string, init: RequestInit) {
  const backendHost = new URL(url).host;
  let target = url;
  let response = await fetch(target, { ...init, redirect: "manual" });

  for (let i = 0; i < 3; i++) {
    const location = response.headers.get("location");
    if (![307, 308].includes(response.status) || !location) break;
    const next = new URL(location, target);
    if (next.host !== backendHost) break;
    target = next.toString();
    response = await fetch(target, { ...init, redirect: "manual" });
  }

  return response;
}

async function proxyRequest(request: NextRequest) {
  const backendUrl = buildBackendUrl(request);

  try {
    const response = await fetchBackend(backendUrl, {
      method: request.method,
      headers: createRequestHeaders(request),
      body: await getRequestBody(request),
      cache: "no-store",
    });

    return new Response(request.method === "HEAD" ? null : response.body, {
      status: response.status,
      statusText: response.statusText,
      headers: createResponseHeaders(response),
    });
  } catch (error) {
    const message =
      error instanceof Error ? error.message : "Unknown backend proxy error";

    return NextResponse.json(
      {
        detail: `Backend request failed while proxying to ${backendUrl}: ${message}`,
      },
      { status: 502 },
    );
  }
}

export const GET = proxyRequest;
export const POST = proxyRequest;
export const PUT = proxyRequest;
export const PATCH = proxyRequest;
export const DELETE = proxyRequest;
export const OPTIONS = proxyRequest;
export const HEAD = proxyRequest;
