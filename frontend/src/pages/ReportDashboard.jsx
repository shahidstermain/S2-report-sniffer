import { lazy, Suspense, useState, useEffect, useCallback, useMemo, useRef } from "react";
import { useParams, useNavigate, useLocation } from "react-router-dom";
import { AlertTriangle, ChevronLeft, Download, FileText, Search } from "lucide-react";
import {
  exportReportHtml,
  exportReportMarkdown,
  extractReplacedReportId,
  getGleanStatus,
  getReportOverview,
  getReportStatus,
  onReportReplaced,
} from "@/lib/api";
import { publicAsset } from "@/lib/hostContext";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Progress } from "@/components/ui/progress";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { getHealthBucket, getHealthGrade, getHealthScore } from "@/lib/utils-sdb";
import { cn } from "@/lib/utils";
import { firstAvailableTab, tabState } from "@/lib/product-ui";
import { useDashboardShortcuts } from "@/hooks/useDashboardShortcuts";
import ExplainPagePanel from "@/guided-mode/ExplainPagePanel";
import DashboardNav from "@/components/shell/DashboardNav";
import DashboardContextBar from "@/components/shell/DashboardContextBar";
import CommandPalette from "@/components/shell/CommandPalette";
import ReportSummaryStrip from "@/components/shell/ReportSummaryStrip";
import StatePanel from "@/components/shell/StatePanel";
import { DASHBOARD_SECTION_IDS, findSection, sectionForShortcut } from "@/components/shell/dashboardSections";
import { toast } from "sonner";

const ClusterOverview = lazy(() => import("@/components/ClusterOverview"));
const NodeHealth = lazy(() => import("@/components/NodeHealth"));
const StorageDistribution = lazy(() => import("@/components/StorageDistribution"));
const WorkloadQueries = lazy(() => import("@/components/WorkloadQueries"));
const LogExplorer = lazy(() => import("@/components/LogExplorer"));
const LogSearch = lazy(() => import("@/components/LogSearch"));
const Recommendations = lazy(() => import("@/components/Recommendations"));
const ClusterReportAnalysis = lazy(() => import("@/components/ClusterReportAnalysis"));
const GleanContextPanel = lazy(() => import("@/components/GleanContextPanel"));
const ConfigHealth = lazy(() => import("@/components/ConfigHealth"));
const InsightsPanel = lazy(() => import("@/components/InsightsPanel"));
const DiagnosticsDashboard = lazy(() => import("@/components/DiagnosticsDashboard"));

const SS_LOGO_WHITE = publicAsset("singlestore-logo-white.svg");

function packageLabel(detectedFormat) {
  const f = String(detectedFormat || "").toLowerCase();
  if (!f) return "—";
  if (f === "zip") return "ZIP";
  if (f === "tar.gz" || f === "tar") return "Tarball";
  if (f === "gz") return "GZIP";
  if (f === "directory") return "Folder";
  return String(detectedFormat);
}

export default function ReportDashboard() {
  const { reportId } = useParams();
  const navigate = useNavigate();
  const location = useLocation();
  const [activeTab, setActiveTab] = useState("overview");
  const [initialTraceId, setInitialTraceId] = useState(null);
  const [overview, setOverview] = useState(null);
  const [loading, setLoading] = useState(true);
  const [status, setStatus] = useState(null);
  const [statusData, setStatusData] = useState(null);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [logSearchPrefill, setLogSearchPrefill] = useState({ keyword: "", node: "" });
  const [logViewMode, setLogViewMode] = useState("stream");
  const [storageSubTab, setStorageSubTab] = useState("databases");
  const [exporting, setExporting] = useState(null);
  const [gleanEnabled, setGleanEnabled] = useState(false);
  const replacedRedirectRef = useRef(null);
  const activeTabRef = useRef(activeTab);
  activeTabRef.current = activeTab;
  const locationPathRef = useRef(location.pathname);
  locationPathRef.current = location.pathname;

  const switchToReplacement = useCallback((replacedBy) => {
    if (!replacedBy || replacedBy === reportId) return false;
    const key = `${reportId}->${replacedBy}`;
    if (replacedRedirectRef.current === key) return true;
    replacedRedirectRef.current = key;
    const tabMatch = locationPathRef.current?.match(/\/report\/[^/]+\/([^/]+)/);
    const targetTab = tabMatch?.[1] || activeTabRef.current || "overview";
    toast.info("Switched to the newer analysis of this report");
    navigate(`/report/${replacedBy}/${targetTab}`, { replace: true });
    return true;
  }, [navigate, reportId]);

  const fetchData = useCallback(async (isCancelled = () => false) => {
    try {
      const statusRes = await getReportStatus(reportId);
      if (isCancelled()) return;
      setStatus(statusRes.data.status);
      setStatusData(statusRes.data);
      if (statusRes.data.status === "ready") {
        const res = await getReportOverview(reportId);
        if (isCancelled()) return;
        setOverview(res.data);
        setLoading(false);
      } else if (statusRes.data.status === "error") {
        setLoading(false);
      } else {
        // Keep loading/processing UI while the report is still parsing.
      }
    } catch (err) {
      if (isCancelled()) return;
      const replacedBy =
        typeof extractReplacedReportId === "function"
          ? extractReplacedReportId(err)
          : err?.response?.data?.detail?.code === "report_replaced"
            ? err.response.data.detail.replaced_by
            : err?.response?.data?.code === "report_replaced"
              ? err.response.data.replaced_by
              : null;
      if (replacedBy && switchToReplacement(replacedBy)) return;
      setLoading(false);
    }
  }, [reportId, switchToReplacement]);

  useEffect(() => {
    if (typeof onReportReplaced !== "function") return undefined;
    return onReportReplaced(({ oldId, replacedBy }) => {
      if (!oldId || oldId === reportId) {
        switchToReplacement(replacedBy);
      }
    });
  }, [reportId, switchToReplacement]);

  useEffect(() => {
    let cancelled = false;
    if (typeof getGleanStatus !== "function") return undefined;
    Promise.resolve(getGleanStatus())
      .then((res) => {
        if (!cancelled) setGleanEnabled(Boolean(res?.data?.enabled));
      })
      .catch(() => {
        if (!cancelled) setGleanEnabled(false);
      });
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    let cancelled = false;
    // Clear prior report state immediately so a slow fetch cannot paint report A under report B's URL.
    setLoading(true);
    setOverview(null);
    setStatus(null);
    setStatusData(null);
    setLogSearchPrefill({ keyword: "", node: "" });
    fetchData(() => cancelled);
    return () => { cancelled = true; };
  }, [fetchData]);

  useEffect(() => {
    const traceMatch = location.pathname.match(/\/queries\/trace\/(sha256:[a-f0-9]{16})/i);
    if (traceMatch) {
      setActiveTab("queries");
      setInitialTraceId(traceMatch[1].toLowerCase());
      return;
    }
    setInitialTraceId(null);
    const tabMatch = location.pathname.match(/\/report\/[^/]+\/([^/]+)/);
    const tabId = tabMatch?.[1];
    if (tabId === "disk-intelligence") {
      setActiveTab("storage");
      setStorageSubTab("intelligence");
      return;
    }
    if (tabId === "log-search") {
      setActiveTab("logs");
      setLogViewMode("search");
      return;
    }
    if (tabId === "logs") setLogViewMode("stream");
    if (tabId === "charts") {
      setActiveTab("overview");
      return;
    }
    if (tabId && findSection(tabId)) {
      setActiveTab(tabId);
    }
  }, [location.pathname]);

  const openTab = useCallback((tabId) => {
    if (tabId === "logs") setLogViewMode("stream");
    setActiveTab(tabId);
    setSidebarOpen(false);
    navigate(`/report/${reportId}/${tabId}`);
  }, [navigate, reportId]);

  const handleInvestigationNavigate = useCallback((tabId, params = {}) => {
    const targetTab = tabId === "log-search" ? "logs" : tabId === "disk-intelligence" ? "storage" : tabId;
    if ((tabId === "log-search" || tabId === "logs") && params.keyword) {
      setLogSearchPrefill({
        keyword: params.keyword || "",
        node: params.node || "",
      });
      setLogViewMode("search");
    }
    if (tabId === "disk-intelligence") {
      setStorageSubTab("intelligence");
    }
    if (tabId === "log-search" || (targetTab === "logs" && params.keyword)) {
      setActiveTab("logs");
      setLogViewMode("search");
      setSidebarOpen(false);
      navigate(`/report/${reportId}/log-search`);
      return;
    }
    openTab(targetTab);
  }, [navigate, openTab, reportId]);

  useEffect(() => {
    if (status !== "processing") return;
    let cancelled = false;
    const interval = setInterval(() => {
      fetchData(() => cancelled);
    }, 3000);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, [status, fetchData]);

  const capabilities = overview?.capabilities || null;

  useEffect(() => {
    if (!overview?.capabilities) return;
    const current = tabState(activeTab, overview.capabilities);
    if (!current.available) {
      setActiveTab(firstAvailableTab(DASHBOARD_SECTION_IDS, overview.capabilities));
    }
  }, [overview, activeTab]);

  useEffect(() => {
    if (!sidebarOpen) return undefined;
    const onKeyDown = (event) => {
      if (event.key === "Escape") setSidebarOpen(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [sidebarOpen]);

  const isReady = !loading && status !== "processing" && status !== "error";

  useDashboardShortcuts({
    enabled: isReady,
    onTogglePalette: () => setPaletteOpen((open) => !open),
    onGoTo: (key) => {
      const section = sectionForShortcut(key);
      if (section && tabState(section.id, capabilities).available) openTab(section.id);
    },
  });

  const downloadExport = useCallback(async (format) => {
    setExporting(format);
    try {
      const response = format === "markdown"
        ? await exportReportMarkdown(reportId)
        : await exportReportHtml(reportId);
      const url = URL.createObjectURL(response.data);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `s2-report-${reportId}.${format === "markdown" ? "md" : "html"}`;
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      toast.error(err?.response?.data?.message || err?.message || "Export failed");
    } finally {
      setExporting(null);
    }
  }, [reportId]);

  const paletteActions = useMemo(() => [
    { id: "export-markdown", label: "Export Markdown summary", icon: FileText, onRun: () => downloadExport("markdown"), disabled: Boolean(exporting) },
    { id: "export-html", label: "Export HTML report", icon: Download, onRun: () => downloadExport("html"), disabled: Boolean(exporting) },
    { id: "log-search", label: "Search tracelogs", icon: Search, onRun: () => handleInvestigationNavigate("log-search") },
  ], [downloadExport, exporting, handleInvestigationNavigate]);

  if (loading || status === "processing") {
    const prog = overview?.progress || statusData?.progress || {};
    const hasStage = prog.stage && prog.stage !== "queued";
    return (
      <StatePanel
        fullScreen
        tone="loading"
        testId="report-processing"
        title={prog.message || (status === "processing" ? "Parsing Cluster Report…" : "Loading Cluster Report…")}
        description={hasStage ? `Stage: ${prog.stage}` : "Analysis runs locally; this page updates automatically."}
        actions={
          <Button variant="outline" size="sm" onClick={() => navigate("/")}>
            <ChevronLeft data-icon="inline-start" /> All Cluster Reports
          </Button>
        }
      >
        {hasStage && (
          <div className="flex flex-col gap-2">
            {typeof prog.pct === "number" && <Progress value={prog.pct} className="h-2" aria-label="Parsing progress" />}
            <div className="flex justify-between text-[11px] text-muted-foreground">
              <span>{typeof prog.pct === "number" ? `${prog.pct}% complete` : "Progress not reported yet"}</span>
              {prog.nodes_discovered > 0 && (
                <span>
                  {prog.nodes_discovered} nodes · {prog.files_processed || 0} files
                </span>
              )}
            </div>
          </div>
        )}
      </StatePanel>
    );
  }

  if (status === "error") {
    const message = (statusData?.error || statusData?.message || "Failed to parse the Cluster Report.").toString();
    return (
      <StatePanel
        fullScreen
        tone="error"
        testId="report-error"
        title="Cluster Report parsing failed"
        description={message}
        actions={
          <>
            <Button variant="outline" onClick={() => navigate("/")}>
              Back to Cluster Reports
            </Button>
            <Button onClick={() => window.location.reload()}>
              Retry
            </Button>
          </>
        }
      />
    );
  }

  const co = overview?.cluster_overview || {};
  const healthScore = getHealthScore(overview?.health_score);
  const healthGrade = getHealthGrade(overview);
  const healthBucket = getHealthBucket(overview);
  const isPartial = overview?.input_mode === "sparse" || capabilities?.partial;
  const privacy = overview?.privacy || {};
  const parseWarnings = overview?.parse_warnings || [];
  const findings = Array.isArray(overview?.recommendations) ? overview.recommendations : null;
  const recCount = findings ? findings.length : null;
  const reportName = overview?.report_name || "Cluster Report";
  const pkgLabel = packageLabel(overview?.detected_format || statusData?.detected_format);
  const deployment = (overview?.deployment_method || statusData?.deployment_method || "").toString();
  const deploymentConfidence = (overview?.deployment_confidence || statusData?.deployment_confidence || "").toString();
  const deploymentSignals = (overview?.deployment_signals || statusData?.deployment_signals || "").toString();
  const activeSection = findSection(activeTab);

  const contextChips = [
    { id: "version", label: co.version ? `v${co.version}` : "version —", title: "SingleStore version" },
    {
      id: "nodes",
      label: `${co.total_nodes ?? "—"} nodes · ${co.leaves ?? "—"}L / ${co.aggregators ?? "—"}A`,
      title: "Total nodes, leaves, and aggregators",
    },
    { id: "package", label: pkgLabel, title: "Cluster Report package type" },
    {
      id: "deployment",
      label: deployment || "deployment —",
      title: [
        deployment && `Deployment: ${deployment}`,
        deploymentConfidence && `Confidence: ${deploymentConfidence}`,
        deploymentSignals && `Signals: ${deploymentSignals}`,
      ].filter(Boolean).join("\n") || "Deployment method not detected",
    },
    ...(privacy.anonymized ? [{ id: "anonymized", label: "Anonymized", tone: "privacy" }] : []),
    ...(isPartial ? [{ id: "partial", label: "Partial input", tone: "partial" }] : []),
  ];

  return (
    <div className="lg:flex min-h-screen w-full max-w-full overflow-hidden bg-background">
      {sidebarOpen && (
        <button
          type="button"
          className="lg:hidden fixed inset-0 z-40 bg-black/50"
          onClick={() => setSidebarOpen(false)}
          aria-label="Close navigation overlay"
        />
      )}
      <aside
        className={cn(
          "sidebar flex flex-col fixed inset-y-0 left-0 z-50 transform transition-transform duration-200 lg:sticky lg:top-0 lg:h-screen lg:translate-x-0",
          sidebarOpen ? "translate-x-0" : "-translate-x-full",
        )}
        aria-label="Report navigation"
        data-testid="dashboard-sidebar"
      >
        <div className="px-4 pt-5 pb-3">
          <img src={SS_LOGO_WHITE} alt="SingleStore" className="h-auto w-[132px]" data-testid="sidebar-logo" />
          <p className="mt-2 flex items-center gap-2 text-[11px] font-semibold text-white/70">
            Report Sniffer
            <Badge className="border-0 px-1.5 py-0 text-[9px] font-bold" style={{ background: "rgba(130, 13, 223, 0.3)", color: "#D199FF" }}>v1</Badge>
          </p>
        </div>

        <div className="mx-3 mb-2 rounded-md border border-white/10 bg-white/[0.03] px-3 py-2.5" data-guide-id="dashboard.summary">
          <p className="text-[10px] font-semibold uppercase tracking-[0.12em] text-white/40">Cluster Report</p>
          <p className="mt-0.5 truncate text-[12px] font-medium text-white" title={reportName}>{reportName}</p>
          <div className="mt-1.5 flex items-center gap-2">
            <Badge
              variant={healthBucket === "critical" ? "critical" : healthBucket === "warning" ? "warning" : healthBucket === "healthy" ? "healthy" : "outline"}
              className={healthBucket === "unknown" ? "border-white/20 text-[10px] text-white/60" : undefined}
              title="Finding severity (Sniffer heuristic)"
              data-testid="health-badge"
            >
              {healthGrade || healthBucket}
            </Badge>
            <span className="font-mono text-[10px] text-white/50">{healthScore != null ? healthScore : "—"}</span>
            <button
              type="button"
              onClick={() => setPaletteOpen(true)}
              className="ml-auto rounded px-1.5 py-0.5 text-[10px] text-white/50 hover:bg-white/10 hover:text-white"
              aria-label="Switch Cluster Report"
              data-testid="switch-report-button"
            >
              Switch
            </button>
          </div>
        </div>

        <ScrollArea className="flex-1">
          <DashboardNav
            activeTab={activeTab}
            capabilities={capabilities}
            issueCount={recCount}
            onSelect={openTab}
          />
        </ScrollArea>

        <div className="flex flex-col gap-1 border-t border-white/10 p-2">
          <button
            type="button"
            onClick={() => { setSidebarOpen(false); setPaletteOpen(true); }}
            className="sidebar-item w-full rounded-md text-left"
            aria-keyshortcuts="Meta+K Control+K"
          >
            <Search aria-hidden="true" className="size-4" />
            <span>Jump to…</span>
            <kbd className="ml-auto font-mono text-[10px] text-white/40">⌘K</kbd>
          </button>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => { setSidebarOpen(false); navigate("/"); }}
            className="justify-start text-white/60 hover:bg-white/5 hover:text-white"
            data-testid="back-button"
          >
            <ChevronLeft data-icon="inline-start" />
            All Cluster Reports
          </Button>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col lg:h-screen lg:overflow-y-auto" data-testid="dashboard-main-scroll">
        <DashboardContextBar
          reportName={reportName}
          sectionLabel={activeSection?.label || "Overview"}
          chips={contextChips}
          exporting={exporting}
          onExport={downloadExport}
          onOpenPalette={() => setPaletteOpen(true)}
          onToggleSidebar={() => setSidebarOpen((v) => !v)}
        />
        <main id="main-content" tabIndex={-1} className="min-w-0 w-full flex-1 overflow-x-hidden p-3 sm:p-4 lg:p-6 outline-none">
          <ExplainPagePanel />
          {(isPartial || parseWarnings.length > 0) && (
            <Alert className="mb-4 border-amber-400/30 bg-amber-400/5">
              <AlertTriangle className="text-amber-500" />
              <AlertTitle>{isPartial ? "Partial diagnostic input" : "Report parsing notice"}</AlertTitle>
              <AlertDescription>
                {parseWarnings[0] || "Only dashboard sections backed by the supplied data are enabled."}
              </AlertDescription>
            </Alert>
          )}
          <div data-guide-id="dashboard.content">
            <Suspense fallback={<StatePanel tone="loading" title="Loading dashboard section…" className="border-dashed" />}>
              {activeTab === "overview" && (
                <>
                  <ReportSummaryStrip
                    grade={healthGrade}
                    score={healthScore}
                    bucket={healthBucket}
                    findings={findings}
                    onOpenIssues={() => openTab("recommendations")}
                  />
                  {gleanEnabled && (
                    <div className="mb-3 flex items-center justify-between rounded-lg border border-primary/25 bg-primary/[0.04] px-3 py-2 text-xs">
                      <span className="text-muted-foreground">
                        Live Glean MCP is enabled for this app. Check related Zendesk cases and Slack threads on the Issues tab.
                      </span>
                      <button
                        type="button"
                        onClick={() => openTab("recommendations")}
                        data-testid="overview-glean-jump"
                        className="ml-3 shrink-0 rounded-full bg-[var(--ss-purple-fill)] px-3 py-1 text-xs font-semibold text-white hover:opacity-90"
                      >
                        Check Zendesk &amp; Slack via Glean
                      </button>
                    </div>
                  )}
                  <div className="lg:flex gap-4">
                    <div className="flex-1 min-w-0">
                      <ClusterOverview reportId={reportId} overview={overview} />
                    </div>
                    <div className="lg:w-80 mt-4 lg:mt-0">
                      <InsightsPanel
                        reportId={reportId}
                        reportData={overview}
                        findings={findings || []}
                        onNavigateToIssues={() => openTab("recommendations")}
                      />
                    </div>
                  </div>
                </>
              )}
              {activeTab === "diagnostics" && (
                <DiagnosticsDashboard
                  overview={overview}
                  reportId={reportId}
                  onDiagnosticsUpdated={fetchData}
                />
              )}
              {activeTab === "nodes" && (
                <NodeHealth
                  reportId={reportId}
                  cpuHealth={overview?.extended_diagnostics?.cpu_health}
                />
              )}
              {activeTab === "storage" && <StorageDistribution reportId={reportId} initialSubTab={storageSubTab} />}
              {activeTab === "queries" && <WorkloadQueries reportId={reportId} initialTraceId={initialTraceId} />}
              {activeTab === "logs" && (
                <div className="space-y-4">
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 rounded-lg border bg-card p-3">
                    <div>
                      <h3 className="text-sm font-bold tracking-tight">
                        Tracelog Viewer &amp; Search
                      </h3>
                      <p className="text-xs text-muted-foreground mt-0.5">
                        Browse tracelogs from all nodes by time, or search for a specific event.
                      </p>
                    </div>
                    <div className="flex self-start overflow-hidden rounded-md border sm:self-auto" role="group" aria-label="Tracelog view">
                      <button
                        type="button"
                        onClick={() => setLogViewMode("stream")}
                        aria-pressed={logViewMode === "stream"}
                        className={cn(
                          "border-r px-3 py-1.5 text-[10px] font-bold uppercase tracking-widest",
                          logViewMode === "stream" ? "bg-[var(--ss-purple-fill)] text-white" : "bg-card text-muted-foreground hover:bg-muted",
                        )}
                        data-testid="logs-tab-stream"
                      >
                        Log Stream
                      </button>
                      <button
                        type="button"
                        onClick={() => setLogViewMode("search")}
                        aria-pressed={logViewMode === "search"}
                        className={cn(
                          "px-3 py-1.5 text-[10px] font-bold uppercase tracking-widest",
                          logViewMode === "search" ? "bg-[var(--ss-purple-fill)] text-white" : "bg-card text-muted-foreground hover:bg-muted",
                        )}
                        data-testid="logs-tab-search"
                      >
                        Log Search
                      </button>
                    </div>
                  </div>
                  {logViewMode === "search" ? (
                    <LogSearch
                      reportId={reportId}
                      initialKeyword={logSearchPrefill.keyword}
                      initialNode={logSearchPrefill.node}
                    />
                  ) : (
                    <LogExplorer reportId={reportId} />
                  )}
                </div>
              )}
              {activeTab === "config" && (
                <ConfigHealth
                  reportId={reportId}
                  memoryCeilingAssessment={overview?.memory_ceiling_assessment}
                  swapAssessment={overview?.swap_assessment}
                />
              )}
              {activeTab === "recommendations" && (
                <div className="space-y-6">
                  <GleanContextPanel reportId={reportId} />
                  <ClusterReportAnalysis reportId={reportId} overview={overview} />
                  <Recommendations reportId={reportId} onNavigateTab={handleInvestigationNavigate} />
                </div>
              )}
            </Suspense>
          </div>
        </main>
      </div>

      <CommandPalette
        open={paletteOpen}
        onOpenChange={setPaletteOpen}
        activeTab={activeTab}
        capabilities={capabilities}
        currentReportId={reportId}
        onSelectSection={openTab}
        onSelectReport={(id) => navigate(`/report/${id}/${activeTab}`)}
        onBackToReports={() => navigate("/")}
        actions={paletteActions}
      />
    </div>
  );
}
