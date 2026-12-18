import axios, { AxiosInstance, AxiosProgressEvent, AxiosPromise } from "axios";
import type {
  LogSearchResponse,
  ReportOverview,
  ReportStatusResponse,
  UploadResponse,
} from "@/types/api";

const BACKEND_URL =
  (typeof import.meta !== "undefined" && import.meta.env && import.meta.env.VITE_BACKEND_URL) ||
  "";

const isIntegratedUi =
  typeof window !== "undefined" &&
  (window.location.pathname === "/ui" || window.location.pathname.startsWith("/ui/"));

const API = isIntegratedUi ? "/api" : BACKEND_URL ? `${BACKEND_URL}/api` : "/api";

const api: AxiosInstance = axios.create({
  baseURL: API,
  timeout: 30000,
});

type ReportReplacedEvent = { oldId: string | null; replacedBy: string };
type ReportReplacedListener = (event: ReportReplacedEvent) => void;
const reportReplacedListeners = new Set<ReportReplacedListener>();

export function extractReplacedReportId(error: unknown): string | null {
  const data = (error as any)?.response?.data;
  const detail = data?.detail && typeof data.detail === "object" ? data.detail : data;
  if (detail?.code === "report_replaced" && typeof detail.replaced_by === "string" && detail.replaced_by) {
    return detail.replaced_by;
  }
  return null;
}

export function onReportReplaced(listener: ReportReplacedListener): () => void {
  reportReplacedListeners.add(listener);
  return () => {
    reportReplacedListeners.delete(listener);
  };
}

api.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error?.response?.status === 404) {
      const replacedBy = extractReplacedReportId(error);
      if (replacedBy) {
        const url = String(error?.config?.url || "");
        const match = url.match(/\/(?:glean\/)?reports\/([^/?]+)/);
        const oldId = match ? decodeURIComponent(match[1]) : null;
        reportReplacedListeners.forEach((listener) => {
          try {
            listener({ oldId, replacedBy });
          } catch {
            // Listener failures must not mask the original HTTP error.
          }
        });
      }
    }
    return Promise.reject(error);
  },
);

const DEBUG = (typeof import.meta !== "undefined" && import.meta.env && import.meta.env.DEV) || false;

if (DEBUG) {
  api.interceptors.request.use(
    (config) => {
      console.log(`🚀 ${config.method?.toUpperCase()} ${config.url}`, config.params || "");
      return config;
    },
    (error) => {
      console.error("❌ Request error:", error);
      return Promise.reject(error);
    }
  );

  api.interceptors.response.use(
    (response) => {
      console.log(`✅ ${response.status} ${response.config.url}`);
      return response;
    },
    (error) => {
      console.error("❌ Response error:", {
        url: error.config?.url,
        status: error.response?.status,
        statusText: error.response?.statusText,
        data: error.response?.data,
        message: error.message,
      });

      if (error.response?.data) {
        (error as any).parsedData = error.response.data;
      }

      return Promise.reject(error);
    }
  );
}

export const uploadReport = (
  file: File,
  onProgress?: (progressEvent: AxiosProgressEvent) => void,
  options: { anonymize?: boolean; replaceDuplicates?: boolean } = {}
): AxiosPromise<UploadResponse> => {
  const formData = new FormData();
  formData.append("file", file);
  return api.post("/reports/upload", formData, {
    params: {
      anonymize: options.anonymize ?? false,
      // Only sent when explicitly opting out; the backend default replaces.
      ...(options.replaceDuplicates === false ? { replace_duplicates: false } : {}),
    },
    timeout: 0, // no timeout for uploads — file size is bounded server-side at 10 GB
    ...(onProgress ? { onUploadProgress: onProgress } : {}),
  });
};

export const importReport = (
  path: string,
  options: { anonymize?: boolean; replaceDuplicates?: boolean } = {}
): AxiosPromise<UploadResponse> =>
  api.post("/reports/import", {
    path,
    anonymize: options.anonymize ?? false,
    ...(options.replaceDuplicates === false ? { replace_duplicates: false } : {}),
  });

/** Lists reports newest first. The server returns `X-Total-Count` with the full report count. */
export const listReports = (params?: { limit?: number; offset?: number }) =>
  api.get("/reports", params ? { params } : undefined);

const REPORT_LIST_PAGE = 500;
const REPORT_LIST_MAX_PAGES = 40;

/**
 * Loads every saved report by following `X-Total-Count`, so list filters and
 * KPIs cover the whole store rather than the newest page only.
 */
export async function listAllReports(): Promise<unknown[]> {
  const all: unknown[] = [];
  for (let page = 0; page < REPORT_LIST_MAX_PAGES; page += 1) {
    const res = await listReports({ limit: REPORT_LIST_PAGE, offset: page * REPORT_LIST_PAGE });
    const rows = Array.isArray(res.data) ? res.data : [];
    all.push(...rows);
    const total = Number(res.headers?.["x-total-count"]);
    const done = Number.isFinite(total) ? all.length >= total : rows.length < REPORT_LIST_PAGE;
    if (done || rows.length === 0) break;
  }
  return all;
}
export const getExplainers = () => api.get("/explainers");
export const getReportStatus = (id: string): AxiosPromise<ReportStatusResponse> =>
  api.get(`/reports/${encodeURIComponent(id)}/status`);
export const getReportOverview = (id: string): AxiosPromise<ReportOverview> =>
  api.get(`/reports/${encodeURIComponent(id)}/overview`);
export const rehydrateDiagnostics = (id: string, path: string) =>
  api.post(`/reports/${id}/rehydrate-diagnostics`, { path }, { timeout: 120000 });
export const getReportNodes = (id: string) => api.get(`/reports/${id}/nodes`);
export const getReportStorage = (id: string) =>
  api.get(`/reports/${id}/storage`, { timeout: 120000 });
export const getReportDiskIntelligence = (id: string) =>
  api.get(`/reports/${id}/disk-intelligence`, { timeout: 120000 });
export const getReportQueries = (id: string) => api.get(`/reports/${id}/queries`);
export const getReportLogs = (id: string, params?: Record<string, unknown>) =>
  api.get(`/reports/${id}/logs`, { params });
export const searchReportLogs = (
  id: string,
  params: {
    keyword: string;
    regex?: boolean;
    severity?: string;
    node?: string;
    case_sensitive?: boolean;
    max_results?: number;
    /** 0-based offset into all matches, for paging through results. */
    offset?: number;
    start?: string;
    end?: string;
    context_lines?: number;
  }
): AxiosPromise<LogSearchResponse> => api.get(`/reports/${encodeURIComponent(id)}/logs/search`, { params });
export const getReportPipelines = (id: string) => api.get(`/reports/${id}/pipelines`);
export const getReportRecommendations = (id: string) => api.get(`/reports/${id}/recommendations`);
export const getReportTriage = (id: string) => api.get(`/reports/${id}/triage`);
export const getReportConfig = (id: string) => api.get(`/reports/${id}/config`);
export const deleteReport = (id: string) => api.delete(`/reports/${id}`);
export const compareReports = (fromId: string, toId: string) =>
  api.get("/reports/diff", { params: { from_id: fromId, to_id: toId } });
export const exportReportMarkdown = (id: string) =>
  api.get(`/reports/${id}/export/markdown`, { responseType: "blob" });
export const exportReportHtml = (id: string) =>
  api.get(`/reports/${id}/export/html`, { responseType: "blob" });
export const getTelemetrySettings = () => api.get("/settings/telemetry");
export const updateTelemetrySettings = (enabled: boolean) =>
  api.put("/settings/telemetry", { enabled });
export const getGleanStatus = () => api.get("/glean/status");
export const updateGleanConfig = (body: {
  enabled: boolean;
  url: string;
  auth_mode?: "bearer" | "oauth";
  auto_check?: boolean;
}) =>
  api.put("/glean/config", {
    enabled: body.enabled,
    transport: "http",
    url: body.url,
    ...(body.auth_mode ? { auth_mode: body.auth_mode } : {}),
    ...(typeof body.auto_check === "boolean" ? { auto_check: body.auto_check } : {}),
  });
export const saveGleanToken = (token: string) => api.put("/glean/token", { token });
export const clearGleanToken = () => api.delete("/glean/token");
export const testGleanConnection = () => api.post("/glean/test", {}, { timeout: 20000 });
export const enrichReportWithGlean = (
  id: string,
  options: { caseId?: string; refresh?: boolean; signal?: AbortSignal } = {},
) =>
  api.post(
    `/glean/reports/${encodeURIComponent(id)}/enrich`,
    { case_id: options.caseId ?? "", refresh: Boolean(options.refresh) },
    { signal: options.signal, timeout: 45000 },
  );

export const listQueryTraces = (id: string) => api.get(`/reports/${id}/query-traces`);
export const getQueryTrace = (id: string, traceId: string) =>
  api.get(`/reports/${id}/query-traces/${traceId}`);
export const resolveQueryTrace = (
  id: string,
  selector: {
    trace_id?: string;
    connection_id?: string;
    activity_name?: string;
    query_text?: string;
    normalized_sql?: string;
  }
) => api.post(`/reports/${id}/query-traces/resolve`, selector);

/** Whole-report Markdown packet for Glean Chat handoff. */
export const getGleanPacket = (reportId: string) =>
  api.get(`/reports/${reportId}/export/glean`);

/** Whole-report AI-ready JSON incident packet for LLM root-cause analysis. */
export const getAiExportJson = (reportId: string) =>
  api.get(`/reports/${reportId}/export/json`, { responseType: "blob" });
