"use client";

import { useAppConfig } from "@/context/AppConfigContext";
import { resolveBrowserBackendUrl } from "@/lib/apiClient";

// Small fetch wrapper for the /api/v1/hq/* and /api/v1/public/* endpoints.
// The HQ session token lives in sessionStorage only (cleared when the tab closes) and is
// kept separate from the customer-app cookie so the two sessions never mix.
const TOKEN_KEY = "zcv_hq_token";
const PROFILE_KEY = "zcv_hq_profile";

export interface HqProfile {
  email: string;
  role: string;
  permissions: string[];
}

export class HqApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

function safe<T>(fn: () => T, fallback: T): T {
  try {
    return fn();
  } catch {
    return fallback;
  }
}

export const hqSession = {
  token: () => safe(() => sessionStorage.getItem(TOKEN_KEY), null as string | null),
  profile: (): HqProfile | null =>
    safe(() => JSON.parse(sessionStorage.getItem(PROFILE_KEY) || "null"), null as HqProfile | null),
  save(token: string, profile: HqProfile) {
    safe(() => {
      sessionStorage.setItem(TOKEN_KEY, token);
      sessionStorage.setItem(PROFILE_KEY, JSON.stringify(profile));
    }, undefined);
  },
  clear() {
    safe(() => {
      sessionStorage.removeItem(TOKEN_KEY);
      sessionStorage.removeItem(PROFILE_KEY);
    }, undefined);
  },
  can: (permission: string) => !!hqSession.profile()?.permissions.includes(permission),
};

export function useHqBackendUrl(): string {
  const { config } = useAppConfig();
  return resolveBrowserBackendUrl(config?.backendApiEndpoint);
}

export async function hqRequest<T>(
  baseUrl: string,
  path: string,
  options: { method?: string; body?: unknown; auth?: boolean; token?: string } = {},
): Promise<T> {
  const headers: Record<string, string> = {};
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  const token = options.token ?? hqSession.token();
  if (options.auth !== false && token) headers.Authorization = `Bearer ${token}`;
  const res = await fetch(`${baseUrl}/api/v1${path}`, {
    method: options.method ?? "GET",
    headers,
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
  });
  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      if (typeof data?.detail === "string") message = data.detail;
      else if (Array.isArray(data?.detail) && data.detail[0]?.msg) message = data.detail[0].msg;
    } catch {
      /* non-JSON error body */
    }
    throw new HqApiError(res.status, message);
  }
  return (await res.json()) as T;
}

/** Hook returning a request function bound to the resolved backend URL. */
export function useHq() {
  const baseUrl = useHqBackendUrl();
  return {
    baseUrl,
    request: <T,>(path: string, options?: { method?: string; body?: unknown; auth?: boolean }) =>
      hqRequest<T>(baseUrl, path, options),
  };
}
