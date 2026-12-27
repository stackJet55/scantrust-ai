import type {
  ConsentRequest,
  ErrorResponse,
  Health,
  InvestigationStarted,
  InvestigationView,
  Preview,
  Report,
  SessionCreated,
  StartRequest,
} from "./types";

const REQUEST_TIMEOUT_MS = 20_000;
const UPLOAD_TIMEOUT_MS = 90_000;
/** The host in front of the backend may refuse a larger request, and the browser hides why. */
const LARGE_UPLOAD_BYTES = 4_000_000;

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly field: string | null = null,
    readonly retryable = false,
    readonly requestId: string | null = null,
  ) {
    super(message);
    this.name = "ApiError";
  }

  /** The service did not answer at all, so whether the request took effect is unknown. */
  get unreachable() {
    return this.code === "unreachable";
  }

  get sessionEnded() {
    return this.status === 401;
  }
}

type Options = { method?: string; json?: unknown; body?: FormData; signal?: AbortSignal };

const unreachable = () =>
  new ApiError(
    0,
    "unreachable",
    "QRShield can't be reached. Check your connection and try again.",
    null,
    true,
  );

/**
 * Talks to the backend. The session token lives only in this object: never in storage, a URL or
 * a log. Closing or refreshing the page loses it, which is what the FRD asks for.
 */
export class ApiClient {
  private token: string | null = null;
  private opening: Promise<SessionCreated> | null = null;
  inactivityMinutes = 30;

  constructor(private readonly base = import.meta.env.VITE_API_BASE_URL ?? "") {}

  health(signal?: AbortSignal) {
    return this.send<Health>("/health", { signal });
  }

  previewUrl(url: string, signal?: AbortSignal) {
    return this.inSession<Preview>("/preview/url", { method: "POST", json: { url }, signal });
  }

  async previewImage(file: File, signal?: AbortSignal) {
    const body = new FormData();
    body.append("file", file);
    try {
      return await this.inSession<Preview>("/preview/image", { method: "POST", body, signal });
    } catch (error) {
      const refused = error instanceof ApiError && error.unreachable && this.token !== null;
      if (!refused || file.size <= LARGE_UPLOAD_BYTES) throw error;
      throw new ApiError(
        0,
        "upload_failed",
        "The image did not get through. It may be too large for this server. Try one under 4 MB, " +
          "or paste the address instead.",
        null,
        true,
      );
    }
  }

  start(request: StartRequest, signal?: AbortSignal) {
    return this.send<InvestigationStarted>("/investigations", {
      method: "POST",
      json: request,
      signal,
    });
  }

  investigation(id: string, signal?: AbortSignal) {
    return this.send<InvestigationView>(`/investigations/${encodeURIComponent(id)}`, { signal });
  }

  consent(id: string, request: ConsentRequest, signal?: AbortSignal) {
    return this.send<InvestigationView>(`/investigations/${encodeURIComponent(id)}/consent`, {
      method: "POST",
      json: request,
      signal,
    });
  }

  cancel(id: string, signal?: AbortSignal) {
    return this.send<InvestigationView>(`/investigations/${encodeURIComponent(id)}/cancel`, {
      method: "POST",
      signal,
    });
  }

  report(id: string, signal?: AbortSignal) {
    return this.send<Report>(`/investigations/${encodeURIComponent(id)}/report`, { signal });
  }

  /**
   * Forget the session here at once, then ask the server to delete it. False means the server
   * did not confirm, and its copy goes when the session times out.
   */
  async endSession(): Promise<boolean> {
    const opening = this.opening;
    this.opening = null;
    const token = this.token ?? (await opening?.catch(() => null))?.token ?? null;
    if (token === this.token) this.token = null;
    if (!token) return true;
    try {
      // keepalive lets the request finish while the page is closing.
      const response = await fetch(this.url("/sessions/current"), {
        method: "DELETE",
        headers: { Authorization: `Bearer ${token}` },
        keepalive: true,
        credentials: "omit",
      });
      return response.ok || response.status === 401;
    } catch {
      return false;
    }
  }

  private url(path: string) {
    return `${this.base.replace(/\/$/, "")}/api/v1${path}`;
  }

  /** Previews begin a scan, so they open a session and replace one that has expired. */
  private async inSession<T>(path: string, options: Options): Promise<T> {
    const hadSession = this.token !== null;
    await this.openSession();
    try {
      return await this.send<T>(path, options);
    } catch (error) {
      if (!hadSession || !(error instanceof ApiError) || !error.sessionEnded) throw error;
      this.token = null;
      await this.openSession();
      return this.send<T>(path, options);
    }
  }

  private async openSession() {
    if (this.token) return;
    const opening = (this.opening ??= this.send<SessionCreated>("/sessions", { method: "POST" }));
    try {
      const session = await opening;
      // endSession() may have run meanwhile. It then owns this session and deletes it.
      if (this.opening !== opening) throw new DOMException("Session closed", "AbortError");
      this.token = session.token;
      this.inactivityMinutes = session.inactivity_minutes;
    } finally {
      if (this.opening === opening) this.opening = null;
    }
  }

  private async send<T>(path: string, { method = "GET", json, body, signal }: Options) {
    const headers: Record<string, string> = { Accept: "application/json" };
    if (this.token) headers.Authorization = `Bearer ${this.token}`;
    if (json !== undefined) headers["Content-Type"] = "application/json";
    const timeout = AbortSignal.timeout(body ? UPLOAD_TIMEOUT_MS : REQUEST_TIMEOUT_MS);
    let response: Response;
    let text: string;
    try {
      response = await fetch(this.url(path), {
        method,
        headers,
        body: body ?? (json === undefined ? undefined : JSON.stringify(json)),
        signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
        cache: "no-store",
        credentials: "omit",
      });
      text = await response.text();
    } catch (error) {
      if (signal?.aborted) throw error;
      throw unreachable();
    }
    let parsed: unknown;
    try {
      parsed = text ? JSON.parse(text) : undefined;
    } catch {
      parsed = undefined;
    }
    if (response.ok && parsed !== undefined) return parsed as T;
    const detail = (parsed as Partial<ErrorResponse> | undefined)?.error;
    // Anything without our error shape came from a proxy or host in between.
    if (!detail) throw unreachable();
    throw new ApiError(
      response.status,
      detail.code,
      detail.message,
      detail.field ?? null,
      detail.retryable,
      detail.request_id,
    );
  }
}
