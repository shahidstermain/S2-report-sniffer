import { useState, useEffect, useCallback, useRef } from "react";
import { Loader2, ChevronLeft, ExternalLink, Search, Copy, Download, MessageSquare, Zap, Globe, Shield, Wrench, AlertTriangle, Clock, ListTodo, Sparkles, ScrollText, MapPin, Tag } from "lucide-react";
import { toast } from "sonner";
import { getReportRecommendations, getReportTriage, listQueryTraces, getGleanPacket, getAiExportJson } from "@/lib/api";
import { handoffGleanPacket } from "@/lib/gleanHandoff";
import { buildIssuesCopySummary, copyTextToClipboard } from "@/lib/clipboard";
import { humanizeCheckerId, normalizeFindingTitle } from "@/lib/nextSteps";
import { getHealthBucket, getHealthGrade, getHealthScore, healthColor } from "@/lib/utils-sdb";
import { SeverityBadge } from "@/components/SeverityBadge";
import InfoHint from "./InfoHint";
import CopyTextButton from "./CopyTextButton";
import HistoricalAdviceNote from "./HistoricalAdviceNote";
import QueryTracerPanel from "./QueryTracerPanel";
import DataPagination from "./DataPagination";
import ExpandableText from "./ExpandableText";
import { usePagination } from "@/hooks/usePagination";

const GROUNDING_BASIS_COLORS = {
  documented: "var(--ss-success)",
  "toolbox-default": "#00d992",
  heuristic: "var(--ss-warning)",
  observed: "var(--ss-purple)",
};

const GROUNDING_BASIS_LABELS = {
  documented: "Threshold published in SingleStore documentation",
  "toolbox-default": "SingleStore Toolbox / first-party tool default",
  heuristic: "Operational rule of thumb applied by this tool (not a documented SingleStore threshold)",
  observed: "Derived directly from evidence in this Cluster Report",
};

const TRACEABLE_CHECKERS = new Set([
  "runawayQueries",
  "slowQueries",
  "lockContention",
  "severeLockContention",
  "longRunningTransactions",
  "unkillableTransaction",
  "repeatedQueryPatterns",
]);

const LOCK_TRACE_CHECKERS = new Set([
  "lockContention",
  "severeLockContention",
  "unkillableTransaction",
]);

function isTraceableFinding(rec) {
  if (!rec) return false;
  return TRACEABLE_CHECKERS.has(rec.checker_id) || rec.category === "Query";
}

function traceSelectorFromFinding(rec) {
  if (!rec) return null;
  if (!TRACEABLE_CHECKERS.has(rec.checker_id) && rec.category !== "Query") return null;
  const evidence = rec.evidence || "";
  const queryMatch =
    evidence.match(/query=([^\n]+?)(?:\s*$|\s+user=)/) ||
    evidence.match(/sample=([^\n]+)/);
  if (queryMatch?.[1]) {
    return { query_text: queryMatch[1].trim() };
  }
  return null;
}

const TRIAGE_BUCKETS = [
  { key: "act_now", label: "Act Now", icon: AlertTriangle, color: "#F44336", desc: "Critical / data-at-risk" },
  { key: "quick_wins", label: "Quick Wins", icon: Zap, color: "#FF9800", desc: "Low-effort fixes first" },
  { key: "act_soon", label: "Act Soon", icon: Clock, color: "#FFC107", desc: "Warnings to address" },
  { key: "backlog", label: "Backlog", icon: ListTodo, color: "#2196F3", desc: "Informational items" },
];

function findRecById(recs, id) {
  return recs.find((r) => String(r.id) === String(id));
}

// The backend attaches `log_search` (derived, never persisted) to every finding
// in getReportRecommendations. Fall back to a humanized checker id for any
// cached/mocked response that predates that field, so the button never dead-ends.
function findingLogSearchTerm(rec) {
  const nodes = rec?.nodes || [];
  const node = nodes.length === 1 ? nodes[0] : "";
  if (rec?.log_search) {
    return { keyword: rec.log_search.keyword || "", node: rec.log_search.node || node };
  }
  return { keyword: "", node };
}

const FINDINGS_PAGE_SIZE = 25;
const FINDINGS_PAGE_SIZE_OPTIONS = [25, 50, 100, 250];

function FindingsTable({ recs, selectedId, onOpen, resetKey }) {
  const { page, pageSize, total, pageItems, setPage, setPageSize } = usePagination(recs, {
    initialPageSize: FINDINGS_PAGE_SIZE,
    resetKey,
  });
  return (
    <>
      <div className="flex-1 overflow-auto">
        <table className="w-full text-left border-collapse">
          <thead className="bg-zinc-50 sticky top-0 z-10 shadow-sm">
            <tr>
              <th className="p-3 text-[10px] uppercase tracking-wider font-bold text-[var(--ss-mid-gray)] border-b border-[var(--ss-divider)]">Severity</th>
              <th className="p-3 text-[10px] uppercase tracking-wider font-bold text-[var(--ss-mid-gray)] border-b border-[var(--ss-divider)]">Checker</th>
              <th className="p-3 text-[10px] uppercase tracking-wider font-bold text-[var(--ss-mid-gray)] border-b border-[var(--ss-divider)]">Title</th>
              <th className="p-3 text-[10px] uppercase tracking-wider font-bold text-[var(--ss-mid-gray)] border-b border-[var(--ss-divider)]">Risk</th>
              <th className="p-3 text-[10px] uppercase tracking-wider font-bold text-[var(--ss-mid-gray)] border-b border-[var(--ss-divider)]">Nodes</th>
            </tr>
          </thead>
          <tbody>
            {pageItems.map((rec) => {
              const riskScore = typeof rec.risk_score === "number" ? rec.risk_score : null;
              const riskPct = Math.min(100, riskScore ?? 0);
              const riskColor = riskScore == null ? "var(--ss-divider)" : riskScore >= 80 ? "var(--ss-critical)" : riskScore >= 50 ? "var(--ss-warning)" : "var(--ss-success)";
              return (
                <tr
                  key={rec.id}
                  className={`border-b border-[var(--ss-divider)] hover:bg-zinc-50 cursor-pointer transition-colors ${selectedId === rec.id ? "bg-purple-50/50" : ""} ${rec.triage?.quick_win ? "bg-amber-50/30" : ""}`}
                  style={{ contentVisibility: "auto", containIntrinsicSize: "52px" }}
                  onClick={() => onOpen(rec)}
                >
                  <td className="p-3">
                    <div className="flex items-center gap-1 flex-wrap">
                      <SeverityBadge severity={rec.severity} />
                      {rec.triage?.quick_win && (
                        <span title="Quick Win — low effort fix" className="inline-flex items-center"><Zap size={11} className="text-amber-500" /></span>
                      )}
                    </div>
                  </td>
                  <td className="p-3 text-xs text-[var(--ss-mid-gray)]" title={rec.checker_id}>{humanizeCheckerId(rec.checker_id)}</td>
                  <td className="p-3 text-sm font-medium">{normalizeFindingTitle(rec.title, rec.checker_id)}</td>
                  <td className="p-3">
                    <div className="flex items-center gap-2">
                      <div style={{ width: "60px", height: "6px", background: "var(--ss-light-gray)", borderRadius: "3px", overflow: "hidden" }}>
                        <div className="risk-bar-fill" style={{ "--risk-width": `${riskPct}%`, height: "100%", background: riskColor, borderRadius: "3px" }} />
                      </div>
                      <span className="text-xs font-mono font-bold" style={{ color: riskColor }}>{riskScore ?? "—"}</span>
                    </div>
                  </td>
                  <td className="p-3 text-[10px] font-mono text-[var(--ss-mid-gray)] min-w-[120px] max-w-[220px]">
                    <ExpandableText
                      text={Array.isArray(rec.nodes) ? rec.nodes.join(", ") : ""}
                      maxChars={60}
                      mono
                      label="node list"
                      fallback="Global"
                      className="break-all"
                      testId={`finding-nodes-cell-${rec.id}`}
                    />
                  </td>
                </tr>
              );
            })}
            {recs.length === 0 && (
              <tr>
                <td colSpan="5" className="p-8 text-center text-sm text-[var(--ss-mid-gray)]">No findings match the current filters.</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <DataPagination
        page={page}
        pageSize={pageSize}
        total={total}
        onPageChange={setPage}
        onPageSizeChange={setPageSize}
        pageSizeOptions={FINDINGS_PAGE_SIZE_OPTIONS}
        itemLabel="findings"
        label="Findings pages"
        testIdPrefix="findings"
      />
    </>
  );
}

export default function Recommendations({ reportId, onNavigateTab }) {
  const [data, setData] = useState(null);
  const [triageData, setTriageData] = useState(null);
  const [triageError, setTriageError] = useState(null);
  const [loadError, setLoadError] = useState(null);
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [selectedGroup, setSelectedGroup] = useState(null);
  const [activeTriageBucket, setActiveTriageBucket] = useState(null);
  const [selectedFinding, setSelectedFinding] = useState(null);
  const [traceSelector, setTraceSelector] = useState(null);
  const [slackCopiedId, setSlackCopiedId] = useState(null);
  const slackCopyTimerRef = useRef(null);
  useEffect(() => () => clearTimeout(slackCopyTimerRef.current), []);
  const [gleanBusy, setGleanBusy] = useState(false);
  const [jsonExporting, setJsonExporting] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    // Clear findings immediately on report change / refetch so a failed
    // request cannot leave another report's recommendations (or a false
    // empty "clean" view) on screen.
    setData(null);
    setLoadError(null);
    setTriageData(null);
    setTriageError(null);

    Promise.all([
      getReportRecommendations(reportId),
      getReportTriage(reportId).catch((err) => ({ __error: err })),
    ])
      .then(([recRes, triageRes]) => {
        if (cancelled) return;
        setData(recRes.data);
        setLoadError(null);

        if (triageRes?.__error) {
          const status = triageRes.__error?.response?.status;
          setTriageError(status || "network");
        } else {
          setTriageData(triageRes.data);
          setTriageError(null);
        }
        setLoading(false);
      })
      .catch((err) => {
        if (cancelled) return;
        const status = err?.response?.status;
        setData(null);
        setLoadError(status || "network");
        setLoading(false);
      });

    return () => { cancelled = true; };
  }, [reportId]);

  const closeFinding = useCallback(() => {
    setSelectedFinding(null);
  }, []);

  useEffect(() => {
    const onKeyDown = (e) => {
      const target = e.target;
      if (target instanceof HTMLElement && (target.matches("input, textarea, select, [contenteditable=true]") || target.isContentEditable)) return;
      const findings = data?.recommendations || [];
      if (e.key === "Escape") closeFinding();
      if ((e.key === "j" || e.key === "ArrowDown") && findings.length) {
        e.preventDefault();
        const index = Math.max(-1, findings.findIndex((item) => String(item.id) === String(selectedFinding?.id)));
        setSelectedFinding(findings[Math.min(findings.length - 1, index + 1)]);
      }
      if ((e.key === "k" || e.key === "ArrowUp") && findings.length) {
        e.preventDefault();
        const index = findings.findIndex((item) => String(item.id) === String(selectedFinding?.id));
        setSelectedFinding(findings[Math.max(0, index <= 0 ? 0 : index - 1)]);
      }
      if (e.key === "c" && selectedFinding?.evidence) {
        e.preventDefault();
        copyTextToClipboard(selectedFinding.evidence).then(
          () => toast.success("Evidence copied"),
          () => toast.error("Copy failed"),
        );
      }
      if (e.key >= "1" && e.key <= "4") {
        const bucket = TRIAGE_BUCKETS[Number(e.key) - 1];
        if (bucket) setActiveTriageBucket(bucket.key);
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [closeFinding, data, selectedFinding]);

  if (loading) return <div className="flex justify-center py-12"><Loader2 className="animate-spin" style={{ color: "var(--ss-purple)" }} /></div>;

  if (loadError) {
    return (
      <div className="p-6" data-testid="recommendations-error">
        <div className="p-4 border border-red-200 bg-red-50 text-sm text-red-800">
          Failed to load findings ({loadError}). Issues are unavailable for this report — retry or re-open the report. Do not treat an empty list as a clean bill of health.
        </div>
      </div>
    );
  }

  const recs = data?.recommendations || [];
  const triageSummary = triageData?.summary;

  let filtered = recs;
  if (search) {
    const q = search.toLowerCase();
    filtered = filtered.filter((r) =>
      (r.title || "").toLowerCase().includes(q) ||
      (r.description || "").toLowerCase().includes(q) ||
      (r.checker_id || "").toLowerCase().includes(q)
    );
  }
  if (filter !== "all") {
    filtered = filtered.filter((r) => r.severity === filter);
  }

  let tableRecs = selectedGroup
    ? (() => {
        const byCat = {};
        filtered.forEach((r) => {
          const cat = r.category || "Other";
          if (!byCat[cat]) byCat[cat] = [];
          byCat[cat].push(r);
        });
        return byCat[selectedGroup] || [];
      })()
    : filtered;

  if (activeTriageBucket && triageData?.[activeTriageBucket]) {
    const bucketIds = new Set(triageData[activeTriageBucket].map((e) => String(e.id)));
    tableRecs = tableRecs.filter((r) => bucketIds.has(String(r.id)));
  }

  const critCount = recs.filter((r) => r.severity === "critical").length;
  const warnCount = recs.filter((r) => r.severity === "warning").length;
  const infoCount = recs.filter((r) => r.severity === "info").length;

  const healthSource = {
    health_score: triageData?.health_score ?? data?.health_score,
    health_grade: triageData?.health_grade ?? data?.health_grade,
  };
  const healthScore = getHealthScore(healthSource.health_score);
  const grade = getHealthGrade(healthSource);
  const healthBucket = getHealthBucket(healthSource);
  const gradeColor = healthColor(grade || healthBucket);
  const hasHealthScore = healthScore != null;
  const hasHealthGrade = grade != null;

  const byCategory = {};
  filtered.forEach((r) => {
    const cat = r.category || "Other";
    if (!byCategory[cat]) byCategory[cat] = [];
    byCategory[cat].push(r);
  });

  const exportJSON = async () => {
    if (!reportId || jsonExporting) return;
    setJsonExporting(true);
    try {
      const res = await getAiExportJson(reportId);
      const blob =
        res.data instanceof Blob
          ? res.data
          : new Blob([JSON.stringify(res.data, null, 2)], {
              type: "application/json",
            });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `s2rs-ai-analysis-${reportId.slice(0, 8)}.json`;
      a.click();
      URL.revokeObjectURL(url);
      toast.success("AI-ready JSON export downloaded");
    } catch {
      // Fallback for standalone or offline mode
      const fallbackPayload = {
        $schema_version: "1.0",
        format: "s2rs-ai-investigation-packet",
        metadata: {
          report_id: reportId,
          report_name: data?.report_name || triageData?.report_name || reportId,
          finding_severity_index: hasHealthScore ? healthScore : null,
          health_grade: hasHealthGrade ? grade : null,
        },
        triage_summary: triageData?.summary,
        triage_action_items: {
          act_now: triageData?.act_now || [],
          quick_wins: triageData?.quick_wins || [],
          act_soon: triageData?.act_soon || [],
        },
        recommendations: recs,
      };
      const blob = new Blob([JSON.stringify(fallbackPayload, null, 2)], {
        type: "application/json",
      });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `s2rs-ai-analysis-${reportId.slice(0, 8)}.json`;
      a.click();
      URL.revokeObjectURL(url);
    } finally {
      setJsonExporting(false);
    }
  };

  const analyzeInGlean = async () => {
    if (!reportId || gleanBusy) return;
    setGleanBusy(true);
    try {
      const res = await getGleanPacket(reportId);
      await handoffGleanPacket(res.data || {});
    } catch (err) {
      toast.error(err?.response?.data?.detail || err?.message || "Failed to build Glean packet");
    } finally {
      setGleanBusy(false);
    }
  };

  const copyToClipboard = async () => {
    const text = buildIssuesCopySummary({
      reportId,
      reportName: data?.report_name || triageData?.report_name,
      healthScore: hasHealthScore ? healthScore : null,
      healthGrade: hasHealthGrade ? grade : null,
      triageSummary,
      triageData,
      recommendations: recs,
      critCount,
      warnCount,
      infoCount,
    });
    try {
      await copyTextToClipboard(text);
      toast.success("Summary copied to clipboard");
    } catch {
      toast.error("Copy failed — use Edit → Copy or check clipboard permissions");
    }
  };

  const copyFindingToSlack = async (rec) => {
    const triage = rec.triage || {};
    const severityEmoji = rec.severity === "critical" ? "🔴" : rec.severity === "warning" ? "🟡" : "🔵";
    const lines = [
      `${severityEmoji} *S2 Report Sniffer — ${rec.severity?.toUpperCase()} finding*`,
      `*${normalizeFindingTitle(rec.title, rec.checker_id)}*`,
      ``,
      `*Category:* ${rec.category || "—"}`,
      `*Checker:* \`${humanizeCheckerId(rec.checker_id)}\` (\`${rec.checker_id}\`)`,
      `*Risk Score:* ${rec.risk_score || "—"}`,
      `*Confidence:* ${rec.confidence ? Math.round(rec.confidence * 100) + "%" : "—"}`,
      `*Impact:* ${triage.impact || "—"}`,
      `*Effort:* ${triage.effort || "—"}`,
      `*Blast Radius:* ${triage.blast_radius || "—"}`,
      triage.quick_win ? "⚡ *Quick Win — low effort, do this first*" : "",
      ``,
      `*Description:* ${rec.description || "—"}`,
      ``,
      `*Remediation:* ${rec.remediation || "—"}`,
      ``,
      `*Recommended Action:* ${triage.recommended_action || "—"}`,
      rec.nodes?.length > 0 ? `*Affected Nodes:* ${rec.nodes.join(", ")}` : "*Affected Nodes:* Cluster-wide",
      ``,
      `Report: ${reportId}`,
    ].filter(Boolean);
    try {
      await copyTextToClipboard(lines.join("\n"));
      setSlackCopiedId(rec.id);
      clearTimeout(slackCopyTimerRef.current);
      slackCopyTimerRef.current = setTimeout(() => setSlackCopiedId(null), 2000);
    } catch {
      toast.error("Copy failed — use Edit → Copy or check clipboard permissions");
    }
  };

  const openFinding = (recOrId) => {
    const rec = typeof recOrId === "object" ? recOrId : findRecById(recs, recOrId);
    if (rec) {
      setSelectedFinding(rec);
    }
  };

  const viewInLogs = (term) => {
    if (!onNavigateTab || !term?.keyword) return;
    onNavigateTab("log-search", { keyword: term.keyword, node: term.node || "" });
  };

  const toggleTriageBucket = (key) => {
    setSelectedGroup(null);
    setActiveTriageBucket((prev) => (prev === key ? null : key));
  };

  const openFindingTrace = async (rec) => {
    const direct = traceSelectorFromFinding(rec);
    if (direct) {
      setTraceSelector(direct);
      return;
    }
    if (LOCK_TRACE_CHECKERS.has(rec.checker_id)) {
      try {
        const res = await listQueryTraces(reportId);
        const lockTrace = (res.data?.traces || []).find((t) => t.trace_type === "lock_wait");
        if (lockTrace?.trace_id) {
          setTraceSelector({ trace_id: lockTrace.trace_id });
        }
      } catch {
        /* trace index unavailable */
      }
    }
  };

  return (
    <div className="animate-fade-in flex flex-col h-full">
      {traceSelector && (
        <QueryTracerPanel
          reportId={reportId}
          selector={traceSelector}
          onClose={() => setTraceSelector(null)}
        />
      )}
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4 mb-6 p-4 sm:p-6 bg-white border border-[var(--ss-divider)] shadow-sm">
        <div className="flex items-center gap-4 sm:gap-6 min-w-0">
          <div style={{ width: 80, height: 80, position: "relative" }}>
            <svg width="80" height="80" viewBox="0 0 80 80">
              <circle cx="40" cy="40" r="34" fill="none" stroke="var(--ss-light-gray, #f4f4f5)" strokeWidth="6" />
              {hasHealthScore && (
                <circle
                  cx="40" cy="40" r="34" fill="none" stroke={gradeColor} strokeWidth="6"
                  strokeLinecap="round"
                  strokeDasharray="213.6"
                  strokeDashoffset={213.6 - (213.6 * healthScore / 100)}
                  transform="rotate(-90 40 40)"
                  className="gauge-ring"
                  style={{ "--gauge-offset": `${213.6 - (213.6 * healthScore / 100)}` }}
                />
              )}
              <text x="40" y="44" textAnchor="middle" fontSize="22" fontWeight="700" fill={gradeColor} fontFamily="JetBrains Mono, monospace">{hasHealthScore ? healthScore : "—"}</text>
              <text x="40" y="56" textAnchor="middle" fontSize="9" fontWeight="600" fill="var(--ss-mid-gray)" letterSpacing="1">{hasHealthGrade ? grade : "—"}</text>
            </svg>
          </div>
          <div>
            <div className="flex items-center gap-1">
              <h2 className="text-xl font-bold tracking-tight" style={{ fontFamily: "Chivo, sans-serif" }}>
                {hasHealthScore && hasHealthGrade ? `Finding Severity Index: Grade ${grade}` : "Finding Severity Index"}
              </h2>
              <InfoHint
                label="finding severity index"
                content="Sniffer operational score — not a SingleStore docs metric or measured cluster vitals. Formula: 100 − 15×critical − 5×warning (A–F grade). Info findings are listed but do not change the score. Use the underlying evidence and remediation, not the grade alone."
              />
            </div>
            <div className="flex gap-4 mt-2 flex-wrap">
              <span className="text-xs font-bold text-[#F44336]">{critCount} CRITICAL</span>
              <span className="text-xs font-bold text-[#FF9800]">{warnCount} WARNING</span>
              <span className="text-xs font-bold text-[#2196F3]">{infoCount} INFO</span>
              {data?.health_coverage?.level && (
                <span className="text-xs font-bold text-zinc-500 uppercase" title={`${data.health_coverage.available_collectors || 0} of ${data.health_coverage.expected_collectors || 0} collectors available`}>
                  Evidence coverage: {data.health_coverage.level}
                </span>
              )}
            </div>
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={analyzeInGlean}
            disabled={gleanBusy}
            data-testid="analyze-in-glean"
            title="Export a local Markdown incident packet (.md) to attach in Glean Chat"
            className="flex items-center gap-2 px-3 py-1.5 text-xs font-medium border border-[var(--ss-purple)] text-[var(--ss-purple)] hover:bg-purple-50 transition disabled:opacity-60"
          >
            {gleanBusy ? <Loader2 size={14} className="animate-spin" /> : <Sparkles size={14} />}
            Export Glean Packet (.md)
          </button>
          <button onClick={copyToClipboard} className="flex items-center gap-2 px-3 py-1.5 text-xs font-medium border border-[var(--ss-divider)] hover:bg-zinc-50 transition">
            <Copy size={14} /> Copy Summary
          </button>
          <button
            type="button"
            onClick={exportJSON}
            disabled={jsonExporting}
            data-testid="export-json"
            title="Download comprehensive, AI-ready JSON incident packet for Glean, Claude, or ChatGPT RCA"
            className="flex items-center gap-2 px-3 py-1.5 text-xs font-medium border border-[var(--ss-divider)] hover:bg-zinc-50 transition disabled:opacity-60"
          >
            {jsonExporting ? <Loader2 size={14} className="animate-spin" /> : <Download size={14} />} Export JSON
          </button>
        </div>
      </div>

      {triageError && (
        <div className="mb-4 p-3 border border-amber-200 bg-amber-50 text-xs text-amber-800" data-testid="triage-error-banner">
          Triage view unavailable ({triageError}). Showing findings without prioritized buckets — re-upload the report to regenerate triage metadata.
        </div>
      )}

      {triageData && (
        <div className="mb-6" data-testid="triage-section">
          <div className="flex items-center gap-1 mb-2">
            <span className="text-[10px] uppercase tracking-widest font-bold text-[var(--ss-mid-gray)]">Triage priority</span>
            <InfoHint
              label="triage priority"
              content="Sniffer priority buckets (Act Now, Quick Wins, Act Soon, Backlog) — not a SingleStore docs concept. Derived from finding severity, effort, and quick-win tags."
            />
          </div>
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3" data-testid="triage-buckets">
          {TRIAGE_BUCKETS.map(({ key, label, icon: Icon, color, desc }) => {
            const count = triageSummary?.[key] ?? (triageData[key]?.length || 0);
            const active = activeTriageBucket === key;
            return (
              <button
                key={key}
                type="button"
                onClick={() => toggleTriageBucket(key)}
                className={`p-4 border text-left transition-colors ${active ? "border-[var(--ss-purple)] bg-purple-50/40 shadow-sm" : "border-[var(--ss-divider)] bg-white hover:border-zinc-300"}`}
                data-testid={`triage-bucket-${key}`}
              >
                <div className="flex items-center justify-between mb-1">
                  <div className="flex items-center gap-1.5">
                    <Icon size={14} style={{ color }} />
                    <span className="text-[10px] uppercase tracking-widest font-bold text-[var(--ss-mid-gray)]">{label}</span>
                  </div>
                  <span className="text-lg font-mono font-bold tabular-nums" style={{ color }}>{count}</span>
                </div>
                <p className="text-[10px] text-[var(--ss-mid-gray)]">{desc}</p>
              </button>
            );
          })}
          </div>
        </div>
      )}

      <div className="flex flex-col xl:flex-row gap-6 flex-1 min-h-0">
        <div className="w-full xl:w-1/4 flex flex-col gap-4 overflow-y-auto pr-0 xl:pr-2">
          <h3 className="text-sm font-bold uppercase tracking-wider text-[var(--ss-mid-gray)] mb-2">Finding categories</h3>
          {Object.entries(byCategory).map(([category, items]) => {
            const scores = items.map((i) => i.risk_score).filter((s) => typeof s === "number");
            const maxRisk = scores.length ? Math.max(...scores) : "—";
            return (
              <div
                key={category}
                className={`p-4 border cursor-pointer transition-colors ${selectedGroup === category ? "border-[var(--ss-purple)] bg-purple-50/30" : "border-[var(--ss-divider)] bg-white hover:border-zinc-300"}`}
                onClick={() => { setSelectedGroup(selectedGroup === category ? null : category); setActiveTriageBucket(null); }}
              >
                <div className="flex justify-between items-start mb-2">
                  <h4 className="font-bold text-sm">{category}</h4>
                  <span className="text-[10px] font-bold px-1.5 py-0.5 bg-zinc-100">{items.length} items</span>
                </div>
                <p className="text-xs text-[var(--ss-mid-gray)] mb-3">
                  <ExpandableText
                    text={`Includes: ${normalizeFindingTitle(items[0]?.title, items[0]?.checker_id)}${items.length > 1 ? ` & ${items.length - 1} more` : ""}`}
                    maxChars={90}
                    label="category summary"
                    testId={`finding-category-summary-${category}`}
                  />
                </p>
                <div className="text-[10px] font-mono text-[var(--ss-purple)]">Max Risk: {maxRisk}</div>
              </div>
            );
          })}
        </div>

        <div className="w-full xl:w-3/4 flex flex-col border border-[var(--ss-divider)] bg-white overflow-hidden">
          <div className="p-3 border-b border-[var(--ss-divider)] flex flex-col md:flex-row md:justify-between md:items-center gap-3 bg-zinc-50">
            <div className="flex items-center gap-2 flex-wrap">
              {activeTriageBucket && (
                <button
                  type="button"
                  onClick={() => setActiveTriageBucket(null)}
                  className="text-[10px] uppercase tracking-widest font-bold px-2 py-1 border border-[var(--ss-purple)] text-[var(--ss-purple)] hover:bg-purple-50"
                >
                  Clear filter
                </button>
              )}
              <div className="relative">
                <Search size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-zinc-400" />
                <input
                  type="text"
                  placeholder="Search findings..."
                  className="pl-8 pr-3 py-1.5 text-xs border border-zinc-300 rounded w-full md:w-64 focus:outline-none focus:border-[var(--ss-purple)]"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />
              </div>
            </div>
            <div className="w-full md:w-auto overflow-x-auto">
              <div className="flex gap-0 border border-[var(--ss-divider)] rounded overflow-hidden min-w-max">
                {["all", "critical", "warning"].map((f) => (
                  <button key={f} onClick={() => setFilter(f)}
                    className={`text-[10px] uppercase tracking-widest font-bold px-3 py-1.5 ${
                      filter === f ? "bg-[#820DDF] text-white" : "bg-white text-zinc-500 hover:bg-zinc-50"
                    } border-r last:border-r-0 border-[var(--ss-divider)]`}>
                    {f}
                  </button>
                ))}
              </div>
            </div>
          </div>

          <FindingsTable
            recs={tableRecs}
            selectedId={selectedFinding?.id}
            onOpen={openFinding}
            resetKey={`${filter}|${search}|${selectedGroup ?? ""}|${activeTriageBucket ?? ""}`}
          />
        </div>
      </div>

      {selectedFinding && (
        <div className="fixed inset-y-0 right-0 w-full sm:w-[500px] max-w-full bg-white shadow-2xl border-l border-[var(--ss-divider)] z-50 flex flex-col transform transition-transform animate-slide-in-right">
          <div className="p-4 border-b border-[var(--ss-divider)] flex justify-between items-start bg-zinc-50">
            <div>
              <div className="flex gap-2 mb-2 flex-wrap">
                <SeverityBadge severity={selectedFinding.severity} />
                <span className="text-[10px] px-1.5 py-0.5 bg-zinc-200 text-zinc-700" title={selectedFinding.checker_id}>{humanizeCheckerId(selectedFinding.checker_id)}</span>
                {selectedFinding.triage?.quick_win && (
                  <span className="text-[10px] font-bold px-1.5 py-0.5 bg-amber-100 text-amber-700 rounded flex items-center gap-0.5"><Zap size={9} /> QUICK WIN</span>
                )}
              </div>
              <h2 className="text-lg font-bold">{normalizeFindingTitle(selectedFinding.title, selectedFinding.checker_id)}</h2>
            </div>
            <div className="flex items-center gap-2">
              <button
                onClick={() => copyFindingToSlack(selectedFinding)}
                className={`flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded transition-colors ${
                  slackCopiedId === selectedFinding.id ? "bg-green-100 text-green-700 border border-green-300" : "bg-[#4A154B] text-white hover:bg-[#611f69] border border-[#4A154B]"
                }`}
              >
                <MessageSquare size={14} />
                {slackCopiedId === selectedFinding.id ? "Copied!" : "Slack"}
              </button>
              <button onClick={closeFinding} className="p-1 hover:bg-zinc-200 rounded" title="Close (Esc)"><ChevronLeft size={20} /></button>
            </div>
          </div>

          <div className="p-6 overflow-y-auto flex-1 space-y-6">
            <div>
              <h4 className="text-[10px] uppercase tracking-widest font-bold text-[var(--ss-mid-gray)] mb-2">Description</h4>
              <p className="text-sm text-zinc-700">{selectedFinding.description}</p>
              <HistoricalAdviceNote finding={selectedFinding} testId="finding-historical-note" className="mt-2" />
            </div>
            {selectedFinding.evidence && (
              <div>
                <div className="flex items-center justify-between mb-2 gap-2">
                  <h4 className="text-[10px] uppercase tracking-widest font-bold text-[var(--ss-mid-gray)]">Evidence</h4>
                  <div className="flex items-center gap-2">
                    <CopyTextButton text={selectedFinding.evidence} testId="finding-evidence-copy" />
                    {onNavigateTab && findingLogSearchTerm(selectedFinding).keyword && (
                    <button
                      type="button"
                      data-testid="finding-view-in-logs"
                      onClick={() => viewInLogs(findingLogSearchTerm(selectedFinding))}
                      className="flex items-center gap-1.5 text-[10px] uppercase font-bold px-2 py-1 border"
                      style={{ borderColor: "#00d992", color: "#00d992" }}
                      title="Jump to the Log Search tab pre-filled with a keyword derived from this finding's evidence"
                    >
                      <ScrollText size={12} /> View in Logs
                    </button>
                    )}
                  </div>
                </div>
                <div className="bg-zinc-50 border border-zinc-200 p-3 rounded text-xs font-mono text-zinc-800 whitespace-pre-wrap break-all select-text" data-testid="finding-evidence-full">{selectedFinding.evidence}</div>
              </div>
            )}
            {(selectedFinding.nodes?.length > 0 || selectedFinding.related_views?.length > 0) && (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <h4 className="text-[10px] uppercase tracking-widest font-bold text-[var(--ss-mid-gray)] mb-2 flex items-center gap-1">
                    <MapPin size={11} /> Affected Nodes
                  </h4>
                  <div className="flex flex-wrap gap-1" data-testid="finding-nodes">
                    {selectedFinding.nodes?.length > 0 ? (
                      selectedFinding.nodes.map((n) => (
                        <span key={n} className="text-[10px] font-mono px-1.5 py-0.5 bg-zinc-100 text-zinc-700 rounded border border-zinc-200">{n}</span>
                      ))
                    ) : (
                      <span className="text-[10px] font-mono px-1.5 py-0.5 bg-zinc-100 text-zinc-500 rounded border border-zinc-200">Cluster-wide</span>
                    )}
                  </div>
                </div>
                {selectedFinding.related_views?.length > 0 && (
                  <div>
                    <h4 className="text-[10px] uppercase tracking-widest font-bold text-[var(--ss-mid-gray)] mb-2 flex items-center gap-1">
                      <Tag size={11} /> Evidence Sources
                    </h4>
                    <div className="flex flex-wrap gap-1" data-testid="finding-related-views">
                      {selectedFinding.related_views.map((v) => (
                        <span key={v} className="text-[10px] font-mono px-1.5 py-0.5 bg-blue-50 text-blue-700 rounded border border-blue-100">{v}</span>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}
            {selectedFinding.remediation && (
              <div>
                <h4 className="text-[10px] uppercase tracking-widest font-bold text-[var(--ss-mid-gray)] mb-2">Remediation Steps</h4>
                <div className="bg-purple-50 border border-purple-100 p-4 rounded text-sm text-[var(--ss-purple)] font-medium">{selectedFinding.remediation}</div>
              </div>
            )}
            {selectedFinding.triage && (
              <div>
                <h4 className="text-[10px] uppercase tracking-widest font-bold text-[var(--ss-mid-gray)] mb-2">Triage</h4>
                <div className="grid grid-cols-2 gap-3">
                  <div className="flex items-center gap-2 p-2.5 border border-[var(--ss-divider)] rounded">
                    <Shield size={14} style={{ color: selectedFinding.triage.impact === "data-at-risk" ? "#F44336" : selectedFinding.triage.impact === "outage-risk" ? "#FF9800" : "var(--ss-purple)" }} />
                    <div>
                      <p className="text-[9px] uppercase tracking-widest font-bold text-[var(--ss-mid-gray)]">Impact</p>
                      <p className="text-xs font-semibold">{selectedFinding.triage.impact || "—"}</p>
                    </div>
                  </div>
                  <div className="flex items-center gap-2 p-2.5 border border-[var(--ss-divider)] rounded">
                    <Wrench size={14} style={{ color: selectedFinding.triage.effort === "low" ? "#4CAF50" : selectedFinding.triage.effort === "high" ? "#F44336" : "#FF9800" }} />
                    <div>
                      <p className="text-[9px] uppercase tracking-widest font-bold text-[var(--ss-mid-gray)]">Effort</p>
                      <p className="text-xs font-semibold">{selectedFinding.triage.effort || "—"}</p>
                    </div>
                  </div>
                  <div className="flex items-center gap-2 p-2.5 border border-[var(--ss-divider)] rounded">
                    <Globe size={14} style={{ color: "var(--ss-mid-gray)" }} />
                    <div>
                      <p className="text-[9px] uppercase tracking-widest font-bold text-[var(--ss-mid-gray)]">Blast Radius</p>
                      <p className="text-xs font-semibold">{selectedFinding.triage.blast_radius || "—"}</p>
                    </div>
                  </div>
                  {selectedFinding.triage.recommended_action && (
                    <div className="col-span-2 p-2.5 border border-[var(--ss-divider)] rounded">
                      <p className="text-[9px] uppercase tracking-widest font-bold text-[var(--ss-mid-gray)] mb-1">Recommended First Action</p>
                      <p className="text-xs font-medium">{selectedFinding.triage.recommended_action}</p>
                    </div>
                  )}
                </div>
              </div>
            )}
            <div className="grid grid-cols-2 gap-4">
              <div>
                <h4 className="text-[10px] uppercase tracking-widest font-bold text-[var(--ss-mid-gray)] mb-1">Risk Score</h4>
                <div className="flex items-center gap-3">
                  <div style={{ width: 48, height: 48, position: "relative", flexShrink: 0 }}>
                    <svg width="48" height="48" viewBox="0 0 48 48">
                      <circle cx="24" cy="24" r="20" fill="none" stroke="var(--ss-light-gray)" strokeWidth="4" />
                      <circle cx="24" cy="24" r="20" fill="none"
                        stroke={typeof selectedFinding.risk_score !== "number" ? "var(--ss-divider)" : selectedFinding.risk_score >= 80 ? "var(--ss-critical)" : selectedFinding.risk_score >= 50 ? "var(--ss-warning)" : "var(--ss-success)"}
                        strokeWidth="4" strokeLinecap="round"
                        strokeDasharray="125.6"
                        strokeDashoffset={125.6 - (125.6 * (selectedFinding.risk_score || 0) / 100)}
                        transform="rotate(-90 24 24)"
                        className="gauge-ring"
                        style={{ "--gauge-offset": `${125.6 - (125.6 * (selectedFinding.risk_score || 0) / 100)}` }}
                      />
                    </svg>
                    <span className="absolute inset-0 flex items-center justify-center text-sm font-mono font-bold">{typeof selectedFinding.risk_score === "number" ? selectedFinding.risk_score : "—"}</span>
                  </div>
                </div>
              </div>
              <div>
                <h4 className="text-[10px] uppercase tracking-widest font-bold text-[var(--ss-mid-gray)] mb-1">Confidence</h4>
                <div className="flex items-center gap-3">
                  <div style={{ width: 48, height: 48, position: "relative", flexShrink: 0 }}>
                    <svg width="48" height="48" viewBox="0 0 48 48">
                      <circle cx="24" cy="24" r="20" fill="none" stroke="var(--ss-light-gray)" strokeWidth="4" />
                      <circle cx="24" cy="24" r="20" fill="none" stroke="var(--ss-purple)" strokeWidth="4" strokeLinecap="round"
                        strokeDasharray="125.6"
                        strokeDashoffset={125.6 - (125.6 * (selectedFinding.confidence ? Math.round(selectedFinding.confidence * 100) : 0) / 100)}
                        transform="rotate(-90 24 24)"
                        className="gauge-ring"
                        style={{ "--gauge-offset": `${125.6 - (125.6 * (selectedFinding.confidence ? Math.round(selectedFinding.confidence * 100) : 0) / 100)}` }}
                      />
                    </svg>
                    <span className="absolute inset-0 flex items-center justify-center text-xs font-mono font-bold">
                      {selectedFinding.confidence ? `${Math.round(selectedFinding.confidence * 100)}%` : "N/A"}
                    </span>
                  </div>
                </div>
              </div>
            </div>
            {selectedFinding.grounding && selectedFinding.grounding.criterion && (
              <div className="pt-4 border-t border-[var(--ss-divider)]">
                <div className="flex items-center gap-2 mb-1">
                  <h4 className="text-[10px] uppercase tracking-widest font-bold text-[var(--ss-mid-gray)]">Basis</h4>
                  <span
                    className="text-[9px] uppercase tracking-widest font-bold px-1.5 py-0.5 rounded"
                    style={{
                      color: GROUNDING_BASIS_COLORS[selectedFinding.grounding.basis] || "var(--ss-mid-gray)",
                      border: `1px solid ${GROUNDING_BASIS_COLORS[selectedFinding.grounding.basis] || "var(--ss-divider)"}`,
                    }}
                    title={GROUNDING_BASIS_LABELS[selectedFinding.grounding.basis] || selectedFinding.grounding.basis}
                  >
                    {selectedFinding.grounding.basis || "observed"}
                  </span>
                </div>
                <p className="text-xs text-[var(--ss-mid-gray)] leading-relaxed">{selectedFinding.grounding.criterion}</p>
              </div>
            )}
            {selectedFinding.doc_link && (
              <div className="pt-4 border-t border-[var(--ss-divider)]">
                <a href={selectedFinding.doc_link} target="_blank" rel="noopener noreferrer" className="flex items-center gap-2 text-sm font-bold text-[var(--ss-purple)] hover:underline">
                  <ExternalLink size={16} /> Read Official Documentation
                </a>
              </div>
            )}
            {isTraceableFinding(selectedFinding) && (
              <div className="pt-4 border-t border-[var(--ss-divider)]">
                <button
                  type="button"
                  data-testid="finding-trace-query"
                  onClick={() => openFindingTrace(selectedFinding)}
                  className="text-[10px] uppercase font-bold px-3 py-2 border"
                  style={{ borderColor: "var(--ss-divider)", color: "#00d992" }}
                >
                  Trace related query
                </button>
              </div>
            )}
          </div>
        </div>
      )}

      {selectedFinding && (
        <div className="fixed inset-0 bg-black/20 z-40 transition-opacity" onClick={closeFinding} />
      )}
    </div>
  );
}
