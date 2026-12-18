/** Stable API envelopes mirrored from backend/api_models.py. */
export type ReportState = "queued" | "processing" | "ready" | "error";

export interface AnalysisProgress {
  stage: string;
  pct: number;
  message: string;
  nodes_discovered: number;
  files_processed: number;
  log_lines_indexed: number;
}

/** An earlier analysis whose content matches a newly submitted Cluster Report. */
export interface DuplicateReportRef {
  id: string;
  report_name?: string | null;
  status?: string | null;
  uploaded_at?: string | null;
}

export interface UploadResponse {
  id: string;
  status: "processing";
  file_size: number;
  detected_format: string;
  anonymized: boolean;
  /** Ids that WILL be replaced once this analysis is ready (empty when opted out). */
  replaces_report_ids?: string[];
  duplicate_detected?: boolean;
  duplicate_of?: DuplicateReportRef[];
  replace_duplicates?: boolean;
  will_replace_duplicates?: boolean;
  message: string;
}

export interface ReportStatusResponse {
  id?: string;
  status: ReportState;
  progress?: AnalysisProgress | null;
  error?: string | null;
  detected_format?: string | null;
  file_size?: number | null;
  deployment_method?: string | null;
  deployment_confidence?: string | null;
  deployment_signals?: string | null;
}

export interface LogMatch {
  timestamp?: string;
  severity?: string;
  hostname?: string;
  source?: string;
  message?: string;
  line?: string;
  line_number?: number;
  context_before?: string[];
  context_after?: string[];
}

export interface LogSearchResponse {
  matches: LogMatch[];
  total: number;
  nodes_searched: number;
  truncated: boolean;
  /** 0-based index of the first returned match within all matches. */
  offset?: number;
  /** Page size requested (`max_results`). */
  limit?: number;
  /** Highest `offset + limit` the server will scan; matches beyond it need a narrower search. */
  max_window?: number;
  search_mode: "raw" | "parsed";
  search_params: {
    keyword: string;
    regex: boolean;
    severity?: string | null;
    case_sensitive: boolean;
  };
}

/** Whether maximum_memory was compared with host RAM; mirrors parsers.memory_ceiling_assessment(). */
export interface MemoryCeilingAssessment {
  status: "assessed" | "not_assessed";
  deployment_method?: string | null;
  reason?: string | null;
}

/** Whether total swap was compared with the swapEnabled criterion; mirrors parsers.swap_assessment(). */
export type SwapAssessment = MemoryCeilingAssessment;

/** Additive fields on recommendation, triage, and finding rows for stored advice that was relabeled on read. */
export interface HistoricalAdviceFields {
  historical_advice?: boolean;
  historical_note?: string | null;
}

export interface ReportOverview {
  id?: string;
  deployment_method?: string | null;
  deployment_confidence?: string | null;
  deployment_signals?: string | null;
  /** null for reports saved before the assessment existed. */
  memory_ceiling_assessment?: MemoryCeilingAssessment | null;
  /** null for reports saved before the assessment existed. */
  swap_assessment?: SwapAssessment | null;
  health_score?: number | string | null;
  health_grade?: string | null;
  cluster_risk_score?: number | null;
  cluster_overview?: Record<string, unknown>;
  recommendations?: unknown[];
  capabilities?: Record<string, unknown>;
  privacy?: Record<string, unknown>;
  parse_warnings?: unknown[];
  [key: string]: unknown;
}
