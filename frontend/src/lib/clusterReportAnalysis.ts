/**
 * Builds the Cluster Report analysis view from saved overview, recommendations,
 * triage, nodes, and logs payloads. It does not re-score findings or fill gaps.
 */

export const NOT_PRESENT = "not present in report";
export const NO_FINDINGS_SENTENCE =
  "No report-backed findings were identified in the data reviewed.";
export const NO_ROOT_CAUSE = "The report does not establish a root cause.";
export const IMPACT_NOT_ESTABLISHED = "not established from this report";
export const NO_CORRELATION = "none established";
export const THRESHOLDS_NOT_APPLIED = "not applied";
const METHOD_NOTE =
  "This view reads the saved overview, recommendations, triage, nodes, and logs payloads. It does not re-run checkers. The related_findings links on saved findings group findings that share a node or priority tag; they are not treated as correlation.";
const CONFIDENCE_SCALE_NOTE =
  "Confidence labels map the saved confidence value: High at 0.8 or above, Medium at 0.5 or above, otherwise Low.";

const INLINE_EVIDENCE_LIMIT = 400;
const TIMELINE_LIMIT = 50;
const KEY_FINDING_GROUP_LIMIT = 5;
const ROUTINE_LOG_SEVERITIES = new Set(["INFO", "DEBUG", "TRACE", "VERBOSE"]);

const SEVERITY_RANK: Record<string, number> = {
  critical: 0,
  warning: 1,
  info: 2,
};

const COLLECTOR_EFFECT: Record<string, string> = {
  mv_nodes: "confirming node inventory and roles from MV_NODES",
  cluster_status: "confirming online and offline node state from cluster status",
  show_variables: "confirming engine configuration from SHOW VARIABLES",
  processlist: "confirming the query and transaction snapshot from the processlist",
  tracelogs: "confirming timed tracelog evidence",
};

const CONFIG_VIEWS = new Set([
  "show_variables",
  "memsql.cnf",
  "sysctl",
  "config",
  "os_checks",
]);

const TIME_PATTERNS = [
  /\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?/,
  /[A-Z][a-z]{2}\s+\d{1,2}\s+\d{2}:\d{2}:\d{2}/,
];

const PLACEHOLDER = new Set(["", "unknown", "n/a", "na", "null", "none", "undefined", "-"]);

export type OverallStatus = "Healthy" | "Findings identified" | "Incomplete analysis";
export type FindingStatus = "Observed" | "Suspected" | "Not established";

export interface AnalysisSource {
  overview?: unknown;
  recommendations?: unknown;
  triage?: unknown;
  nodes?: unknown;
  logs?: unknown;
  loadNotes?: string[];
}

export interface OverviewField {
  id: string;
  label: string;
  value: string;
}

export interface KeyBullet {
  statement: string;
  severity: string;
  timeOrComponent: string;
  count: number;
}

export interface ContextRow {
  attribute: string;
  value: string;
  source: string;
}

export interface TimelineRow {
  time: string;
  component: string;
  event: string;
  source: string;
}

export interface FindingBlock {
  id: string;
  title: string;
  severity: string;
  status: FindingStatus;
  componentAndTime: string;
  evidence: string;
  sourceLocation: string;
  interpretation: string;
  rootCause: string;
  impact: string;
  confidence: string;
  correlation: string;
  limitations: string;
  /** Saved advice corrected on read: null when unset, "" when flagged without note text. */
  historicalNote: string | null;
}

export interface NamedGap {
  gap: string;
  prevents: string;
}

export interface EvidenceDetail {
  id: string;
  title: string;
  text: string;
}

export interface SkippedFile {
  file: string;
  reason: string;
}

export interface TermNote {
  term: string;
  meaning: string;
}

export interface ClusterReportAnalysisModel {
  overallStatus: OverallStatus;
  overviewFields: OverviewField[];
  lead: string | null;
  noFindingsSentence: string | null;
  findingsUnavailable: boolean;
  bullets: KeyBullet[];
  moreFindingsNote: string | null;
  sectionsAnalyzed: string[];
  timeRange: string;
  componentsRepresented: string;
  missingData: string[];
  freshness: string;
  contextRows: ContextRow[];
  timeline: TimelineRow[] | null;
  timelineNote: string | null;
  findings: FindingBlock[];
  evidenceDetails: EvidenceDetail[];
  gaps: NamedGap[];
  method: string;
  review: string;
  parsing: string;
  thresholds: string[];
  confidenceScale: string | null;
  appendixExcerpts: EvidenceDetail[];
  filesNotAnalyzed: SkippedFile[];
  terms: TermNote[];
}

interface TimedDraft {
  timeRaw: string;
  sortKey: number;
  component: string;
  event: string;
  source: string;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function asRecords(value: unknown): Record<string, unknown>[] {
  if (Array.isArray(value)) return value.filter(isRecord);
  if (isRecord(value) && Array.isArray(value.rows)) return value.rows.filter(isRecord);
  return [];
}

function text(value: unknown): string {
  if (typeof value === "string") return value.trim();
  if (typeof value === "number" && Number.isFinite(value)) return String(value);
  return "";
}

function presentText(value: unknown): string {
  const raw = text(value);
  if (PLACEHOLDER.has(raw.toLowerCase())) return "";
  return raw;
}

function hasZone(value: string): boolean {
  return /Z$/i.test(value) || /[+-]\d{2}:?\d{2}$/.test(value);
}

export function formatTimeWithZone(raw: string): string {
  const value = raw.trim();
  if (!value) return NOT_PRESENT;
  if (hasZone(value)) return value;
  return `${value} (timezone not present in report)`;
}

function firstTimestamp(value: string): string {
  for (const pattern of TIME_PATTERNS) {
    const match = value.match(pattern);
    if (match?.[0]) return match[0];
  }
  return "";
}

function captureFromName(name: string): string {
  const iso = name.match(
    /\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?/,
  );
  if (iso?.[0]) return iso[0].replace(" ", "T");
  const compact = name.match(
    /(\d{4})(\d{2})(\d{2})[T-](\d{2})(\d{2})(\d{2})(Z|[+-]\d{2}:?\d{2})?/,
  );
  if (!compact) return "";
  const [, year, month, day, hour, minute, second, zone] = compact;
  return `${year}-${month}-${day}T${hour}:${minute}:${second}${zone || ""}`;
}

function engineVersionText(value: unknown): string {
  const raw = presentText(value);
  if (!raw || !/\d+\.\d+/.test(raw)) return "";
  return raw;
}

function recordList(source: AnalysisSource, key: "overview" | "recommendations" | "triage" | "nodes" | "logs"): Record<string, unknown> {
  const value = source[key];
  return isRecord(value) ? value : {};
}

function clusterOverview(overview: Record<string, unknown>): Record<string, unknown> {
  return isRecord(overview.cluster_overview) ? overview.cluster_overview : {};
}

function coverageRecord(recommendations: Record<string, unknown>): Record<string, unknown> | null {
  return isRecord(recommendations.health_coverage) ? recommendations.health_coverage : null;
}

function recommendationsAvailable(source: AnalysisSource): boolean {
  const recommendations = source.recommendations;
  if (isRecord(recommendations) && Array.isArray(recommendations.recommendations)) return true;
  const endpointFailed = (source.loadNotes || []).some((note) => note.toLowerCase().includes("recommendations"));
  if (recommendations == null && endpointFailed) {
    return Array.isArray(recordList(source, "overview").recommendations);
  }
  return Array.isArray(recordList(source, "overview").recommendations);
}

function findingRecords(source: AnalysisSource): Record<string, unknown>[] {
  const recommendations = recordList(source, "recommendations");
  const fromEndpoint = asRecords(recommendations.recommendations);
  if (fromEndpoint.length > 0 || Array.isArray(recommendations.recommendations)) return fromEndpoint;
  return asRecords(recordList(source, "overview").recommendations);
}

function isScoreBearing(finding: Record<string, unknown>): boolean {
  const severity = text(finding.severity).toLowerCase();
  if (severity in SEVERITY_RANK) return true;
  return typeof finding.risk_score === "number" && finding.risk_score > 0;
}

function evidenceRaw(finding: Record<string, unknown>): string {
  return typeof finding.evidence === "string" ? finding.evidence : "";
}

function isSupported(finding: Record<string, unknown>): boolean {
  return evidenceRaw(finding).trim().length > 0;
}

function triagePriority(finding: Record<string, unknown>): number {
  const triage = isRecord(finding.triage) ? finding.triage : {};
  const priority = triage.priority;
  return typeof priority === "number" && Number.isFinite(priority) ? priority : 9;
}

function compareFindings(a: Record<string, unknown>, b: Record<string, unknown>): number {
  const severityA = SEVERITY_RANK[text(a.severity).toLowerCase()] ?? 9;
  const severityB = SEVERITY_RANK[text(b.severity).toLowerCase()] ?? 9;
  if (severityA !== severityB) return severityA - severityB;
  const priorityA = triagePriority(a);
  const priorityB = triagePriority(b);
  if (priorityA !== priorityB) return priorityA - priorityB;
  const riskA = typeof a.risk_score === "number" ? a.risk_score : 0;
  const riskB = typeof b.risk_score === "number" ? b.risk_score : 0;
  if (riskA !== riskB) return riskB - riskA;
  return findingId(a).localeCompare(findingId(b));
}

function findingId(finding: Record<string, unknown>): string {
  const checker = presentText(finding.checker_id);
  if (checker) return checker;
  const id = text(finding.id);
  return id || NOT_PRESENT;
}

function findingTitle(finding: Record<string, unknown>): string {
  return presentText(finding.title) || presentText(finding.description) || NOT_PRESENT;
}

function groundingOf(finding: Record<string, unknown>): { basis: string; criterion: string; source: string } {
  const grounding = isRecord(finding.grounding) ? finding.grounding : {};
  return {
    basis: text(grounding.basis),
    criterion: text(grounding.criterion),
    source: text(grounding.source),
  };
}

function findingStatus(finding: Record<string, unknown>): FindingStatus {
  if (!isSupported(finding)) return "Not established";
  if (groundingOf(finding).basis === "heuristic") return "Suspected";
  return "Observed";
}

function confidenceText(finding: Record<string, unknown>): string {
  const value = finding.confidence;
  if (typeof value !== "number" || !Number.isFinite(value)) {
    return "Not present in report: the saved finding has no confidence value.";
  }
  const label = value >= 0.8 ? "High" : value >= 0.5 ? "Medium" : "Low";
  return `${label}: the saved finding records confidence ${value}.`;
}

function nodeRecords(source: AnalysisSource): Record<string, unknown>[] {
  const fromNodes = asRecords(recordList(source, "nodes").nodes);
  if (fromNodes.length > 0) return fromNodes;
  const overview = recordList(source, "overview");
  const inventory = asRecords(overview.topology_inventory);
  if (inventory.length > 0) return inventory;
  return asRecords(clusterOverview(overview).nodes_detail);
}

function nodeCountText(source: AnalysisSource): string {
  const nodes = nodeRecords(source);
  if (nodes.length > 0) return String(nodes.length);
  const overview = recordList(source, "overview");
  const co = clusterOverview(overview);
  const raw = overview.node_count ?? co.total_nodes;
  if (typeof raw === "number" && raw > 0) return String(raw);
  return NOT_PRESENT;
}

function roleLabel(node: Record<string, unknown>): string {
  return presentText(node.role) || presentText(node.type) || "role not present in report";
}

function hostLabel(node: Record<string, unknown>): string {
  return (
    presentText(node.hostname) ||
    presentText(node.ip_addr) ||
    presentText(node.node_id) ||
    presentText(node.id) ||
    NOT_PRESENT
  );
}

function roleSummary(nodes: Record<string, unknown>[]): string {
  if (nodes.length === 0) return NOT_PRESENT;
  const counts = new Map<string, number>();
  for (const node of nodes) {
    const role = roleLabel(node);
    counts.set(role, (counts.get(role) || 0) + 1);
  }
  return [...counts.entries()].map(([role, count]) => `${count} ${role}`).join(", ");
}

function componentList(source: AnalysisSource): string {
  const nodes = nodeRecords(source);
  if (nodes.length === 0) {
    const logNodes = asRecords(recordList(source, "logs").log_nodes);
    if (logNodes.length === 0) return NOT_PRESENT;
    return logNodes
      .map((node) => `${hostLabel(node)} (${roleLabel(node)})`)
      .join("; ");
  }
  const shown = nodes.slice(0, 12).map((node) => `${hostLabel(node)} (${roleLabel(node)})`);
  if (nodes.length > shown.length) {
    shown.push(`${nodes.length - shown.length} additional nodes recorded`);
  }
  return shown.join("; ");
}

function clusterIdentity(overview: Record<string, unknown>): string {
  const co = clusterOverview(overview);
  const candidates = [
    co.cluster_name,
    co.clusterName,
    co.workspace_name,
    co.workspaceName,
    co.workspace_id,
    co.cluster_id,
    overview.cluster_name,
    overview.workspace_name,
    overview.workspace_id,
    overview.cluster_id,
  ];
  for (const candidate of candidates) {
    const value = presentText(candidate);
    if (value && value !== "0") return value;
  }
  return NOT_PRESENT;
}

function versionWithSource(source: AnalysisSource): { value: string; source: string } {
  const overview = recordList(source, "overview");
  const co = clusterOverview(overview);
  const fromOverview = engineVersionText(overview.version);
  if (fromOverview) return { value: fromOverview, source: "overview.version" };
  const fromCluster = engineVersionText(co.version);
  if (fromCluster) return { value: fromCluster, source: "cluster_overview.version" };
  const versions = new Set<string>();
  for (const node of nodeRecords(source)) {
    const version = engineVersionText(node.version);
    if (version) versions.add(version);
  }
  if (versions.size === 0) return { value: NOT_PRESENT, source: "overview.version, nodes.version" };
  return { value: [...versions].join(", "), source: "nodes.version" };
}

function versionFrom(source: AnalysisSource): string {
  return versionWithSource(source).value;
}

function toolVersion(overview: Record<string, unknown>): string {
  const candidates = [overview.tool_version, overview.sniffer_version, overview.app_version];
  for (const candidate of candidates) {
    const value = presentText(candidate);
    if (value && /\d+\.\d+/.test(value)) return value;
  }
  return "";
}

function explicitCapture(overview: Record<string, unknown>): { value: string; source: string } | null {
  const co = clusterOverview(overview);
  const fields: { key: string; bag: Record<string, unknown>; source: string }[] = [
    { key: "collected_at", bag: overview, source: "overview.collected_at" },
    { key: "report_timestamp", bag: overview, source: "overview.report_timestamp" },
    { key: "capture_time", bag: overview, source: "overview.capture_time" },
    { key: "generated_at", bag: overview, source: "overview.generated_at" },
    { key: "collection_time", bag: overview, source: "overview.collection_time" },
    { key: "collected_at", bag: co, source: "cluster_overview.collected_at" },
  ];
  for (const field of fields) {
    const value = presentText(field.bag[field.key]);
    if (value) return { value, source: field.source };
  }
  return null;
}

function reportCaptured(overview: Record<string, unknown>): string {
  const explicit = explicitCapture(overview);
  if (explicit) return `${formatTimeWithZone(explicit.value)} (source: ${explicit.source})`;
  const fromName = captureFromName(text(overview.report_name));
  if (fromName) return `${formatTimeWithZone(fromName)} (from report filename)`;
  return NOT_PRESENT;
}

function reportSource(overview: Record<string, unknown>): string {
  const name = presentText(overview.report_name);
  const format = presentText(overview.detected_format);
  if (name && format) return `${name} (${format})`;
  return name || format || NOT_PRESENT;
}

function analysisRun(overview: Record<string, unknown>): string {
  const uploaded = presentText(overview.uploaded_at);
  const version = toolVersion(overview);
  const when = uploaded ? formatTimeWithZone(uploaded) : NOT_PRESENT;
  const tool = version || NOT_PRESENT;
  return `${when}. Tool version: ${tool}.`;
}

function logTimeframe(overview: Record<string, unknown>): { start: string; end: string } {
  const timeframe = isRecord(overview.log_timeframe) ? overview.log_timeframe : {};
  let start = presentText(timeframe.cluster_first) || presentText(timeframe.first_log_entry);
  let end = presentText(timeframe.cluster_last) || presentText(timeframe.last_log_entry);
  const perNode = isRecord(timeframe.per_node) ? timeframe.per_node : {};
  const starts: string[] = [];
  const ends: string[] = [];
  for (const value of Object.values(perNode)) {
    if (!isRecord(value)) continue;
    const first = presentText(value.first_log_entry);
    const last = presentText(value.last_log_entry);
    if (first) starts.push(first);
    if (last) ends.push(last);
  }
  if (!start && starts.length > 0) start = [...starts].sort()[0] || "";
  if (!end && ends.length > 0) {
    const ordered = [...ends].sort();
    end = ordered[ordered.length - 1] || "";
  }
  return { start, end };
}

function timeRangeText(overview: Record<string, unknown>): string {
  const range = logTimeframe(overview);
  if (!range.start && !range.end) return NOT_PRESENT;
  const start = range.start ? formatTimeWithZone(range.start) : NOT_PRESENT;
  const end = range.end ? formatTimeWithZone(range.end) : NOT_PRESENT;
  return `${start} - ${end}`;
}

function missingCollectors(recommendations: Record<string, unknown>): string[] {
  const coverage = coverageRecord(recommendations);
  if (!coverage || !Array.isArray(coverage.missing_critical_collectors)) return [];
  return coverage.missing_critical_collectors.map(text).filter(Boolean);
}

function isSparseInput(overview: Record<string, unknown>): boolean {
  return text(overview.input_mode) === "sparse" || text(overview.detected_format) === "sparse";
}

function assessmentComplete(source: AnalysisSource): boolean {
  const overview = recordList(source, "overview");
  const status = text(overview.status);
  if (status && status !== "ready") return false;
  if (isSparseInput(overview)) return false;
  const capabilities = isRecord(overview.capabilities) ? overview.capabilities : null;
  if (capabilities?.partial === true) return false;
  if (Array.isArray(overview.parse_warnings) && overview.parse_warnings.length > 0) return false;
  const coverage = coverageRecord(recordList(source, "recommendations"));
  if (!coverage) return false;
  if (text(coverage.level) !== "high") return false;
  if (missingCollectors(recordList(source, "recommendations")).length > 0) return false;
  return true;
}

function overallStatus(source: AnalysisSource, findings: Record<string, unknown>[]): OverallStatus {
  if (!assessmentComplete(source)) return "Incomplete analysis";
  if (findings.some(isSupported)) return "Findings identified";
  if (findings.some(isScoreBearing)) return "Incomplete analysis";
  return "Healthy";
}

function sectionsAnalyzed(source: AnalysisSource): string[] {
  const overview = recordList(source, "overview");
  const sections: string[] = [];
  if (Object.keys(clusterOverview(overview)).length > 0) sections.push("cluster_overview");
  if (nodeRecords(source).length > 0) sections.push("nodes");
  const logs = recordList(source, "logs");
  const logRows = asRecords(logs.logs);
  const logTotal = typeof logs.total === "number" ? logs.total : logRows.length;
  if (logTotal > 0) sections.push("tracelogs (logs payload)");
  if (asRecords(overview.events).length > 0 || asRecords(overview.node_events).length > 0) {
    sections.push("MV_EVENTS");
  }
  if (asRecords(overview.dmesg_events).length > 0) sections.push("dmesg_events");
  const recommendations = recordList(source, "recommendations");
  if (Array.isArray(recommendations.recommendations) || asRecords(overview.recommendations).length > 0) {
    sections.push("recommendations");
  }
  if (isRecord(overview.log_summary) && Object.keys(overview.log_summary).length > 0) {
    sections.push("log_summary");
  }
  if (recordList(source, "triage").summary) sections.push("triage");
  return sections;
}

function dmesgUnavailableCount(overview: Record<string, unknown>): number {
  const availability = overview.collector_availability;
  if (!isRecord(availability)) return 0;
  const dmesg = availability.dmesg;
  if (!isRecord(dmesg)) return 0;
  return typeof dmesg.unavailable === "number" && dmesg.unavailable > 0 ? dmesg.unavailable : 0;
}

function warningTexts(overview: Record<string, unknown>): string[] {
  if (!Array.isArray(overview.parse_warnings)) return [];
  return overview.parse_warnings.map((warning) => {
    if (typeof warning === "string" && warning.trim()) return warning.trim();
    if (isRecord(warning) && typeof warning.message === "string" && warning.message.trim()) {
      return warning.message.trim();
    }
    return "A parse warning was recorded in a form this view could not read.";
  });
}

function missingDataLines(source: AnalysisSource): string[] {
  const lines: string[] = [];
  const recommendations = recordList(source, "recommendations");
  const coverage = coverageRecord(recommendations);
  if (!coverage) {
    lines.push(
      "Coverage level was not present in the recommendations payload. Effect: this view cannot treat the analysis as complete.",
    );
  } else {
    const missing = missingCollectors(recommendations);
    if (missing.length === 0 && text(coverage.level) === "high") {
      lines.push("No missing critical collectors were recorded in health_coverage.");
    }
    for (const name of missing) {
      const effect = COLLECTOR_EFFECT[name] || "using that collector as evidence";
      lines.push(`Missing critical collector: ${name}. Effect: the saved report does not support ${effect}.`);
    }
    if (text(coverage.level) && text(coverage.level) !== "high") {
      lines.push(
        `health_coverage.level is ${text(coverage.level)}. Effect: collector coverage is partial, so the analysis stays incomplete.`,
      );
    }
  }
  const overview = recordList(source, "overview");
  if (isSparseInput(overview)) {
    lines.push(
      "The input was recorded as sparse (a single file rather than a full Cluster Report). Effect: sections without supplied data were not assessed.",
    );
  }
  const capabilities = isRecord(overview.capabilities) ? overview.capabilities : null;
  if (capabilities?.partial === true) {
    lines.push("capabilities.partial is true. Effect: the saved report marks the input as partial.");
  }
  const dmesgUnavailable = dmesgUnavailableCount(overview);
  if (dmesgUnavailable > 0) {
    lines.push(
      `dmesg stdout was unavailable on ${dmesgUnavailable} node record(s). Effect: kernel lines from those nodes are not in dmesg_events.`,
    );
  }
  for (const warning of warningTexts(overview)) {
    lines.push(`Parse warning: ${warning}`);
  }
  for (const note of source.loadNotes || []) {
    lines.push(`${note} Effect: that payload cannot be used as evidence.`);
  }
  if (lines.length === 0) {
    lines.push("No missing, unreadable, or partial section was named in the saved payloads.");
  }
  return lines;
}

function freshnessText(source: AnalysisSource, latestEvent: string): string {
  const overview = recordList(source, "overview");
  const reportStamp = explicitCapture(overview)?.value || captureFromName(text(overview.report_name));
  if (!reportStamp && !latestEvent) return NOT_PRESENT;
  if (!reportStamp) {
    return `Latest timed event: ${formatTimeWithZone(latestEvent)}. The report capture time was not present, so no freshness comparison was made. The upload time records when the file reached this tool, not when the report was captured.`;
  }
  if (!latestEvent) {
    return `Report timestamp: ${formatTimeWithZone(reportStamp)}. Event timestamps were not present for comparison.`;
  }
  if (!hasZone(reportStamp) || !hasZone(latestEvent)) {
    return `Report timestamp: ${formatTimeWithZone(reportStamp)}. Latest timed event: ${formatTimeWithZone(latestEvent)}. A freshness comparison was not made because a timezone marker is missing.`;
  }
  const reportMs = Date.parse(reportStamp);
  const eventMs = Date.parse(latestEvent);
  if (!Number.isFinite(reportMs) || !Number.isFinite(eventMs)) {
    return `Report timestamp: ${formatTimeWithZone(reportStamp)}. Latest timed event: ${formatTimeWithZone(latestEvent)}. The timestamps could not be ordered.`;
  }
  const relation = reportMs === eventMs ? "equal to" : reportMs > eventMs ? "after" : "before";
  return `Report timestamp: ${formatTimeWithZone(reportStamp)}. Latest timed event: ${formatTimeWithZone(latestEvent)}. The report timestamp is ${relation} the latest timed event.`;
}

function pushTimed(
  drafts: TimedDraft[],
  timeRaw: string,
  component: string,
  event: string,
  source: string,
): void {
  const time = timeRaw.trim();
  const observed = event.trim();
  if (!time || !observed) return;
  const parsed = Date.parse(time);
  drafts.push({
    timeRaw: time,
    sortKey: Number.isFinite(parsed) ? parsed : Number.POSITIVE_INFINITY,
    component: component.trim() || NOT_PRESENT,
    event: observed,
    source,
  });
}

function eventComponent(event: Record<string, unknown>): string {
  const nodeId = text(event.node_id);
  if (nodeId) return `node_id ${nodeId}`;
  return text(event.hostname);
}

function collectTimeline(source: AnalysisSource): { rows: TimelineRow[] | null; note: string | null; latest: string } {
  const overview = recordList(source, "overview");
  const drafts: TimedDraft[] = [];
  for (const event of asRecords(overview.node_events)) {
    pushTimed(
      drafts,
      text(event.event_time),
      eventComponent(event),
      [text(event.event_type), text(event.description)].filter(Boolean).join(": "),
      "overview.node_events",
    );
  }
  const rebalance = isRecord(overview.rebalance_events) ? overview.rebalance_events : {};
  for (const event of asRecords(rebalance.events)) {
    pushTimed(
      drafts,
      text(event.event_time),
      eventComponent(event),
      [text(event.event_type), text(event.description)].filter(Boolean).join(": "),
      "overview.rebalance_events",
    );
  }
  for (const event of asRecords(overview.dmesg_events)) {
    const line = text(event.line) || text(event.title);
    const stamp = text(event.timestamp) || firstTimestamp(line);
    pushTimed(
      drafts,
      stamp,
      text(event.hostname),
      line,
      "overview.dmesg_events",
    );
  }
  const logs = recordList(source, "logs");
  const logRows = asRecords(logs.logs);
  let routineSkipped = 0;
  for (const row of logRows) {
    if (ROUTINE_LOG_SEVERITIES.has(text(row.severity).toUpperCase())) {
      routineSkipped += 1;
      continue;
    }
    const message = typeof row.message === "string" ? row.message : text(row.message);
    pushTimed(
      drafts,
      text(row.timestamp),
      [text(row.hostname), text(row.role)].filter(Boolean).join(" "),
      message,
      text(row.source) || "logs.logs",
    );
  }
  if (drafts.length === 0) return { rows: null, note: null, latest: "" };
  const notes: string[] = [];
  const logTotal = typeof logs.total === "number" ? logs.total : logRows.length;
  if (logRows.length > 0 && logTotal > logRows.length) {
    notes.push(
      `Tracelog rows come from the first page returned by the logs endpoint (${logRows.length} of ${logTotal} indexed rows).`,
    );
  }
  if (routineSkipped > 0) {
    notes.push(`${routineSkipped} INFO, DEBUG, or TRACE tracelog rows are not listed.`);
  }
  drafts.sort((a, b) => a.sortKey - b.sortKey || a.timeRaw.localeCompare(b.timeRaw));
  const seen = new Set<string>();
  const unique = drafts.filter((draft) => {
    const key = `${draft.timeRaw}|${draft.component}|${draft.event}|${draft.source}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
  const shown = unique.slice(0, TIMELINE_LIMIT);
  const latestParsable = [...unique].reverse().find((draft) => Number.isFinite(draft.sortKey) && draft.sortKey !== Number.POSITIVE_INFINITY);
  return {
    rows: shown.map((draft) => ({
      time: formatTimeWithZone(draft.timeRaw),
      component: draft.component,
      event: draft.event,
      source: draft.source,
    })),
    note: [
      unique.length > shown.length
        ? `${shown.length} of ${unique.length} timed events are listed, earliest first.`
        : "",
      ...notes,
    ]
      .filter(Boolean)
      .join(" ") || null,
    latest: latestParsable?.timeRaw || unique[unique.length - 1]?.timeRaw || "",
  };
}

function relatedViews(finding: Record<string, unknown>): string[] {
  return Array.isArray(finding.related_views) ? finding.related_views.map(text).filter(Boolean) : [];
}

function sourceLocation(finding: Record<string, unknown>): string {
  const views = relatedViews(finding);
  return views.length > 0 ? `Report sections recorded on the finding: ${views.join(", ")}.` : NOT_PRESENT;
}

function impactText(finding: Record<string, unknown>): string {
  const triage = isRecord(finding.triage) ? finding.triage : {};
  const candidates = [finding.possible_impact, finding.impact, triage.impact];
  const evidence = evidenceRaw(finding);
  const description = text(finding.description);
  for (const candidate of candidates) {
    const value = text(candidate);
    if (!value || value.split(/\s+/).length < 3) continue;
    if (evidence.includes(value) || description.includes(value)) return value;
  }
  return IMPACT_NOT_ESTABLISHED;
}

function limitationText(finding: Record<string, unknown>, missing: string[], sparse: boolean): string {
  const views = relatedViews(finding).map((view) => view.toLowerCase());
  const limits: string[] = [];
  if (sparse) {
    const sections = relatedViews(finding);
    const named = sections.length > 0 ? ` (${sections.join(", ")})` : "";
    limits.push(
      `The input was recorded as sparse, so the report sections this finding reads${named} may not have been supplied. An empty or missing section here is not evidence about the cluster.`,
    );
  }
  if (missing.includes("tracelogs") && views.some((view) => view.includes("log") || view.includes("trace") || view.includes("dmesg"))) {
    limits.push("tracelogs are listed in missing_critical_collectors, so log evidence for this finding is incomplete.");
  }
  if (missing.includes("show_variables") && views.some((view) => CONFIG_VIEWS.has(view))) {
    limits.push("show_variables is listed in missing_critical_collectors, so configuration evidence for this finding is incomplete.");
  }
  if (!isSupported(finding)) {
    limits.push("The finding has no evidence string in the saved recommendations payload.");
  }
  if (limits.length === 0) return "No data limitation specific to this finding was recorded in the saved report.";
  return limits.join(" ");
}

function componentAndTime(finding: Record<string, unknown>): string {
  const nodes = Array.isArray(finding.nodes) ? finding.nodes.map(text).filter(Boolean) : [];
  const component = nodes.length > 0 ? nodes.join(", ") : NOT_PRESENT;
  const stamp = firstTimestamp(evidenceRaw(finding));
  const time = stamp ? formatTimeWithZone(stamp) : NOT_PRESENT;
  return `Component: ${component}. Time: ${time}.`;
}

function interpretationText(finding: Record<string, unknown>): string {
  const grounding = groundingOf(finding);
  const description = text(finding.description);
  const title = findingTitle(finding);
  const parts: string[] = [];
  if (grounding.criterion) {
    parts.push(`Recorded criterion: ${grounding.criterion}`);
  } else if (description && description !== title) {
    parts.push(`Recorded description: ${description}`);
  } else {
    parts.push("The saved finding does not include a separate interpretation.");
  }
  if (grounding.source) parts.push(`Reference: ${grounding.source}`);
  return parts.join(" ");
}

function historicalNoteOf(finding: Record<string, unknown>): string | null {
  const note = text(finding.historical_note);
  if (finding.historical_advice === true || note) return note;
  return null;
}

function buildFinding(finding: Record<string, unknown>, missing: string[], sparse: boolean): FindingBlock {
  const evidence = evidenceRaw(finding);
  return {
    id: findingId(finding),
    title: findingTitle(finding),
    severity: presentText(finding.severity) || NOT_PRESENT,
    status: findingStatus(finding),
    componentAndTime: componentAndTime(finding),
    evidence: evidence.trim() ? evidence : NOT_PRESENT,
    sourceLocation: sourceLocation(finding),
    interpretation: interpretationText(finding),
    rootCause: NO_ROOT_CAUSE,
    impact: impactText(finding),
    confidence: confidenceText(finding),
    correlation: NO_CORRELATION,
    limitations: limitationText(finding, missing, sparse),
    historicalNote: historicalNoteOf(finding),
  };
}

function configRows(findings: Record<string, unknown>[]): ContextRow[] {
  const grouped = new Map<string, { values: string[]; views: Set<string> }>();
  for (const finding of findings) {
    const views = relatedViews(finding).filter((view) => CONFIG_VIEWS.has(view));
    if (views.length === 0) continue;
    const id = findingId(finding);
    const entry = grouped.get(id) || { values: [], views: new Set<string>() };
    const evidence = evidenceRaw(finding).trim();
    if (evidence && !entry.values.includes(evidence)) entry.values.push(evidence);
    for (const view of views) entry.views.add(view);
    grouped.set(id, entry);
  }
  const rows = [...grouped.entries()].map(([id, entry]) => ({
    attribute: `Configuration (${id})`,
    value: entry.values.length > 0 ? entry.values.join("\n") : NOT_PRESENT,
    source: [...entry.views].join(", "),
  }));
  if (rows.length > 0) return rows;
  return [{ attribute: "Configuration", value: NOT_PRESENT, source: "recommendations" }];
}

function contextRows(source: AnalysisSource, findings: Record<string, unknown>[]): ContextRow[] {
  const overview = recordList(source, "overview");
  const co = clusterOverview(overview);
  const nodes = nodeRecords(source);
  const topologySource = presentText(co.topology_source);
  const topologyValue = nodes.length > 0 ? roleSummary(nodes) : NOT_PRESENT;
  const version = versionWithSource(source);
  return [
    {
      attribute: "Topology",
      value: topologyValue,
      source: topologySource ? `nodes.role (cluster_overview.topology_source=${topologySource})` : "nodes.role",
    },
    {
      attribute: "Engine version",
      value: version.value,
      source: version.source,
    },
    {
      attribute: "Node count",
      value: nodeCountText(source),
      source: nodes.length > 0 ? "nodes" : "overview.node_count",
    },
    {
      attribute: "Node roles",
      value: roleSummary(nodes),
      source: "nodes.role",
    },
    ...configRows(findings),
  ];
}

function collectorCoverageText(recommendations: Record<string, unknown>): string {
  const coverage = coverageRecord(recommendations);
  const level = coverage ? presentText(coverage.level) : "";
  if (!coverage || !level) return NOT_PRESENT;
  const available = coverage.available_collectors;
  const expected = coverage.expected_collectors;
  if (typeof available === "number" && typeof expected === "number" && expected > 0) {
    return `${level} (${available} of ${expected} expected collectors)`;
  }
  return level;
}

function coverageSummary(source: AnalysisSource): string {
  const range = timeRangeText(recordList(source, "overview"));
  const components = componentList(source);
  const collectors = collectorCoverageText(recordList(source, "recommendations"));
  return `Collector coverage: ${collectors}. Time range: ${range}. Components: ${components}.`;
}

function gapsFor(source: AnalysisSource, findings: Record<string, unknown>[]): NamedGap[] {
  const gaps: NamedGap[] = [];
  const missing = missingCollectors(recordList(source, "recommendations"));
  for (const name of missing) {
    gaps.push({
      gap: `${name} is listed in health_coverage.missing_critical_collectors.`,
      prevents: COLLECTOR_EFFECT[name] || "using that collector as evidence",
    });
  }
  const overview = recordList(source, "overview");
  for (const warning of warningTexts(overview)) {
    gaps.push({
      gap: `Parse warning: ${warning}`,
      prevents: "treating the affected section as fully read",
    });
  }
  if (!toolVersion(overview)) {
    gaps.push({
      gap: "Tool version was not in the saved report.",
      prevents: "identifying which analysis build produced these findings",
    });
  }
  if (findings.length === 0 && recommendationsAvailable(source)) {
    gaps.push({
      gap: "No finding was present in the saved recommendations.",
      prevents: "naming a fault or a cause from this report",
    });
  } else if (findings.length > 0) {
    gaps.push({
      gap: "No finding demonstrates a cause.",
      prevents: "stating why a recorded condition occurred",
    });
  }
  for (const note of source.loadNotes || []) {
    gaps.push({
      gap: note,
      prevents: "using that payload as evidence",
    });
  }
  const coverage = coverageRecord(recordList(source, "recommendations"));
  if (!coverage) {
    gaps.push({
      gap: "health_coverage was not in the recommendations payload.",
      prevents: "deciding whether collector coverage is complete",
    });
  }
  return gaps;
}

function filesNotAnalyzed(source: AnalysisSource): SkippedFile[] {
  const files: SkippedFile[] = [];
  for (const name of missingCollectors(recordList(source, "recommendations"))) {
    files.push({
      file: name,
      reason: "Listed in health_coverage.missing_critical_collectors.",
    });
  }
  const dmesgUnavailable = dmesgUnavailableCount(recordList(source, "overview"));
  if (dmesgUnavailable > 0) {
    files.push({
      file: "dmesg stdout",
      reason: `collector_availability.dmesg.unavailable=${dmesgUnavailable}.`,
    });
  }
  return files;
}

function termsFor(findings: Record<string, unknown>[]): TermNote[] {
  if (!findings.some((finding) => groundingOf(finding).basis === "heuristic")) return [];
  return [
    {
      term: "Sniffer heuristic",
      meaning:
        "A threshold recorded on the finding with grounding basis heuristic. It is not a documented SingleStore requirement.",
    },
  ];
}

function leadFor(finding: Record<string, unknown>): string {
  const id = findingId(finding);
  const title = findingTitle(finding);
  const severity = presentText(finding.severity) || NOT_PRESENT;
  const where = componentAndTime(finding);
  return `The strongest report-backed finding is ${id} - ${title}. The tool recorded severity ${severity}. ${where}`;
}

function findingNodes(finding: Record<string, unknown>): string[] {
  return Array.isArray(finding.nodes) ? finding.nodes.map(text).filter(Boolean) : [];
}

function bulletFor(group: Record<string, unknown>[]): KeyBullet {
  const first = group[0] || {};
  const stamps = group.map((finding) => firstTimestamp(evidenceRaw(finding))).filter(Boolean);
  const nodes = [...new Set(group.flatMap(findingNodes))];
  const parts: string[] = [];
  if (nodes.length > 0) parts.push(nodes.join(", "));
  if (stamps.length > 0) parts.push(`time in evidence ${formatTimeWithZone(stamps[0] || "")}`);
  const when = parts.length > 0 ? parts.join("; ") : NOT_PRESENT;
  const title = findingTitle(first);
  const others = group.length - 1;
  return {
    statement:
      others > 0
        ? `${title} (and ${others} more ${findingId(first)} ${others === 1 ? "finding" : "findings"})`
        : title,
    severity: presentText(first.severity) || NOT_PRESENT,
    timeOrComponent: when,
    count: group.length,
  };
}

function groupByChecker(findings: Record<string, unknown>[]): Record<string, unknown>[][] {
  const groups = new Map<string, Record<string, unknown>[]>();
  for (const finding of findings) {
    const key = `${findingId(finding)}|${text(finding.severity).toLowerCase()}`;
    const group = groups.get(key);
    if (group) group.push(finding);
    else groups.set(key, [finding]);
  }
  return [...groups.values()];
}

function moreFindingsNote(groups: Record<string, unknown>[][]): string | null {
  const hidden = groups.slice(KEY_FINDING_GROUP_LIMIT);
  if (hidden.length === 0) return null;
  const count = hidden.reduce((sum, group) => sum + group.length, 0);
  return `${count} further report-backed findings from ${hidden.length} other checkers are listed under Findings.`;
}

function uniqueCriteria(findings: Record<string, unknown>[]): string[] {
  const seen = new Set<string>();
  const criteria: string[] = [];
  for (const finding of findings) {
    const criterion = groundingOf(finding).criterion;
    const line = criterion ? `${findingId(finding)}: ${criterion}` : "";
    if (!line || seen.has(line)) continue;
    seen.add(line);
    criteria.push(line);
  }
  return criteria;
}

export function buildClusterReportAnalysis(source: AnalysisSource): ClusterReportAnalysisModel {
  const overview = recordList(source, "overview");
  const findings = [...findingRecords(source)].sort(compareFindings);
  const supported = findings.filter(isSupported);
  const timeline = collectTimeline(source);
  const missing = missingCollectors(recordList(source, "recommendations"));
  const sparse = isSparseInput(overview);
  const blocks = findings.map((finding) => buildFinding(finding, missing, sparse));
  const longEvidence = new Set<string>();
  const evidenceDetails = blocks
    .filter((block) => {
      if (block.evidence === NOT_PRESENT || block.evidence.length <= INLINE_EVIDENCE_LIMIT) return false;
      if (longEvidence.has(block.evidence)) return false;
      longEvidence.add(block.evidence);
      return true;
    })
    .map((block) => ({ id: block.id, title: block.title, text: block.evidence }));
  const quoted = new Set(blocks.map((block) => block.evidence));
  const excerptSources = new Map<string, string[]>();
  for (const row of asRecords(recordList(source, "logs").logs)) {
    if (typeof row.message !== "string" || row.message.length <= INLINE_EVIDENCE_LIMIT) continue;
    if (quoted.has(row.message)) continue;
    const label = [text(row.hostname), text(row.source)].filter(Boolean).join(" ") || "tracelog";
    const labels = excerptSources.get(row.message) || [];
    if (!labels.includes(label)) labels.push(label);
    excerptSources.set(row.message, labels);
  }
  const appendixExcerpts = [...excerptSources.entries()].slice(0, 5).map(([message, labels], index) => ({
    id: `log-${index + 1}`,
    title: labels.join("; "),
    text: message,
  }));
  const criteria = uniqueCriteria(findings);
  const groups = groupByChecker(supported);
  const status = overallStatus(source, findings);

  return {
    overallStatus: status,
    overviewFields: [
      { id: "cluster", label: "Cluster / workspace", value: clusterIdentity(overview) },
      { id: "captured", label: "Report captured", value: reportCaptured(overview) },
      { id: "engine-version", label: "Engine version", value: versionFrom(source) },
      { id: "source", label: "Report source", value: reportSource(overview) },
      { id: "analysis-run", label: "Analysis run", value: analysisRun(overview) },
      { id: "coverage", label: "Coverage", value: coverageSummary(source) },
      { id: "status", label: "Overall status", value: status },
    ],
    lead: supported[0] ? leadFor(supported[0]) : null,
    noFindingsSentence:
      recommendationsAvailable(source) && supported.length === 0 ? NO_FINDINGS_SENTENCE : null,
    findingsUnavailable: !recommendationsAvailable(source),
    bullets: groups.slice(0, KEY_FINDING_GROUP_LIMIT).map(bulletFor),
    moreFindingsNote: moreFindingsNote(groups),
    sectionsAnalyzed: sectionsAnalyzed(source),
    timeRange: timeRangeText(overview),
    componentsRepresented: componentList(source),
    missingData: missingDataLines(source),
    freshness: freshnessText(source, timeline.latest),
    contextRows: contextRows(source, findings),
    timeline: timeline.rows,
    timelineNote: timeline.note,
    findings: blocks,
    evidenceDetails,
    gaps: gapsFor(source, findings),
    method: METHOD_NOTE,
    review: NOT_PRESENT,
    parsing:
      warningTexts(overview).length > 0
        ? warningTexts(overview).join(" ")
        : "No parsing or extraction issues were recorded in the saved report.",
    thresholds: criteria.length > 0 ? criteria : [THRESHOLDS_NOT_APPLIED],
    confidenceScale: findings.some((finding) => typeof finding.confidence === "number")
      ? CONFIDENCE_SCALE_NOTE
      : null,
    appendixExcerpts,
    filesNotAnalyzed: filesNotAnalyzed(source),
    terms: termsFor(findings),
  };
}
