import { useState, useCallback, useRef, useEffect, useMemo } from "react";
import { useNavigate } from "react-router-dom";
import {
  Upload, FileArchive, Trash2, ChevronRight, Loader2,
  AlertTriangle, CheckCircle2, CircleHelp, XCircle,
  RefreshCw, Search, X, ArrowUpDown, ArrowUp, ArrowDown,
  ShieldCheck, GitCompareArrows, BarChart3,
} from "lucide-react";
import { toast } from "sonner";
import DuplicateReportNotice from "@/components/DuplicateReportNotice";
import {
  buildDuplicateNotice, duplicateNoticePhase, duplicateToastCopy,
} from "@/lib/duplicateNotice";
import {
  uploadReport, importReport, listAllReports, deleteReport, compareReports,
  getTelemetrySettings, updateTelemetrySettings,
  getGleanStatus, updateGleanConfig, saveGleanToken, clearGleanToken, testGleanConnection,
} from "@/lib/api";
import { getHealthBucket, getHealthGrade, getHealthScore, healthColor } from "@/lib/utils-sdb";
import {
  bucketByPeriod, computeStatusBreakdown, computeDeploymentBreakdown,
  buildUploadsTimeline, deltaFrom, filterReports, sortReports,
} from "@/lib/dashboard-utils";
import KpiStrip from "@/components/dashboard/KpiStrip";
import DataPagination from "@/components/DataPagination";
import { usePagination } from "@/hooks/usePagination";
import ThemeToggle from "@/components/dashboard/ThemeToggle";
import HelpMenu from "@/guided-mode/HelpMenu";
import ExplainPagePanel from "@/guided-mode/ExplainPagePanel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Progress } from "@/components/ui/progress";
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table, TableBody, TableCell, TableHead, TableHeader, TableRow,
} from "@/components/ui/table";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { buttonVariants } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { publicAsset } from "@/lib/hostContext";
import { isTypingTarget } from "@/hooks/useDashboardShortcuts";
import SectionHeader from "@/components/shell/SectionHeader";
import { clearNodeHealthCache } from "@/lib/nodeHealthCache";
import StatePanel from "@/components/shell/StatePanel";

const SS_LOGO_BLACK = publicAsset("singlestore-logo-white.svg");
const S2RS_LOGO = publicAsset("assets/s2rs-logo.svg");

const VALID_EXTS = [".tar.gz", ".tgz", ".tar", ".gz", ".zip", ".log", ".txt", ".json", ".tsv", ".cnf", ".conf"];
const ACCEPT_ATTR = ".zip,.tar,.tar.gz,.tgz,.gz,.log,.txt,.json,.tsv,.cnf,.conf,application/zip,application/x-tar,application/gzip,application/x-gzip,application/json,text/plain,application/octet-stream";

function formatFileSize(bytes) {
  if (bytes == null || bytes === "" || Number.isNaN(Number(bytes))) return "—";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  let size = Number(bytes);
  while (size >= 1024 && i < units.length - 1) { size /= 1024; i++; }
  return `${size.toFixed(i > 1 ? 1 : 0)} ${units[i]}`;
}

function formatPackageType(detectedFormat) {
  const f = String(detectedFormat || "").toLowerCase();
  if (!f) return { label: "—", title: "Unknown" };
  if (f === "zip") return { label: "ZIP", title: "ZIP archive" };
  if (f === "tar.gz") return { label: "Tarball", title: "Compressed tarball (.tar.gz/.tgz)" };
  if (f === "tar") return { label: "Tarball", title: "Tar archive (.tar)" };
  if (f === "gz") return { label: "GZIP", title: "Gzip file (.gz)" };
  if (f === "directory") return { label: "Folder", title: "Imported directory" };
  if (f === "sparse") return { label: "Partial", title: "Sparse log or configuration input" };
  return { label: detectedFormat, title: String(detectedFormat) };
}

function formatDeploymentMethod(method) {
  const m = String(method || "");
  if (!m) return { label: "—", title: "Not analyzed yet" };
  return { label: m, title: m };
}

function deploymentTitle(r) {
  const method = String(r?.deployment_method || "");
  const confidence = String(r?.deployment_confidence || "");
  const signals = String(r?.deployment_signals || "");
  const lines = [];
  if (method) lines.push(method);
  if (confidence) lines.push(`Confidence: ${confidence}`);
  if (signals) lines.push(`Signals: ${signals}`);
  return lines.join("\n") || "Not analyzed yet";
}

function lastUpdatedLabel(ts) {
  if (!ts) return "—";
  const diff = Date.now() - ts;
  if (diff < 5_000) return "just now";
  const sec = Math.round(diff / 1000);
  if (sec < 60) return `${sec}s ago`;
  const min = Math.round(sec / 60);
  if (min < 60) return `${min}m ago`;
  return new Date(ts).toLocaleTimeString();
}

function parseUploadError(err) {
  let msg = "Upload failed";
  const data = err?.response?.data;
  if (data?.detail) {
    const d = data.detail;
    if (typeof d === "string") msg = d;
    else if (d.message) msg = d.message;
    else if (d.error) msg = d.error;
    else if (Array.isArray(d.details)) msg = d.details.join(", ");
    else msg = JSON.stringify(d);
  } else if (typeof data === "string") msg = data;
  else if (data?.error) msg = data.error;
  else if (data?.message) msg = data.message;
  else if (err?.message) msg = err.message;
  if (msg === "Upload failed" && err?.response?.status) {
    const s = err.response.status;
    if (s === 413) msg = "File too large – maximum 10 GB allowed";
    else if (s === 400) msg = "Invalid file format or filename";
    else if (s === 500) msg = "Server error during upload – please try again";
  }
  return msg;
}

function SortHeader({ label, columnKey, sortKey, sortDir, onChange, align = "left" }) {
  const active = sortKey === columnKey;
  const Icon = !active ? ArrowUpDown : sortDir === "asc" ? ArrowUp : ArrowDown;
  const ariaSort = !active ? "none" : sortDir === "asc" ? "ascending" : "descending";
  return (
    <TableHead className={cn(align === "right" && "text-right")} aria-sort={ariaSort}>
      <button
        type="button"
        onClick={() => onChange(columnKey)}
        className={cn(
          "inline-flex items-center gap-1 rounded-sm font-medium hover:text-foreground focus-visible:outline-2",
          active && "text-foreground",
        )}
        data-testid={`sort-${columnKey}`}
      >
        {label}
        <Icon aria-hidden="true" className={cn("size-3.5", !active && "opacity-50")} />
        <span className="sr-only">{active ? `, sorted ${ariaSort}` : ", sortable"}</span>
      </button>
    </TableHead>
  );
}

function healthDisplay(report) {
  const score = getHealthScore(report?.health_score);
  const grade = getHealthGrade(report);
  const bucket = getHealthBucket(report);
  if (score != null && grade) {
    return {
      bucket,
      color: healthColor(grade),
      label: `${grade} · ${score}`,
    };
  }
  return {
    bucket,
    color: healthColor(bucket),
    label: bucket === "unknown" ? "unknown" : bucket,
  };
}

export default function ReportList() {
  const [reports, setReports] = useState([]);
  const [loadingList, setLoadingList] = useState(true);
  const [listError, setListError] = useState(false);
  const [lastUpdated, setLastUpdated] = useState(null);
  const [, setNowTick] = useState(0);

  // Upload state
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [uploadedBytes, setUploadedBytes] = useState(0);
  const [totalBytes, setTotalBytes] = useState(0);
  const [uploadSpeed, setUploadSpeed] = useState(0);
  const [importing, setImporting] = useState(false);
  const [importPath, setImportPath] = useState("");
  const [dragOver, setDragOver] = useState(false);
  const [duplicateNotice, setDuplicateNotice] = useState(null);
  const [anonymize, setAnonymize] = useState(false);
  const [telemetryEnabled, setTelemetryEnabled] = useState(false);
  const [telemetrySaving, setTelemetrySaving] = useState(false);
  const [gleanEnabled, setGleanEnabled] = useState(false);
  const [gleanUrl, setGleanUrl] = useState("");
  const [gleanAuthMode, setGleanAuthMode] = useState("bearer");
  const [gleanAutoCheck, setGleanAutoCheck] = useState(false);
  const [gleanTokenConfigured, setGleanTokenConfigured] = useState(false);
  const [gleanTokenInput, setGleanTokenInput] = useState("");
  const [gleanSaving, setGleanSaving] = useState(false);
  const [gleanTesting, setGleanTesting] = useState(false);
  const [gleanTestResult, setGleanTestResult] = useState(null);
  const [compareIds, setCompareIds] = useState([]);
  const [compareResult, setCompareResult] = useState(null);
  const [comparing, setComparing] = useState(false);
  const fileRef = useRef(null);
  const searchRef = useRef(null);
  const uploadStartRef = useRef(null);
  const navigate = useNavigate();

  // Filter / sort / search state
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [timeFilter, setTimeFilter] = useState(null);
  const [sortKey, setSortKey] = useState("uploaded_at");
  const [sortDir, setSortDir] = useState("desc");
  const [chartRange, setChartRange] = useState("14d");
  const [chartMode, setChartMode] = useState("stacked");
  const [pendingDeleteId, setPendingDeleteId] = useState(null);

  const fetchReports = useCallback(async (silent = false) => {
    if (!silent) setLoadingList(true);
    try {
      const rows = await listAllReports();
      setReports(Array.isArray(rows) ? rows : []);
      setLastUpdated(Date.now());
      setListError(false);
    } catch {
      setListError(true);
      // keep last known reports; toast only on user-triggered refresh
      if (!silent) toast.error("Could not load Cluster Reports");
    } finally {
      if (!silent) setLoadingList(false);
    }
  }, []);

  useEffect(() => { fetchReports(); }, [fetchReports]);

  useEffect(() => {
    getTelemetrySettings()
      .then((res) => setTelemetryEnabled(Boolean(res.data?.enabled)))
      .catch(() => setTelemetryEnabled(false));
    getGleanStatus()
      .then((res) => {
        setGleanEnabled(Boolean(res.data?.enabled));
        if (res.data?.auth_mode === "oauth" || res.data?.auth_mode === "bearer") {
          setGleanAuthMode(res.data.auth_mode);
        }
        setGleanAutoCheck(Boolean(res.data?.auto_check));
        setGleanTokenConfigured(Boolean(res.data?.token_configured));
      })
      .catch(() => setGleanEnabled(false));
  }, []);

  // Auto-refresh while any report is processing
  useEffect(() => {
    const processing = reports.some((r) => r.status === "processing");
    if (!processing) return;
    const id = setInterval(() => fetchReports(true), 3000);
    return () => clearInterval(id);
  }, [reports, fetchReports]);

  // "/" focuses the Cluster Report search, matching common list-page conventions.
  useEffect(() => {
    const onKeyDown = (e) => {
      if (e.key !== "/" || e.metaKey || e.ctrlKey || e.altKey || isTypingTarget(e.target)) return;
      e.preventDefault();
      searchRef.current?.focus();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  // Re-render every 30s so "Last updated" stays fresh
  useEffect(() => {
    const id = setInterval(() => setNowTick((n) => n + 1), 30_000);
    return () => clearInterval(id);
  }, []);

  // Derived data
  const periods = useMemo(() => {
    const b = bucketByPeriod(reports);
    return {
      ...b,
      trend24h: deltaFrom(b.last24h, b.prev24h),
      trend7d: deltaFrom(b.last7d, b.prev7d),
    };
  }, [reports]);

  const statusBreakdown = useMemo(() => computeStatusBreakdown(reports), [reports]);
  const deploymentBreakdown = useMemo(() => computeDeploymentBreakdown(reports), [reports]);

  const timelineDays = chartRange === "7d" ? 7 : chartRange === "30d" ? 30 : 14;
  const timeline = useMemo(
    () => buildUploadsTimeline(reports, timelineDays),
    [reports, timelineDays]
  );

  const visibleReports = useMemo(() => {
    const filtered = filterReports(reports, { search, statusFilter, timeFilter });
    const sorted = sortReports(filtered, { key: sortKey, dir: sortDir });
    return sorted;
  }, [reports, search, statusFilter, timeFilter, sortKey, sortDir]);
  const reportPager = usePagination(visibleReports, {
    initialPageSize: 50,
    resetKey: `${search}|${statusFilter}|${timeFilter}|${sortKey}|${sortDir}`,
  });

  const hasDiagnosticsReady = useMemo(
    () => reports.some((r) => r.status === "ready" && r.diagnostics_ready),
    [reports],
  );

  const duplicatePhase = useMemo(
    () => (duplicateNotice ? duplicateNoticePhase(duplicateNotice, reports) : "pending"),
    [duplicateNotice, reports],
  );

  // Surface a duplicate submission once: one toast plus a persistent inline notice.
  // Later status changes only update the notice text, never toast again.
  const announceDuplicate = (data, submittedName) => {
    const notice = buildDuplicateNotice(data, submittedName);
    if (!notice) return false;
    const { message, description } = duplicateToastCopy(notice);
    toast.warning(message, { description, duration: 12000 });
    setDuplicateNotice(notice);
    return true;
  };

  // Handlers
  const handleSort = (key) => {
    if (sortKey === key) {
      setSortDir((d) => (d === "asc" ? "desc" : "asc"));
    } else {
      setSortKey(key);
      setSortDir(key === "report_name" || key === "health_score" ? "asc" : "desc");
    }
  };

  const handleKpiSelect = (id) => {
    if (id === "last24h" || id === "last7d") {
      setTimeFilter((cur) => (cur === id ? null : id));
      setStatusFilter("all");
      return;
    }
    setTimeFilter(null);
    setStatusFilter((cur) => (cur === id ? "all" : id));
  };

  const handleUpload = async (file) => {
    if (!file) return;
    const lower = (file.name || "").toLowerCase();
    if (!VALID_EXTS.some((ext) => lower.endsWith(ext))) {
      toast.error("Accepted formats: Cluster Report archives or .log, .txt, .json, .tsv, .cnf, .conf");
      return;
    }
    setUploading(true);
    setUploadProgress(0);
    setTotalBytes(file.size);
    setUploadedBytes(0);
    uploadStartRef.current = Date.now();
    try {
      const res = await uploadReport(file, (e) => {
        if (e.total) {
          const pct = Math.round((e.loaded / e.total) * 100);
          setUploadProgress(pct);
          setUploadedBytes(e.loaded);
          const elapsed = (Date.now() - uploadStartRef.current) / 1000;
          if (elapsed > 0.5) setUploadSpeed(e.loaded / elapsed);
        }
      }, { anonymize });
      const fmt = lower.endsWith(".zip")
        ? "Extracted directory (zip)"
        : lower.endsWith(".tar.gz") || lower.endsWith(".tgz")
          ? "Compressed archive (tar.gz)"
          : lower.endsWith(".tar")
            ? "Tar archive (.tar)"
            : lower.endsWith(".gz")
              ? "Gzip archive (.gz)"
              : "Unknown format";
      if (!announceDuplicate(res?.data, file.name)) {
        setDuplicateNotice(null);
        toast.success(`Uploaded. Detected format: ${fmt}. Parsing started.`);
      }
      fetchReports(true);
    } catch (err) {
      toast.error("Upload failed: " + parseUploadError(err));
    } finally {
      setUploading(false);
      setUploadProgress(0);
    }
  };

  const handleImport = async () => {
    const path = (importPath || "").trim();
    if (!path) { toast.error("Enter a file or directory path"); return; }
    setImporting(true);
    try {
      const res = await importReport(path, { anonymize });
      const reportId = res.data?.id;
      const isDuplicate = announceDuplicate(res?.data, path.split(/[\\/]/).filter(Boolean).pop() || path);
      setImportPath("");
      fetchReports(true);
      if (isDuplicate) {
        // Stay on the list so the inline duplicate notice stays visible.
        return;
      }
      setDuplicateNotice(null);
      toast.success("Import queued. Opening Diagnostics tab…");
      if (reportId) {
        navigate(`/report/${reportId}/diagnostics`);
      }
    } catch (err) {
      toast.error("Import failed: " + parseUploadError(err));
    } finally {
      setImporting(false);
    }
  };

  const handleDelete = (e, id) => {
    e.stopPropagation();
    setPendingDeleteId(id);
  };

  const confirmDelete = async () => {
    if (!pendingDeleteId) return;
    try {
      await deleteReport(pendingDeleteId);
      clearNodeHealthCache(pendingDeleteId);
      toast.success("Deleted");
      fetchReports(true);
    } catch {
      toast.error("Delete failed");
    } finally {
      setPendingDeleteId(null);
    }
  };

  const handleCompareSelect = (id) => {
    setCompareResult(null);
    setCompareIds((current) => {
      if (current.includes(id)) return current.filter((item) => item !== id);
      return [...current.slice(-1), id];
    });
  };

  const runComparison = async () => {
    if (compareIds.length !== 2) return;
    setComparing(true);
    try {
      const response = await compareReports(compareIds[0], compareIds[1]);
      setCompareResult(response.data);
    } catch (err) {
      toast.error("Comparison failed: " + parseUploadError(err));
    } finally {
      setComparing(false);
    }
  };

  const toggleTelemetry = async (enabled) => {
    setTelemetrySaving(true);
    try {
      const response = await updateTelemetrySettings(enabled);
      setTelemetryEnabled(Boolean(response.data?.enabled));
      toast.success(enabled ? "Local usage analytics enabled" : "Local usage analytics disabled");
    } catch {
      toast.error("Could not update analytics setting");
    } finally {
      setTelemetrySaving(false);
    }
  };

  const saveGlean = async (
    enabled,
    url = gleanUrl,
    authMode = gleanAuthMode,
    autoCheck = gleanAutoCheck,
  ) => {
    if (enabled && !String(url || "").trim() && !gleanEnabled) {
      toast.error("Enter the Glean MCP URL first");
      return;
    }
    setGleanSaving(true);
    try {
      const response = await updateGleanConfig({
        enabled,
        url: String(url || "").trim(),
        auth_mode: authMode,
        auto_check: Boolean(autoCheck),
      });
      setGleanEnabled(Boolean(response.data?.enabled));
      if (response.data?.auth_mode) setGleanAuthMode(response.data.auth_mode);
      setGleanAutoCheck(Boolean(response.data?.auto_check));
      setGleanTokenConfigured(Boolean(response.data?.token_configured));
      setGleanTestResult(null);
      toast.success(enabled ? "Glean MCP settings saved" : "Glean MCP disabled");
    } catch (err) {
      const msg = err?.response?.data?.detail?.message || "Could not update Glean MCP settings";
      toast.error(msg);
    } finally {
      setGleanSaving(false);
    }
  };

  const handleSaveGleanToken = async () => {
    const cleaned = gleanTokenInput.trim();
    if (!cleaned) {
      toast.error("Enter a Glean MCP token first");
      return;
    }
    setGleanSaving(true);
    try {
      const response = await saveGleanToken(cleaned);
      setGleanTokenInput("");
      setGleanTokenConfigured(Boolean(response.data?.token_configured));
      setGleanTestResult(null);
      toast.success("Glean MCP token saved to macOS Keychain");
    } catch (err) {
      const msg = err?.response?.data?.detail?.message || "Could not save token to Keychain";
      toast.error(msg);
    } finally {
      setGleanSaving(false);
    }
  };

  const handleClearGleanToken = async () => {
    setGleanSaving(true);
    try {
      const response = await clearGleanToken();
      setGleanTokenInput("");
      setGleanTokenConfigured(Boolean(response.data?.token_configured));
      setGleanTestResult(null);
      toast.success("Glean MCP token cleared from Keychain");
    } catch (err) {
      const msg = err?.response?.data?.detail?.message || "Could not clear token from Keychain";
      toast.error(msg);
    } finally {
      setGleanSaving(false);
    }
  };

  const handleTestGlean = async () => {
    setGleanTesting(true);
    setGleanTestResult(null);
    try {
      const response = await testGleanConnection();
      setGleanTestResult(response.data || null);
    } catch {
      setGleanTestResult({ ok: false, state: "unreachable", message: "Could not reach local backend to test Glean MCP." });
    } finally {
      setGleanTesting(false);
    }
  };

  const etaSeconds = uploadSpeed > 0 ? Math.round((totalBytes - uploadedBytes) / uploadSpeed) : null;
  const etaStr = etaSeconds != null
    ? (etaSeconds > 60 ? `${Math.floor(etaSeconds / 60)}m ${etaSeconds % 60}s` : `${etaSeconds}s`)
    : "";

  const totalCount = reports.length;
  const reportTableCount = reports.length;
  const isFiltering = statusFilter !== "all" || timeFilter != null || search.trim().length > 0;
  const activeKpi = timeFilter || statusFilter;

  const clearFilters = () => { setSearch(""); setStatusFilter("all"); setTimeFilter(null); };
  const openReport = (r) => { if (r.status === "ready") navigate(`/report/${r.id}`); };

  return (
    <div className="min-h-screen bg-background text-foreground">
      {/* ─── Top Bar ─────────────────────────────────────── */}
      <header className="sticky top-0 z-30 border-b bg-card/85 backdrop-blur supports-[backdrop-filter]:bg-card/70">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 py-2.5 flex items-center gap-3 sm:gap-4">
          <img src={SS_LOGO_BLACK} alt="SingleStore" className="h-auto w-[120px] shrink-0 invert sm:w-[150px] dark:invert-0" data-testid="app-logo" />
          <Separator orientation="vertical" className="hidden sm:block h-6" />
          <div className="flex items-center gap-2 min-w-0">
            <span className="hidden text-base font-semibold text-foreground sm:inline" data-testid="app-title">Report Sniffer</span>
            <Badge className="text-[10px] font-bold border-0"
              style={{ background: "var(--ss-purple-light)", color: "var(--ss-purple)" }}>v1</Badge>
          </div>
          <div className="ml-auto flex items-center gap-2">
            <span className="hidden md:inline-flex items-center gap-1.5 text-[11px] text-muted-foreground" title="No Cluster Report data leaves this machine">
              <span className="size-1.5 rounded-full bg-[var(--ss-green)]" aria-hidden="true" />
              Local-first · offline
            </span>
            <span className="hidden sm:inline text-[11px] tabular-nums text-muted-foreground" data-testid="last-updated">
              Updated {lastUpdatedLabel(lastUpdated)}
            </span>
            <Button
              type="button"
              variant="outline"
              size="icon"
              onClick={() => fetchReports()}
              aria-label="Refresh Cluster Reports"
              title="Refresh"
              data-testid="refresh-button"
              disabled={loadingList}
            >
              <RefreshCw className={loadingList ? "animate-spin" : ""} />
            </Button>
            <HelpMenu compact />
            <ThemeToggle />
          </div>
        </div>
      </header>

      <main id="main-content" tabIndex={-1} className="max-w-7xl mx-auto px-4 sm:px-6 py-6 flex flex-col gap-6 outline-none">
        <ExplainPagePanel />

        {/* ─── Analyze: upload / import / privacy ───────────── */}
        <section aria-labelledby="analyze-heading" className="flex flex-col gap-3">
          <div className="flex items-center gap-3">
            <img
              src={S2RS_LOGO}
              alt=""
              aria-hidden="true"
              className="size-10 shrink-0 rounded-[22%] shadow-md shadow-black/20"
              data-testid="hero-logo"
            />
            <SectionHeader
              as="h1"
              title={<span id="analyze-heading">Analyze a SingleStore Cluster Report</span>}
              description="Instant cluster insight for SingleStore Support Engineers. Parsing runs locally on this machine."
            />
          </div>
          {reports.some((r) => r.status === "ready") && !hasDiagnosticsReady && (
            <p className="text-xs p-3 border rounded-md" style={{ borderColor: "var(--ss-warning)", color: "var(--ss-warning)" }} data-testid="no-diagnostics-banner">
              No Cluster Report in this workspace has complete diagnostics panels yet. Use Import with an extracted sdb-report directory (not the Query Tracer test fixture).
            </p>
          )}
          {duplicateNotice && (
            <DuplicateReportNotice
              notice={duplicateNotice}
              phase={duplicatePhase}
              onDismiss={() => setDuplicateNotice(null)}
            />
          )}
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
            <Card
              role="button"
              tabIndex={uploading ? -1 : 0}
              aria-label="Upload a Cluster Report: drop a file here or press Enter to browse"
              aria-disabled={uploading || undefined}
              className={cn(
                "lg:col-span-2 cursor-pointer border-dashed transition-colors hover:border-primary/50 hover:bg-accent/30 focus-visible:outline-2 focus-visible:outline-offset-2",
                dragOver && "border-primary bg-accent/40"
              )}
              data-testid="upload-dropzone"
              data-guide-id="reports.upload"
              onClick={() => !uploading && fileRef.current?.click()}
              onKeyDown={(e) => {
                if (uploading || (e.key !== "Enter" && e.key !== " ")) return;
                e.preventDefault();
                fileRef.current?.click();
              }}
              onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
              onDragLeave={() => setDragOver(false)}
              onDrop={(e) => { e.preventDefault(); setDragOver(false); handleUpload(e.dataTransfer.files[0]); }}
            >
              <CardContent className="p-6 h-full flex items-center">
                <input
                  ref={fileRef}
                  type="file"
                  accept={ACCEPT_ATTR}
                  className="hidden"
                  onChange={(e) => handleUpload(e.target.files[0])}
                  data-testid="file-input"
                />
                {uploading ? (
                  <div className="flex w-full flex-col items-center gap-3" role="status" aria-live="polite">
                    <Loader2 className="animate-spin text-primary" aria-hidden="true" />
                    <p className="text-sm font-semibold tabular-nums text-foreground">
                      Uploading {formatFileSize(uploadedBytes)} of {formatFileSize(totalBytes)} ({uploadProgress}%)
                    </p>
                    {etaStr && (
                      <p className="text-xs tabular-nums text-muted-foreground">
                        {formatFileSize(uploadSpeed)}/s · {etaStr} remaining
                      </p>
                    )}
                    <Progress value={uploadProgress} className="w-full max-w-sm h-2" aria-label="Upload progress" />
                  </div>
                ) : (
                  <div className="flex w-full flex-col items-center gap-3 text-center sm:flex-row sm:text-left">
                    <span className="flex size-11 shrink-0 items-center justify-center rounded-md bg-primary/10 text-primary">
                      <Upload aria-hidden="true" />
                    </span>
                    <div className="flex flex-col gap-2">
                      <p className="text-sm font-semibold text-foreground">
                        Drop a diagnostic report here or click to browse
                      </p>
                      <div className="flex gap-1.5 text-xs flex-wrap justify-center sm:justify-start">
                        <Badge variant="outline">.tar.gz / .tgz</Badge>
                        <Badge variant="outline">.tar / .gz</Badge>
                        <Badge variant="outline">.zip</Badge>
                        <Badge variant="outline">single log / config</Badge>
                      </div>
                      <p className="text-[11px] text-muted-foreground">
                        Complete Cluster Reports up to 10 GB; sparse files up to 25 MB
                      </p>
                    </div>
                  </div>
                )}
              </CardContent>
            </Card>

            <Card>
              <CardHeader className="p-5 pb-2">
                <CardTitle className="text-sm">Import from path</CardTitle>
                <CardDescription>Local folder or archive on this machine</CardDescription>
              </CardHeader>
              <CardContent className="p-5 pt-0 flex flex-col gap-3">
                <label htmlFor="import-path" className="sr-only">Cluster Report path</label>
                <Input
                  id="import-path"
                  value={importPath}
                  onChange={(e) => setImportPath(e.target.value)}
                  placeholder="/absolute/path/to/cluster-report"
                  disabled={uploading || importing}
                  className="font-mono text-xs"
                  data-testid="import-path-input"
                  onKeyDown={(e) => { if (e.key === "Enter") handleImport(); }}
                />
                <Button
                  onClick={handleImport}
                  disabled={uploading || importing}
                  data-testid="import-path-button"
                >
                  {importing ? "Importing…" : "Import Cluster Report"}
                </Button>
              </CardContent>
            </Card>
          </div>

          <div className="flex flex-col gap-3 rounded-lg border border-primary/20 bg-primary/[0.03] px-4 py-3 md:flex-row md:items-start md:gap-8">
            <label className="flex items-start gap-3 cursor-pointer">
              <input
                type="checkbox"
                checked={anonymize}
                onChange={(e) => setAnonymize(e.target.checked)}
                className="mt-0.5 size-4 accent-[var(--ss-purple)]"
                data-testid="anonymize-toggle"
              />
              <span>
                <span className="flex items-center gap-2 text-sm font-semibold"><ShieldCheck className="size-4 text-primary" aria-hidden="true" /> Anonymize customer data</span>
                <span className="block text-xs text-muted-foreground mt-0.5">Masks hosts, IP addresses, database names, and credentials before persistent storage. Off by default; enable it before uploading if you need masked identifiers.</span>
              </span>
            </label>
            <label className="flex items-start gap-3 cursor-pointer md:max-w-md">
              <input
                type="checkbox"
                checked={telemetryEnabled}
                disabled={telemetrySaving}
                onChange={(e) => toggleTelemetry(e.target.checked)}
                className="mt-0.5 size-4 accent-[var(--ss-purple)]"
                data-testid="telemetry-toggle"
              />
              <span>
                <span className="flex items-center gap-2 text-sm font-semibold"><BarChart3 className="size-4 text-primary" aria-hidden="true" /> Local usage analytics</span>
                <span className="block text-xs text-muted-foreground mt-0.5">Optional allowlisted metrics stored locally only. No report data leaves this machine.</span>
              </span>
            </label>
            <div className="flex flex-col gap-2 md:max-w-md">
              <label className="flex items-start gap-3 cursor-pointer">
                <input
                  type="checkbox"
                  checked={gleanEnabled}
                  disabled={gleanSaving}
                  onChange={(e) => saveGlean(e.target.checked)}
                  className="mt-0.5 size-4 accent-[var(--ss-purple)]"
                  data-testid="glean-mcp-toggle"
                />
                <span>
                  <span className="flex items-center gap-2 text-sm font-semibold">Zendesk and Slack via Glean</span>
                  <span className="block text-xs text-muted-foreground mt-0.5">Off by default. Sends only an anonymized fingerprint to a loopback or hosted Glean MCP URL. Tokens are stored only in macOS Keychain (never in settings JSON).</span>
                </span>
              </label>
              <label className="flex flex-col gap-1 text-xs font-semibold" htmlFor="glean-mcp-url">
                Glean MCP URL
                <input
                  id="glean-mcp-url"
                  value={gleanUrl}
                  onChange={(e) => setGleanUrl(e.target.value)}
                  onBlur={() => { if (gleanEnabled && gleanUrl.trim()) saveGlean(true, gleanUrl); }}
                  placeholder="https://<subdomain>.glean.com/mcp/..."
                  className="rounded-md border border-border bg-background px-2 py-1.5 text-sm font-normal"
                  data-testid="glean-mcp-url"
                />
              </label>
              <label className="flex flex-col gap-1 text-xs font-semibold" htmlFor="glean-auth-mode">
                Authentication mode
                <select
                  id="glean-auth-mode"
                  value={gleanAuthMode}
                  disabled={gleanSaving}
                  onChange={(e) => {
                    const nextMode = e.target.value;
                    setGleanAuthMode(nextMode);
                    if (gleanEnabled || gleanUrl.trim()) {
                      saveGlean(gleanEnabled, gleanUrl, nextMode, gleanAutoCheck);
                    }
                  }}
                  className="rounded-md border border-border bg-background px-2 py-1.5 text-sm font-normal"
                  data-testid="glean-auth-mode"
                >
                  <option value="bearer">Bearer token (Keychain)</option>
                  <option value="oauth">Browser OAuth (mcp-remote)</option>
                </select>
              </label>
              {gleanAuthMode === "bearer" && (
                <div className="flex flex-col gap-1.5 rounded-md border border-border/70 bg-background/60 p-2">
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-semibold">Keychain token</span>
                    <span className="text-muted-foreground" data-testid="glean-token-status">
                      {gleanTokenConfigured ? "Token saved in Keychain" : "No token saved"}
                    </span>
                  </div>
                  <input
                    type="password"
                    autoComplete="off"
                    value={gleanTokenInput}
                    onChange={(e) => setGleanTokenInput(e.target.value)}
                    placeholder="Paste Glean MCP bearer token"
                    className="rounded-md border border-border bg-background px-2 py-1 text-xs font-normal"
                    data-testid="glean-token-input"
                  />
                  <div className="flex flex-wrap gap-2">
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      disabled={gleanSaving || !gleanTokenInput.trim()}
                      onClick={handleSaveGleanToken}
                      data-testid="glean-save-token"
                    >
                      Save Token to Keychain
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      variant="ghost"
                      disabled={gleanSaving || !gleanTokenConfigured}
                      onClick={handleClearGleanToken}
                      data-testid="glean-clear-token"
                    >
                      Clear Token
                    </Button>
                  </div>
                </div>
              )}
              <label className="flex items-center gap-2 text-xs cursor-pointer">
                <input
                  type="checkbox"
                  checked={gleanAutoCheck}
                  disabled={gleanSaving}
                  onChange={(e) => {
                    const nextAuto = e.target.checked;
                    setGleanAutoCheck(nextAuto);
                    saveGlean(gleanEnabled, gleanUrl, gleanAuthMode, nextAuto);
                  }}
                  className="size-3.5 accent-[var(--ss-purple)]"
                  data-testid="glean-auto-check"
                />
                <span>Auto-check Zendesk &amp; Slack when opening a report</span>
              </label>
              <div className="flex items-center gap-2">
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={gleanTesting || gleanSaving}
                  onClick={handleTestGlean}
                  data-testid="glean-test-connection"
                >
                  {gleanTesting ? "Testing…" : "Test Connection"}
                </Button>
                {gleanTestResult && (
                  <span
                    className={cn(
                      "text-xs",
                      gleanTestResult.ok ? "text-emerald-600 dark:text-emerald-400" : "text-amber-600 dark:text-amber-400",
                    )}
                    data-testid="glean-test-result"
                  >
                    {gleanTestResult.message}
                  </span>
                )}
              </div>
            </div>
          </div>
        </section>

        {/* ─── Cluster Reports ─────────────────────────────── */}
        <section aria-labelledby="reports-heading" className="flex flex-col gap-3">
          <SectionHeader
            title={<span id="reports-heading">Cluster Reports</span>}
            titleTestId="reports-heading"
            description={
              <>
                {visibleReports.length} of {reportTableCount} {reportTableCount === 1 ? "Cluster Report" : "Cluster Reports"}
                {isFiltering ? " · filtered" : ""}
                {isFiltering && (
                  <Button type="button" variant="link" onClick={clearFilters} className="ml-1 h-auto p-0 text-xs">
                    Clear filters
                  </Button>
                )}
              </>
            }
          />

          <div data-testid="kpi-strip" data-guide-id="reports.kpis">
            <KpiStrip
              totals={totalCount}
              periods={periods}
              status={statusBreakdown}
              activeFilter={activeKpi}
              onSelect={handleKpiSelect}
            />
          </div>

          <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden="true" />
              <label htmlFor="report-search" className="sr-only">Search Cluster Reports</label>
              <Input
                id="report-search"
                ref={searchRef}
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Escape") setSearch(""); }}
                placeholder="Search name, version, deployment…"
                className="pl-8 pr-12 h-9 text-xs w-full sm:w-72"
                aria-keyshortcuts="/"
                data-testid="search-input"
              />
              {search ? (
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  onClick={() => setSearch("")}
                  className="absolute right-0 top-1/2 -translate-y-1/2 size-8"
                  aria-label="Clear search"
                >
                  <X />
                </Button>
              ) : (
                <kbd className="pointer-events-none absolute right-2 top-1/2 -translate-y-1/2 rounded bg-muted px-1.5 font-mono text-[10px] text-muted-foreground" aria-hidden="true">/</kbd>
              )}
            </div>
            <ToggleGroup
              type="single"
              value={statusFilter}
              onValueChange={(v) => {
                if (!v) return;
                setTimeFilter(null);
                setStatusFilter(v);
              }}
              className="flex-wrap justify-start"
              aria-label="Filter by status"
            >
              {[
                { id: "all", label: "All" },
                { id: "critical", label: "Critical" },
                { id: "warning", label: "Warning" },
                { id: "healthy", label: "Healthy" },
                { id: "processing", label: "Processing" },
                { id: "error", label: "Error" },
              ].map((c) => (
                <ToggleGroupItem
                  key={c.id}
                  value={c.id}
                  size="sm"
                  className="text-xs data-[state=on]:bg-[var(--ss-purple-fill)] data-[state=on]:text-white"
                  data-testid={`status-chip-${c.id}`}
                >
                  {c.label}
                </ToggleGroupItem>
              ))}
            </ToggleGroup>
          </div>

          {compareIds.length > 0 && (
            <Card className="border-primary/20" data-guide-id="reports.compare">
              <CardContent className="p-3 flex flex-col gap-3">
                <div className="flex flex-col sm:flex-row sm:items-center gap-3 justify-between">
                  <div>
                    <p className="text-sm font-semibold flex items-center gap-2"><GitCompareArrows className="size-4 text-primary" aria-hidden="true" /> Compare diagnostic snapshots</p>
                    <p className="text-xs text-muted-foreground">Select two ready reports in chronological order, then compare findings, topology, and engine variables.</p>
                  </div>
                  <div className="flex items-center gap-2">
                    <Button variant="ghost" size="sm" onClick={() => { setCompareIds([]); setCompareResult(null); }}>
                      Clear
                    </Button>
                    <Button onClick={runComparison} disabled={compareIds.length !== 2 || comparing} data-testid="compare-reports-button">
                      {comparing ? <Loader2 className="animate-spin" /> : <GitCompareArrows />}
                      Compare {compareIds.length}/2
                    </Button>
                  </div>
                </div>
                {compareResult && (
                  <div className="grid grid-cols-2 lg:grid-cols-5 gap-2" data-testid="comparison-summary">
                    {[
                      ["New", compareResult.summary?.new_findings],
                      ["Resolved", compareResult.summary?.resolved_findings],
                      ["Worsened", compareResult.summary?.worsened_findings],
                      ["Config changes", compareResult.summary?.configuration_changes],
                      ["Metric changes", compareResult.summary?.metric_changes],
                    ].map(([label, value]) => (
                      <div key={label} className="rounded-md border bg-muted/30 p-2">
                        <p className="text-lg font-bold tabular-nums">{value ?? "—"}</p>
                        <p className="text-[11px] text-muted-foreground">{label}</p>
                      </div>
                    ))}
                  </div>
                )}
              </CardContent>
            </Card>
          )}

          {loadingList && reportTableCount === 0 ? (
            <Card aria-busy="true" aria-label="Loading Cluster Reports">
              <CardContent className="p-4 flex flex-col gap-2">
                {[1, 2, 3, 4].map((i) => (
                  <Skeleton key={i} className="h-8 w-full" />
                ))}
              </CardContent>
            </Card>
          ) : listError && reportTableCount === 0 ? (
            <StatePanel
              tone="error"
              title="Could not load Cluster Reports"
              description="The local backend did not respond. Check that S2 Report Sniffer is running, then retry."
              actions={<Button variant="outline" onClick={() => fetchReports()}>Retry</Button>}
              testId="reports-error"
            />
          ) : reportTableCount === 0 ? (
            <StatePanel
              tone="empty"
              title="No reports uploaded yet"
              description="Drop an sdb-report archive above or import from a local path"
              actions={<Button onClick={() => fileRef.current?.click()}><Upload /> Upload a Cluster Report</Button>}
              testId="reports-empty"
            />
          ) : visibleReports.length === 0 ? (
            <StatePanel
              tone="info"
              icon={Search}
              title="No reports match the current filters"
              actions={<Button type="button" variant="outline" size="sm" onClick={clearFilters}>Clear filters</Button>}
              testId="reports-filtered-empty"
            />
          ) : (
            <Card className="overflow-hidden" data-guide-id="reports.table">
              <div className="overflow-x-auto">
                <Table className="min-w-[1000px]" data-testid="reports-table">
                  <caption className="sr-only">Cluster Reports. Select a ready row and press Enter to open its dashboard.</caption>
                  <TableHeader>
                    <TableRow className="hover:bg-transparent">
                      <TableHead className="w-12"><span className="sr-only">Select for comparison</span><span aria-hidden="true">Diff</span></TableHead>
                      <SortHeader label="Finding severity" columnKey="health_score" sortKey={sortKey} sortDir={sortDir} onChange={handleSort} />
                      <SortHeader label="Cluster Report" columnKey="report_name" sortKey={sortKey} sortDir={sortDir} onChange={handleSort} />
                      <SortHeader label="Uploaded" columnKey="uploaded_at" sortKey={sortKey} sortDir={sortDir} onChange={handleSort} />
                      <TableHead>Version</TableHead>
                      <SortHeader label="Nodes" columnKey="node_count" sortKey={sortKey} sortDir={sortDir} onChange={handleSort} />
                      <SortHeader label="Issues" columnKey="recommendation_count" sortKey={sortKey} sortDir={sortDir} onChange={handleSort} />
                      <SortHeader label="Package" columnKey="detected_format" sortKey={sortKey} sortDir={sortDir} onChange={handleSort} />
                      <SortHeader label="Deployment" columnKey="deployment_method" sortKey={sortKey} sortDir={sortDir} onChange={handleSort} />
                      <SortHeader label="Size" columnKey="file_size" sortKey={sortKey} sortDir={sortDir} onChange={handleSort} align="right" />
                      <TableHead>Diagnostics</TableHead>
                      <TableHead className="text-right"><span className="sr-only">Actions</span></TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {reportPager.pageItems.map((r) => {
                      const health = healthDisplay(r);
                      const ready = r.status === "ready";
                      return (
                      <TableRow
                        key={r.id}
                        className={cn(ready ? "cursor-pointer" : "cursor-default", "focus-visible:outline-2 focus-visible:-outline-offset-2")}
                        tabIndex={ready ? 0 : undefined}
                        aria-label={ready ? `Open ${r.report_name || "Cluster Report"}` : undefined}
                        onClick={() => openReport(r)}
                        onKeyDown={(e) => {
                          if (e.target !== e.currentTarget) return;
                          if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openReport(r); }
                        }}
                        data-testid={`report-row-${r.id}`}
                      >
                        <TableCell>
                          <input
                            type="checkbox"
                            checked={compareIds.includes(r.id)}
                            disabled={!ready}
                            onClick={(e) => e.stopPropagation()}
                            onChange={() => handleCompareSelect(r.id)}
                            aria-label={`Select ${r.report_name} for comparison`}
                            className="size-4 accent-[var(--ss-purple)]"
                          />
                        </TableCell>
                        <TableCell>
                          <div className="flex items-center gap-2">
                            {r.status === "processing" ? (
                              <Loader2 className="animate-spin text-primary" aria-hidden="true" />
                            ) : r.status === "error" ? (
                              <XCircle className="status-critical" aria-hidden="true" />
                            ) : health.bucket === "critical" ? (
                              <XCircle className="status-critical" aria-hidden="true" />
                            ) : health.bucket === "warning" ? (
                              <AlertTriangle className="status-warning" aria-hidden="true" />
                            ) : health.bucket === "unknown" ? (
                              <CircleHelp className="text-muted-foreground" aria-hidden="true" />
                            ) : (
                              <CheckCircle2 className="status-success" aria-hidden="true" />
                            )}
                            <span className="text-[11px] uppercase tracking-wider font-bold" style={{
                              color: r.status === "processing" ? "var(--ss-purple)" :
                                     r.status === "error" ? "var(--ss-critical)" : health.color
                            }}>
                              {ready ? health.label : r.status}
                            </span>
                          </div>
                        </TableCell>
                        <TableCell className="font-medium text-[13px]">
                          <div className="flex flex-col gap-0.5">
                            <span className="inline-flex items-center gap-2">{r.report_name}</span>
                            <span className="text-[10px] font-mono text-muted-foreground" title={r.id}>{r.id.slice(0, 8)}</span>
                          </div>
                        </TableCell>
                        <TableCell className="text-[12px] tabular-nums text-muted-foreground">{r.uploaded_at ? new Date(r.uploaded_at).toLocaleString() : "—"}</TableCell>
                        <TableCell className="font-mono text-[12px]">{r.version || "—"}</TableCell>
                        <TableCell className="tabular-nums">{r.node_count || "—"}</TableCell>
                        <TableCell>
                          {r.recommendation_count > 0 ? (
                            <Badge variant="warning" className="text-[11px] tabular-nums">
                              {r.recommendation_count}
                            </Badge>
                          ) : "—"}
                        </TableCell>
                        <TableCell>
                          {(() => {
                            const p = formatPackageType(r.detected_format);
                            return (
                              <Badge variant="outline" className="text-[11px]" title={p.title}>
                                {p.label}
                              </Badge>
                            );
                          })()}
                        </TableCell>
                        <TableCell>
                          {(() => {
                            const d = formatDeploymentMethod(r.deployment_method);
                            return (
                              <Badge variant="outline" className="text-[11px] max-w-[140px] truncate" title={deploymentTitle(r) || d.title}>
                                {d.label}
                              </Badge>
                            );
                          })()}
                        </TableCell>
                        <TableCell className="text-right text-[12px] tabular-nums">{formatFileSize(r.file_size)}</TableCell>
                        <TableCell>
                          {ready && r.diagnostics_ready ? (
                            <Badge variant="healthy" className="text-[10px]">Diagnostics</Badge>
                          ) : ready ? (
                            <Badge variant="outline" className="text-[10px] text-muted-foreground" title="Re-import the Cluster Report directory for MV_EVENTS, CPU, and network panels">
                              Dx pending
                            </Badge>
                          ) : "—"}
                        </TableCell>
                        <TableCell className="text-right">
                          <div className="flex items-center justify-end gap-1">
                            {ready && (
                              <Button
                                variant="ghost"
                                size="icon"
                                className="size-7"
                                onClick={(e) => { e.stopPropagation(); navigate(`/report/${r.id}`); }}
                                data-testid={`view-report-${r.id}`}
                                aria-label={`Open ${r.report_name || "Cluster Report"}`}
                              >
                                <ChevronRight />
                              </Button>
                            )}
                            <Button
                              variant="ghost"
                              size="icon"
                              className="size-7 text-muted-foreground hover:text-destructive"
                              onClick={(e) => handleDelete(e, r.id)}
                              data-testid={`delete-report-${r.id}`}
                              aria-label={`Delete ${r.report_name || "Cluster Report"}`}
                            >
                              <Trash2 />
                            </Button>
                          </div>
                        </TableCell>
                      </TableRow>
                      );
                    })}
                  </TableBody>
                </Table>
              </div>
              <DataPagination
                page={reportPager.page}
                pageSize={reportPager.pageSize}
                total={reportPager.total}
                onPageChange={reportPager.setPage}
                onPageSizeChange={reportPager.setPageSize}
                pageSizeOptions={[25, 50, 100, 250]}
                itemLabel="Cluster Reports"
                label="Cluster Report pages"
                testIdPrefix="reports"
              />
            </Card>
          )}
        </section>
      </main>

      <AlertDialog open={!!pendingDeleteId} onOpenChange={(open) => !open && setPendingDeleteId(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete this report?</AlertDialogTitle>
            <AlertDialogDescription>
              This permanently removes the report and its parsed diagnostics from local storage. This action cannot be undone.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              className={cn(buttonVariants({ variant: "destructive" }))}
              onClick={confirmDelete}
            >
              Delete
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
