import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiClient, ApiError } from "@/api/client";
import type { Candidate, DisclosureOption, InvestigationView, Preview, Report } from "@/api/types";
import { sleep } from "@/lib/utils";

const POLL_MS = 500;
const POLL_WAITING_MS = 1_500;
const POLL_MAX_BACKOFF_MS = 5_000;
const IDLE_CHECK_MS = 15_000;

export type Stage =
  | { name: "input" }
  | { name: "preview"; preview: Preview }
  | { name: "running"; view: InvestigationView | null }
  | { name: "report"; report: Report }
  | { name: "failed" };

export type Problem = { message: string; field: string | null };

const toProblem = (error: unknown): Problem =>
  error instanceof ApiError
    ? { message: error.message, field: error.field }
    : { message: "Something went wrong. Try again.", field: null };

/** Owns one scan from input to report. Clearing it drops every late response. */
export function useScan(onUnreachable: () => void) {
  const [api] = useState(() => new ApiClient());
  const [stage, setStage] = useState<Stage>({ name: "input" });
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<Problem | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [reconnecting, setReconnecting] = useState(false);
  const [providers, setProviders] = useState<Record<string, string>>({});

  const scan = useRef(new AbortController());
  const locked = useRef(false);
  const attempt = useRef({ fingerprint: "", key: "" });

  const learnProviders = useCallback((options: DisclosureOption[]) => {
    if (options.length === 0) return;
    setProviders((known) => ({
      ...known,
      ...Object.fromEntries(options.map((o) => [o.provider_id, o.provider_name])),
    }));
  }, []);

  const clear = useCallback(
    async (message: string | null = null) => {
      scan.current.abort();
      scan.current = new AbortController();
      locked.current = false;
      attempt.current = { fingerprint: "", key: "" };
      setStage({ name: "input" });
      setBusy(false);
      setProblem(null);
      setReconnecting(false);
      setProviders({});
      setNotice(message);
      const { signal } = scan.current;
      const deleted = await api.endSession();
      if (!deleted && !signal.aborted) {
        setNotice(
          `Cleared on this device. The server could not be reached, so its copy is deleted after ${api.inactivityMinutes} minutes.`,
        );
      }
    },
    [api],
  );

  /** Runs one user action at a time, so a second click cannot send a second request. */
  const run = useCallback(
    async (work: (signal: AbortSignal) => Promise<void>) => {
      if (locked.current) return;
      locked.current = true;
      const { signal } = scan.current;
      setBusy(true);
      setProblem(null);
      setNotice(null);
      try {
        await work(signal);
      } catch (error) {
        if (signal.aborted) return;
        if (error instanceof ApiError && error.unreachable) onUnreachable();
        if (error instanceof ApiError && error.sessionEnded) {
          void clear("Your session ended, so the scan was deleted. Start again.");
          return;
        }
        setProblem(toProblem(error));
      } finally {
        if (!signal.aborted) {
          locked.current = false;
          setBusy(false);
        }
      }
    },
    [clear, onUnreachable],
  );

  const preview = useCallback(
    (input: { url: string } | { file: File }) =>
      run(async (signal) => {
        const result =
          "file" in input
            ? await api.previewImage(input.file, signal)
            : await api.previewUrl(input.url, signal);
        if (signal.aborted) return;
        learnProviders(result.candidates.flatMap((c) => c.disclosures));
        setStage({ name: "preview", preview: result });
      }),
    [api, learnProviders, run],
  );

  /** Never replace a newer state with a slower, older response. */
  const accept = useCallback(
    (view: InvestigationView) => {
      if (view.pending_consent) learnProviders(view.pending_consent.options);
      setStage((current) => {
        if (current.name !== "running") return current;
        if (current.view && current.view.revision > view.revision) return current;
        return { ...current, view };
      });
    },
    [learnProviders],
  );

  const follow = useCallback(
    async (id: string, signal: AbortSignal) => {
      let failures = 0;
      while (!signal.aborted) {
        let wait = POLL_MS;
        try {
          const view = await api.investigation(id, signal);
          if (signal.aborted) return;
          accept(view);
          if (view.report_available) {
            const report = await api.report(id, signal);
            if (!signal.aborted) setStage({ name: "report", report });
            return;
          }
          if (view.status === "failed") {
            setStage({ name: "failed" });
            return;
          }
          failures = 0;
          setReconnecting(false);
          if (view.status === "awaiting_consent") wait = POLL_WAITING_MS;
        } catch (error) {
          if (signal.aborted) return;
          if (error instanceof ApiError && (error.sessionEnded || error.status === 404)) {
            void clear("This scan is no longer available. Start again.");
            return;
          }
          if (failures === 0) onUnreachable();
          failures += 1;
          setReconnecting(true);
          wait = Math.min(POLL_MS * 2 ** failures, POLL_MAX_BACKOFF_MS);
        }
        await sleep(wait, signal);
      }
    },
    [accept, api, clear, onUnreachable],
  );

  const analyze = useCallback(
    (source: Preview, candidate: Candidate, allowed: ReadonlySet<string>) =>
      run(async (signal) => {
        const grants = candidate.disclosures
          .filter((option) => allowed.has(option.disclosure_id))
          .map((option) => ({
            disclosure_id: option.disclosure_id,
            decision: "allow" as const,
          }));
        // Retrying the same choices reuses the key, so a lost reply cannot start two scans.
        const fingerprint = JSON.stringify([source.preview_id, candidate.candidate_id, grants]);
        if (attempt.current.fingerprint !== fingerprint) {
          attempt.current = { fingerprint, key: crypto.randomUUID() };
        }
        const started = await api.start(
          {
            preview_id: source.preview_id,
            candidate_id: candidate.candidate_id,
            grants,
            idempotency_key: attempt.current.key,
          },
          signal,
        );
        if (signal.aborted) return;
        setStage({ name: "running", view: null });
        void follow(started.investigation_id, signal);
      }),
    [api, follow, run],
  );

  const running = stage.name === "running" ? stage.view : null;

  const answer = useCallback(
    (allowed: ReadonlySet<string>) =>
      run(async (signal) => {
        const pending = running?.pending_consent;
        if (!running || !pending) return;
        try {
          const view = await api.consent(
            running.investigation_id,
            {
              request_id: pending.request_id,
              revision: running.revision,
              decisions: pending.options.map((option) => ({
                disclosure_id: option.disclosure_id,
                decision: allowed.has(option.disclosure_id) ? "allow" : "deny",
              })),
            },
            signal,
          );
          if (!signal.aborted) accept(view);
        } catch (error) {
          // The scan moved on, for example because its time ran out. Polling shows the result.
          if (error instanceof ApiError && error.status === 409) return;
          throw error;
        }
      }),
    [accept, api, run, running],
  );

  const cancel = useCallback(
    () =>
      run(async (signal) => {
        if (!running) return;
        try {
          const view = await api.cancel(running.investigation_id, signal);
          if (!signal.aborted) accept(view);
        } catch (error) {
          if (error instanceof ApiError && error.code === "already_finished") return;
          throw error;
        }
      }),
    [accept, api, run, running],
  );

  // Leaving or refreshing the page ends the review session (FRD section 10).
  useEffect(() => {
    const leave = () => void api.endSession();
    const restored = (event: PageTransitionEvent) => {
      if (event.persisted) void clear("The scan was deleted when you left the page.");
    };
    window.addEventListener("pagehide", leave);
    window.addEventListener("pageshow", restored);
    return () => {
      window.removeEventListener("pagehide", leave);
      window.removeEventListener("pageshow", restored);
    };
  }, [api, clear]);

  // So does the inactivity limit. This removes the copy shown on screen.
  const holdsData = stage.name !== "input";
  useEffect(() => {
    if (!holdsData) return;
    let last = Date.now();
    const active = () => (last = Date.now());
    const check = () => {
      if (Date.now() - last < api.inactivityMinutes * 60_000) return false;
      void clear(`Cleared after ${api.inactivityMinutes} minutes without activity.`);
      return true;
    };
    const events = ["pointerdown", "keydown", "wheel", "touchmove"] as const;
    // Check first: the event that wakes a sleeping tab must not extend an expired session.
    const onActivity = () => void (check() || active());
    events.forEach((name) => window.addEventListener(name, onActivity, { passive: true }));
    document.addEventListener("visibilitychange", check);
    const timer = setInterval(check, IDLE_CHECK_MS);
    return () => {
      events.forEach((name) => window.removeEventListener(name, onActivity));
      document.removeEventListener("visibilitychange", check);
      clearInterval(timer);
    };
  }, [api, clear, holdsData]);

  return useMemo(
    () => ({
      stage,
      busy,
      problem,
      notice,
      reconnecting,
      providers,
      preview,
      analyze,
      answer,
      cancel,
      clear,
      dismissProblem: () => setProblem(null),
    }),
    [
      stage,
      busy,
      problem,
      notice,
      reconnecting,
      providers,
      preview,
      analyze,
      answer,
      cancel,
      clear,
    ],
  );
}
