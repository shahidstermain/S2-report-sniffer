import { useCallback, useEffect, useRef, useState } from "react";
import { enrichReportWithGlean, getGleanStatus } from "@/lib/api";

const LIVE_BADGE = "Live Glean context — not saved to report.json or exports";
const MISSING_TOKEN_PROMPT =
  "Add your Glean MCP token in Settings → Glean, or switch to Browser OAuth";

type Phase =
  | "idle"
  | "loading"
  | "ready"
  | "partial"
  | "unavailable"
  | "offline"
  | "auth"
  | "timeout"
  | "cancelled"
  | "error";

interface GleanItem {
  title?: string;
  url?: string;
  snippet?: string;
  timestamp?: string;
}

interface GleanFlag {
  title?: string;
  priority?: string;
}

interface GleanFinding {
  title?: string;
  severity?: string;
}

interface GleanEnrichData {
  status?: string;
  summary?: string;
  critical_flags?: GleanFlag[];
  report_findings?: GleanFinding[];
  zendesk?: GleanItem[];
  slack?: GleanItem[];
  parsed?: boolean;
  raw_text?: string;
  error?: string | null;
}

interface GleanStatusData {
  configured?: boolean;
  enabled?: boolean;
  auth_mode?: "bearer" | "oauth";
  auto_check?: boolean;
  token_configured?: boolean;
}

interface GleanContextPanelProps {
  reportId: string;
}

interface HttpError {
  name?: string;
  code?: string;
  response?: { status?: number };
}

export function safeHttpsUrl(raw: string | null | undefined): string | null {
  if (!raw) return null;
  let parsed: URL;
  try {
    parsed = new URL(raw);
  } catch {
    return null;
  }
  if (parsed.protocol !== "https:") return null;
  if (parsed.username || parsed.password) return null;
  if (raw.includes("@")) return null;
  return parsed.href;
}

function asHttpError(error: unknown): HttpError {
  if (typeof error === "object" && error !== null) return error as HttpError;
  return {};
}

function classify(error: unknown, aborted: boolean): Phase {
  if (aborted) return "cancelled";
  const httpError = asHttpError(error);
  if (httpError.name === "CanceledError" || httpError.name === "AbortError" || httpError.code === "ERR_CANCELED") {
    return "cancelled";
  }
  if (httpError.code === "ERR_NETWORK") return "offline";
  if (httpError.code === "ECONNABORTED") return "timeout";
  if (httpError.response?.status === 401) return "auth";
  return "error";
}

function ItemView({ item }: { item: GleanItem }) {
  const href = safeHttpsUrl(item.url);
  const title = item.title || "Untitled";
  return (
    <li className="space-y-1 border-t border-border py-2 first:border-t-0">
      {href ? (
        <a href={href} target="_blank" rel="noreferrer noopener" className="text-sm font-semibold text-primary">
          {title}
        </a>
      ) : (
        <span className="text-sm font-semibold">
          {title}
          {item.url ? <span className="ml-2 font-normal text-muted-foreground">{item.url}</span> : null}
        </span>
      )}
      {item.snippet ? <p className="text-xs text-muted-foreground">{item.snippet}</p> : null}
      {item.timestamp ? <p className="text-xs text-muted-foreground">{item.timestamp}</p> : null}
    </li>
  );
}

function Group({ title, items, testId }: { title: string; items: GleanItem[]; testId: string }) {
  return (
    <section data-testid={testId}>
      <h3 className="text-xs font-bold uppercase tracking-widest text-muted-foreground">{title}</h3>
      {items.length === 0 ? (
        <p className="mt-1 text-xs text-muted-foreground">No matching items.</p>
      ) : (
        <ul className="mt-1">
          {items.map((item, index) => (
            <ItemView key={`${item.url || item.title || "item"}-${index}`} item={item} />
          ))}
        </ul>
      )}
    </section>
  );
}

export default function GleanContextPanel({ reportId }: GleanContextPanelProps) {
  const [caseId, setCaseId] = useState("");
  const [phase, setPhase] = useState<Phase>("idle");
  const [result, setResult] = useState<GleanEnrichData | null>(null);
  const [gleanStatus, setGleanStatus] = useState<GleanStatusData | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const requestSeq = useRef(0);
  const autoCheckedRef = useRef<string | null>(null);

  const runCheck = useCallback(
    async (overrideCaseId?: string) => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;
      const requestId = requestSeq.current + 1;
      requestSeq.current = requestId;
      setPhase("loading");
      try {
        const response = await enrichReportWithGlean(reportId, {
          caseId: (overrideCaseId ?? caseId).trim(),
          signal: controller.signal,
        });
        if (requestId !== requestSeq.current) return;
        const data = (response.data ?? {}) as GleanEnrichData;
        setResult(data);
        if (data.status === "partial") setPhase("partial");
        else if (data.status === "unavailable") setPhase("unavailable");
        else setPhase("ready");
      } catch (error: unknown) {
        if (requestId !== requestSeq.current && !controller.signal.aborted) return;
        setResult(null);
        setPhase(classify(error, controller.signal.aborted));
      }
    },
    [caseId, reportId],
  );

  useEffect(() => {
    let cancelled = false;
    if (typeof getGleanStatus !== "function") return undefined;
    Promise.resolve(getGleanStatus())
      .then((res) => {
        if (cancelled) return;
        const data = (res?.data ?? null) as GleanStatusData | null;
        setGleanStatus(data);
        const readyForAuto =
          Boolean(data?.enabled) &&
          Boolean(data?.auto_check) &&
          (data?.auth_mode === "oauth" || Boolean(data?.token_configured));
        if (readyForAuto && autoCheckedRef.current !== reportId) {
          autoCheckedRef.current = reportId;
          void runCheck("");
        }
      })
      .catch(() => {
        if (!cancelled) setGleanStatus(null);
      });
    return () => {
      cancelled = true;
    };
  }, [reportId, runCheck]);

  function cancel() {
    abortRef.current?.abort();
    requestSeq.current += 1;
    setPhase("cancelled");
  }

  const missingBearerToken =
    Boolean(gleanStatus?.enabled) &&
    (gleanStatus?.auth_mode ?? "bearer") === "bearer" &&
    gleanStatus?.token_configured === false;

  const critical = result?.critical_flags ?? [];
  const message =
    phase === "offline"
      ? "Glean MCP is unreachable from this machine."
      : phase === "auth"
        ? missingBearerToken
          ? MISSING_TOKEN_PROMPT
          : "Glean sign-in is required before Zendesk and Slack can be checked."
        : phase === "timeout"
          ? "The Glean check timed out."
          : phase === "cancelled"
            ? "The Glean check was cancelled."
            : phase === "partial"
              ? "Some Glean results were incomplete."
              : phase === "unavailable"
                ? result?.error || "Glean MCP is not available."
                : phase === "error"
                  ? "The Glean check failed."
                  : "";

  return (
    <section className="space-y-3 rounded-lg border border-primary/25 bg-card p-4" data-testid="glean-context-panel">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold">Live Zendesk &amp; Slack Context via Glean</h2>
          <p data-testid="glean-live-badge" className="text-xs font-semibold text-primary">
            {LIVE_BADGE}
          </p>
        </div>
        {gleanStatus?.enabled ? (
          <span
            className="rounded-full border border-primary/30 bg-primary/10 px-2.5 py-0.5 text-[11px] font-medium text-primary"
            data-testid="glean-mode-pill"
          >
            {gleanStatus.auth_mode === "oauth" ? "Browser OAuth" : "Bearer token (Keychain)"}
          </span>
        ) : null}
      </div>
      {missingBearerToken ? (
        <p
          className="rounded-md border border-amber-400/40 bg-amber-400/10 px-3 py-2 text-xs text-amber-900 dark:text-amber-200"
          data-testid="glean-missing-token-prompt"
        >
          {MISSING_TOKEN_PROMPT}
        </p>
      ) : null}
      <div className="flex flex-col gap-2 sm:flex-row sm:items-end">
        <label className="flex flex-1 flex-col gap-1 text-xs font-semibold" htmlFor="glean-case-id">
          Case ID
          <input
            id="glean-case-id"
            value={caseId}
            onChange={(event) => setCaseId(event.target.value)}
            placeholder="123456 or #123456"
            className="rounded-md border border-border bg-background px-2 py-1.5 text-sm font-normal"
            data-testid="glean-case-id"
          />
        </label>
        <button
          type="button"
          onClick={phase === "loading" ? cancel : () => void runCheck()}
          className="rounded-md bg-[var(--ss-purple-fill)] px-3 py-2 text-sm font-semibold text-white"
        >
          {phase === "loading" ? "Cancel" : "Check Zendesk & Slack via Glean"}
        </button>
      </div>
      {message ? (
        <p className="text-sm" data-testid="glean-status-message">
          {message}
        </p>
      ) : null}
      {critical.length > 0 ? (
        <p className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm" data-testid="glean-critical">
          Active P0 or P1 in the last 14 days.
        </p>
      ) : null}
      {(result?.report_findings ?? []).length > 0 ? (
        <section data-testid="glean-report-findings">
          <h3 className="text-xs font-bold uppercase tracking-widest text-muted-foreground">
            Cluster Report findings used
          </h3>
          <ul className="mt-1 space-y-1">
            {(result?.report_findings ?? []).map((finding, index) => (
              <li key={`${finding.title || "finding"}-${index}`} className="text-sm">
                {finding.severity ? (
                  <span className="mr-2 text-[10px] font-bold uppercase text-muted-foreground">{finding.severity}</span>
                ) : null}
                {finding.title}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      {result?.summary ? <p data-testid="glean-summary">{result.summary}</p> : null}
      {result ? (
        <div className="grid gap-4 md:grid-cols-2">
          <Group title="Zendesk" items={result.zendesk ?? []} testId="glean-zendesk" />
          <Group title="Slack" items={result.slack ?? []} testId="glean-slack" />
        </div>
      ) : null}
      {result && result.parsed === false && result.raw_text ? (
        <section data-testid="glean-raw-text">
          <h3 className="text-xs font-bold uppercase tracking-widest text-muted-foreground">Returned text (not parsed)</h3>
          <pre className="mt-1 max-h-64 overflow-auto whitespace-pre-wrap break-words rounded-md border border-border bg-background p-2 text-xs">
            {result.raw_text}
          </pre>
        </section>
      ) : null}
    </section>
  );
}
