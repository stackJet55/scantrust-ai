import { vi } from "vitest";
import awaiting from "../../docs/api/examples/investigation-awaiting-consent.json";
import health from "../../docs/api/examples/health.json";
import preview from "../../docs/api/examples/preview-url.json";
import allDeclined from "../../docs/api/examples/report-all-declined.json";
import highRisk from "../../docs/api/examples/report-high-risk.json";
import noWarning from "../../docs/api/examples/report-no-strong-warning.json";
import suspicious from "../../docs/api/examples/report-suspicious.json";
import type { Health, InvestigationView, Preview, Report } from "@/api/types";

/** The backend's own exported examples, so these tests notice contract changes. */
export const examples = {
  health: health.response.body as Health,
  preview: preview.response.body as Preview,
  awaiting: awaiting.response.body as InvestigationView,
  suspicious: suspicious.response.body as unknown as Report,
  highRisk: highRisk.response.body as unknown as Report,
  noWarning: noWarning.response.body as unknown as Report,
  allDeclined: allDeclined.response.body as unknown as Report,
};

export type Reply = { status?: number; body?: unknown } | "offline";
type Call = { method: string; path: string; body: unknown; token: string | null };

export const failure = (status: number, code: string, message = "Safe message."): Reply => ({
  status,
  body: { error: { code, message, field: null, retryable: false, request_id: "req-1" } },
});

/** Replies by "METHOD /path". A list is used in order and its last entry repeats. */
export function fakeBackend(routes: Record<string, Reply | Reply[]>) {
  const calls: Call[] = [];
  let sessions = 0;
  vi.stubGlobal("fetch", async (url: string, init: RequestInit = {}) => {
    const method = init.method ?? "GET";
    const path = url.replace("/api/v1", "");
    const headers = init.headers as Record<string, string>;
    calls.push({
      method,
      path,
      body: typeof init.body === "string" ? JSON.parse(init.body) : init.body,
      token: headers.Authorization ?? null,
    });
    const route = routes[`${method} ${path}`];
    let reply = Array.isArray(route) ? (route.length > 1 ? route.shift() : route[0]) : route;
    if (!reply && path === "/health") reply = { body: examples.health };
    if (!reply && path === "/sessions")
      reply = {
        status: 201,
        body: { token: `token-${++sessions}`, expires_at: "", inactivity_minutes: 30 },
      };
    if (!reply && method === "DELETE") reply = { status: 204 };
    if (!reply) throw new Error(`Unexpected request: ${method} ${path}`);
    if (reply === "offline") throw new TypeError("Failed to fetch");
    return new Response(reply.body === undefined ? null : JSON.stringify(reply.body), {
      status: reply.status ?? 200,
    });
  });
  return {
    calls,
    count: (key: string) => calls.filter((c) => `${c.method} ${c.path}` === key).length,
  };
}
