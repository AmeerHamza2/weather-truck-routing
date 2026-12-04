import type { Heatmap, Place, Plan, PlanRequest } from "./types";

const BASE = (import.meta.env.VITE_API_BASE as string | undefined)?.replace(/\/$/, "") ?? "";

export class ApiError extends Error {
  code: string;
  details?: Record<string, string[]>;
  constructor(message: string, code: string, details?: Record<string, string[]>) {
    super(message);
    this.code = code;
    this.details = details;
  }
}

async function request<T>(path: string, init?: RequestInit & { signal?: AbortSignal }): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    });
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    throw new ApiError("Can't reach the server. Check your connection and try again.", "network");
  }
  const body = await res.json().catch(() => null);
  if (!res.ok) {
    const err = body?.error;
    throw new ApiError(err?.message ?? `Request failed (${res.status})`, err?.code ?? "http_error", err?.details);
  }
  return body as T;
}

export const api = {
  geocode: (q: string, signal?: AbortSignal) =>
    request<{ results: Place[] }>(`/api/geocode/?q=${encodeURIComponent(q)}`, { signal }).then((r) => r.results),

  plan: (body: PlanRequest, signal?: AbortSignal) =>
    request<Plan>("/api/plan/", { method: "POST", body: JSON.stringify(body), signal }),

  heatmap: (paths: [number, number][][], departure: string, load: number, signal?: AbortSignal) =>
    request<Heatmap>("/api/heatmap/", {
      method: "POST",
      body: JSON.stringify({ paths, departure, load_weight_lb: load }),
      signal,
    }),
};
