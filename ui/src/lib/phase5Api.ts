import { client } from "@/client/client.gen";

export type ApiResult<T> = { data?: T; error?: string };

function detail(err: unknown): string {
    const d = (err as { detail?: unknown })?.detail;
    return typeof d === "string" ? d : "Request failed";
}

export async function api<T>(method: "get" | "post" | "put" | "delete", url: string, body?: unknown): Promise<ApiResult<T>> {
    try {
        const res = await client[method]({
            url: `/api/v1/client${url}`,
            ...(body !== undefined ? { body, headers: { "Content-Type": "application/json" } } : {}),
        });
        if (res.error) return { error: detail(res.error) };
        return { data: res.data as T };
    } catch {
        return { error: "Could not reach the server" };
    }
}

export const FIELD = "h-9 w-full rounded-md border bg-background px-2 text-sm";
