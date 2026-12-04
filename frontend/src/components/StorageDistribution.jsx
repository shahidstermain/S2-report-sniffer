import { useState, useEffect, useMemo, Fragment } from "react";
import { Loader2, Database, ChevronDown, ChevronRight, Info } from "lucide-react";
import { getReportStorage } from "@/lib/api";
import { asRowList } from "@/lib/utils";
import { formatNumber } from "@/lib/utils-sdb";
import DataPagination from "@/components/DataPagination";
import { usePagination } from "@/hooks/usePagination";
import InfoHint from "./InfoHint";
import DiskIntelligence from "./DiskIntelligence";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";

function diskDbName(row) {
  return row.DATABASE_NAME || row.Database || row.database || row.DB || "—";
}

function diskGb(row) {
  const direct = parseFloat(row.TOTAL_DISK_USAGE_GB);
  if (!Number.isNaN(direct) && direct > 0) return direct;
  const bytes = parseFloat(row._disk_bytes || row.disk_bytes || row.DataSize || row.size || 0);
  return bytes > 0 ? bytes / (1024 ** 3) : 0;
}

function ExpandableCell({ value, label, className = "" }) {
  const [open, setOpen] = useState(false);
  const text = value == null || value === "" ? "—" : typeof value === "object" ? JSON.stringify(value) : String(value);
  const canExpand = text !== "—";

  return (
    <>
      <button
        type="button"
        className={`text-left truncate max-w-[200px] ${canExpand ? "cursor-pointer hover:underline" : "cursor-default"} ${className}`}
        onClick={() => canExpand && setOpen(true)}
        title={canExpand ? "Tap to view full value" : undefined}
        data-testid={canExpand ? "expandable-cell" : undefined}
      >
        {text}
      </button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-w-2xl">
          <DialogHeader>
            <DialogTitle>{label || "Full value"}</DialogTitle>
            <DialogDescription>
              Complete untruncated value from the uploaded report.
            </DialogDescription>
          </DialogHeader>
          <pre className="text-xs font-mono whitespace-pre-wrap break-all max-h-[60vh] overflow-y-auto p-3 border rounded-md bg-muted/30">
            {text}
          </pre>
        </DialogContent>
      </Dialog>
    </>
  );
}

export default function StorageDistribution({ reportId, initialSubTab = "databases" }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [tab, setTab] = useState(initialSubTab || "databases");

  useEffect(() => {
    if (initialSubTab) setTab(initialSubTab);
  }, [initialSubTab]);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    setData(null);
    getReportStorage(reportId)
      .then((res) => {
        if (!cancelled) {
          setData(res.data);
          setLoading(false);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err?.response?.data?.error || err?.message || "Failed to load storage data");
          setLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [reportId]);

  if (loading) {
    return (
      <div className="flex justify-center py-12">
        <Loader2 className="animate-spin" style={{ color: "var(--ss-purple)" }} />
      </div>
    );
  }
  if (error) {
    return (
      <p className="text-sm p-4 status-warning" data-testid="storage-error">
        {error}
      </p>
    );
  }
  if (!data) return <p className="text-sm p-4" style={{ color: "var(--ss-mid-gray)" }}>No data</p>;

  const databases = asRowList(data.databases);
  const storage = asRowList(data.storage);
  const tableStorage = data.table_storage || {};
  const tableStorageCount = tableStorage.summary?.total_tables || 0;
  // Storage endpoint normally unwraps via resolve_database_disk_usage; still
  // coerce in case a stale payload or proxy returns `{ rows: [...] }`.
  const dbDisk = asRowList(data.database_disk_usage);
  const partitions = data.partitions || {};
  const clusterOverhead = data.cluster_overhead || {};
  const blobsDelta = data.blobs_referenced_delta || {};
  const diskDerived = dbDisk.some((row) => row._source === "table_statistics");

  return (
    <div className="animate-fade-in space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center gap-3 sm:gap-4">
        <div className="flex items-center gap-1">
          <h2 className="text-lg font-bold tracking-tight" style={{ fontFamily: "Chivo, sans-serif" }}>
            Storage & Distribution
          </h2>
          <InfoHint label="storage and distribution" content="Database, disk, partition, and table-storage snapshots parsed from the uploaded Cluster Report." />
        </div>
        <div className="sm:ml-auto w-full sm:w-auto overflow-x-auto">
        <div className="flex gap-0 border min-w-max" style={{ borderColor: "var(--ss-divider)" }}>
          {[
            { id: "databases", label: `Databases (${databases.length})` },
            { id: "disk", label: `Disk Usage (${dbDisk.length})` },
            { id: "intelligence", label: "Disk Intelligence" },
            { id: "partitions", label: `Partitions (${Object.keys(partitions).length})` },
            { id: "tables", label: `Tables (${tableStorageCount || storage.length})` },
          ].map(t => (
            <button key={t.id} onClick={() => setTab(t.id)}
              className={`text-[10px] uppercase tracking-widest font-bold px-3 py-1.5 border-r last:border-r-0 ${
                tab === t.id ? "bg-[#820DDF] text-white" : "bg-white text-zinc-500 hover:bg-zinc-50"
              }`} style={{ borderColor: "var(--ss-divider)" }}
              data-testid={`storage-tab-${t.id}`}>{t.label}</button>
          ))}
        </div>
        </div>
      </div>

      {tab === "databases" && <DatabasesView databases={databases} />}
      {tab === "disk" && (
        <DiskUsageView
          dbDisk={dbDisk}
          derived={diskDerived}
          clusterOverhead={clusterOverhead}
          blobsDelta={blobsDelta}
          diskIntelligence={data.disk_intelligence}
        />
      )}
      {tab === "intelligence" && <DiskIntelligence reportId={reportId} />}
      {tab === "partitions" && <PartitionsView partitions={partitions} />}
      {tab === "tables" && <TablesView storage={storage} tableStorage={tableStorage} />}
    </div>
  );
}

function DatabasesView({ databases }) {
  if (!databases.length) return <EmptyState text="No database data available" />;
  return (
    <div className="border" style={{ borderColor: "var(--ss-divider)", background: "var(--ss-white)" }}>
      <div className="border-b px-4 py-3 flex items-center gap-2" style={{ borderColor: "var(--ss-divider)" }}>
        <Database size={14} style={{ color: "var(--ss-mid-gray)" }} />
        <h3 className="text-sm font-bold tracking-tight" style={{ fontFamily: "Chivo, sans-serif" }}>
          SHOW DATABASES EXTENDED
        </h3>
        <span className="text-xs ml-1" style={{ color: "var(--ss-mid-gray)" }}>
          Per-database partition state and replication details
        </span>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full dense-table" data-testid="databases-table">
          <thead>
            <tr>
              <th className="text-left">Database</th>
              <th className="text-left">Role</th>
              <th className="text-left">State</th>
              <th className="text-right">Memory (MB)</th>
              <th className="text-right">Commits</th>
              <th className="text-left">Position</th>
              <th className="text-right">Async Slaves</th>
              <th className="text-right">Sync Slaves</th>
            </tr>
          </thead>
          <tbody>
            {databases.map((db, i) => (
              <tr key={i}>
                <td className="font-medium" style={{ fontFamily: "IBM Plex Sans, sans-serif" }}>
                  <ExpandableCell value={db.Database} label="Database" className="max-w-[160px]" />
                </td>
                <td>
                  <span className={`text-[10px] uppercase tracking-widest font-bold px-1.5 py-0.5 ${
                    (db.Role || "").includes("master") ? "bg-[#820DDF] text-white" : "bg-zinc-100 text-zinc-600"
                  }`}>{db.Role || "—"}</span>
                </td>
                <td>
                  <span className={`text-[10px] uppercase tracking-widest font-bold ${
                    ["online", "replicating"].some(s => (db.State || "").includes(s)) ? "status-success" : "status-warning"
                  }`}>{db.State || "—"}</span>
                </td>
                <td className="text-right">{db["Memory (MBs)"] || "—"}</td>
                <td className="text-right">{formatNumber(db.Commits)}</td>
                <td className="text-[11px]">
                  <ExpandableCell value={db.Position} label="Position" className="max-w-[140px]" />
                </td>
                <td className="text-right">{db.AsyncSlaves || "—"}</td>
                <td className="text-right">{db.SyncSlaves || "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function formatBytes(bytes) {
  const n = Number(bytes);
  if (!Number.isFinite(n) || n < 0) return "—";
  if (n === 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = n;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value.toFixed(unit >= 3 ? 2 : 1)} ${units[unit]}`;
}

function overheadChildLabel(key) {
  const labels = {
    transaction_logs: "Transaction Logs",
    logs: "Logs (deprecated)",
    snapshots: "Snapshots",
    tracelogs: "Tracelogs",
    plancache: "Plancache",
    auditlogs: "Audit logs",
    spill: "Spill",
    cores: "Cores",
    referenced_non_table: "Referenced non-table",
    unreferenced_blobs: "Unattributed on-disk blobs (Sniffer)",
    other_overhead: "Other overhead",
  };
  return labels[key] || key;
}

const OVERHEAD_DESCRIPTIONS = {
  other_overhead: "Any remaining used disk space on the mount not captured by the explicit categories above (such as filesystem metadata, OS temp files, or binaries).",
  unreferenced_blobs: "Columnstore blob files present on disk that are no longer referenced by active table metadata (e.g. awaiting background garbage collection or blob reclamation).",
  transaction_logs: "Write-ahead transaction log segments (*.clg files) required for ACID transaction durability and replication across partition replicas.",
  snapshots: "Periodic point-in-time partition snapshots written to disk to allow transaction logs to be safely truncated and accelerate node restart recovery.",
  tracelogs: "SingleStore engine diagnostic logs (memsql.log and rotated logs in tracelogsdir) recording operational events, queries, and errors.",
  plancache: "Disk-cached compiled query execution plans and generated code libraries stored in plancachedir.",
  auditlogs: "Security and query audit log files stored on disk when audit logging is enabled.",
  spill: "Temporary disk spill files generated when memory-intensive queries (large hash joins, aggregations, or sorts) exceed available memory limits.",
  cores: "Core dump files generated if an engine process terminated unexpectedly.",
  referenced_non_table: "Total disk space consumed by non-table engine files referenced by active database partitions.",
  logs: "Write-ahead transaction log segments (*.clg files).",
};

function DiskUsageView({ dbDisk, derived, clusterOverhead = {}, blobsDelta = {}, diskIntelligence = {} }) {
  const [expandedOverheadRow, setExpandedOverheadRow] = useState(null);
  if (!dbDisk.length && !clusterOverhead?.total_bytes) return <EmptyState text="No disk usage data" />;
  const sorted = [...dbDisk].sort((a, b) => diskGb(b) - diskGb(a));
  const dbTotalGb = sorted.reduce((sum, d) => sum + diskGb(d), 0);
  const overheadGb = (clusterOverhead.total_bytes || 0) / (1024 ** 3);
  // Prefer a single mount-used denominator so DB rows and overhead children sum coherently.
  const usedGb = clusterOverhead.used_disk_bytes
    ? clusterOverhead.used_disk_bytes / (1024 ** 3)
    : Math.max(dbTotalGb + overheadGb, 0.001);
  const totalGb = Math.max(usedGb, 0.001);
  const overheadChildren = clusterOverhead.children || {};
  const childPct = (child) => {
    if (clusterOverhead.used_disk_bytes && child?.bytes != null) {
      return (child.bytes / clusterOverhead.used_disk_bytes) * 100;
    }
    return child?.pct_of_used_disk || 0;
  };
  const childOrder = [
    "transaction_logs", "snapshots", "tracelogs", "plancache", "auditlogs", "spill",
    "cores", "unreferenced_blobs", "other_overhead",
  ];
  const treemapItems = [
    ...sorted.map((db) => ({
      key: diskDbName(db),
      label: diskDbName(db),
      gb: diskGb(db),
      kind: "database",
    })),
  ];
  if (overheadGb > 0) {
    treemapItems.push({
      key: "CLUSTER OVERHEAD",
      label: "CLUSTER OVERHEAD",
      gb: overheadGb,
      kind: "overhead",
      children: childOrder
        .filter((k) => overheadChildren[k]?.bytes > 0)
        .map((k) => ({
          key: k,
          label: overheadChildLabel(k),
          gb: (overheadChildren[k].bytes || 0) / (1024 ** 3),
          pct: childPct(overheadChildren[k]),
        })),
    });
  }

  const isEstimate = diskIntelligence.summary?.is_estimate || false;
  const incompleteNodes = diskIntelligence.summary?.incomplete_nodes || [];
  const haAdjusted = diskIntelligence.summary?.ha_adjusted || false;

  return (
    <div className="space-y-4">
      <div className="border" style={{ borderColor: "var(--ss-divider)", background: "var(--ss-white)" }}>
        <div className="border-b px-4 py-3" style={{ borderColor: "var(--ss-divider)" }}>
          <h3 className="text-sm font-bold tracking-tight" style={{ fontFamily: "Chivo, sans-serif" }}>
            Database Disk Usage Treemap
          </h3>
          <p className="text-xs mt-0.5" style={{ color: "var(--ss-mid-gray)" }}>
            Used: {totalGb.toFixed(1)} GB — {sorted.length} databases
            {overheadGb > 0 ? `, CLUSTER OVERHEAD ${overheadGb.toFixed(1)} GB` : ""}.
          </p>
          {derived && (
            <p className="text-[10px] mt-1 status-warning">
              Estimated from table statistics (databaseDiskUsage.json is not present in this Cluster Report).
            </p>
          )}
          {blobsDelta.status === "skipped" && blobsDelta.skip_reason && (
            <p className="text-[10px] mt-1 status-warning">{blobsDelta.skip_reason}</p>
          )}
          {isEstimate && incompleteNodes.length > 0 && (
            <p className="text-[10px] mt-1 status-warning">
              Disk usage data is an estimate due to incomplete data from nodes: {incompleteNodes.join(", ")}.
            </p>
          )}
          {isEstimate && haAdjusted && incompleteNodes.length === 0 && (
            <p className="text-[10px] mt-1 status-warning">
              Disk usage is HA-adjusted (blob accounting multiplied by redundancy factor) and treated as an estimate.
            </p>
          )}
        </div>
        <div className="p-4">
          <div className="flex flex-wrap gap-1" data-testid="disk-treemap">
            {treemapItems.map((item, i) => {
              const pct = totalGb > 0 ? (item.gb / totalGb) * 100 : 0;
              const minWidth = Math.max(pct * 3, 60);
              const isOverhead = item.kind === "overhead";
              return (
                <div key={item.key}
                  className="border p-2 flex flex-col justify-between"
                  style={{
                    borderColor: isOverhead ? "#FF9800" : "var(--ss-divider)",
                    background: isOverhead ? "rgba(255,152,0,0.08)" : (i === 0 ? "rgba(0,47,167,0.05)" : "var(--ss-light-gray)"),
                    minWidth: `${minWidth}px`,
                    flex: `${Math.max(pct, 5)} 1 0`,
                    minHeight: `${Math.max(80, pct * 2)}px`,
                    cursor: isOverhead ? "pointer" : "default",
                  }}
                  onClick={() => isOverhead && setExpandedOverheadRow((prev) => (prev === "parent" ? null : "parent"))}
                  title={isOverhead ? `${item.label}: ${item.gb.toFixed(2)} GB (${pct.toFixed(1)}%) — click to view overhead details` : `${item.label}: ${item.gb.toFixed(2)} GB (${pct.toFixed(1)}%)`}
                  data-testid={isOverhead ? "treemap-cluster-overhead" : undefined}
                >
                  <span className="text-[10px] font-mono font-bold break-all" title={item.label}>{item.label}</span>
                  <span className="text-[10px] font-mono" style={{ color: "#525252" }}>{item.gb.toFixed(1)} GB</span>
                  {isOverhead && item.children?.length > 0 && (
                    <div className="mt-1 space-y-0.5" data-testid="treemap-overhead-children">
                      {item.children.map((child) => (
                        <div
                          key={child.key}
                          className="text-[9px] font-mono break-words hover:text-amber-800 transition-colors"
                          title={`${child.label}: ${child.gb.toFixed(2)} GB — click to inspect`}
                          onClick={(e) => {
                            e.stopPropagation();
                            setExpandedOverheadRow(child.key);
                          }}
                        >
                          {child.label}: {child.gb.toFixed(1)} GB
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
        <div className="border-t" style={{ borderColor: "var(--ss-divider)" }}>
          <table className="w-full dense-table" data-testid="disk-usage-table">
            <thead>
              <tr>
                <th className="text-left">Bucket</th>
                <th className="text-right">Size (GB)</th>
                <th className="text-right">% used disk</th>
                <th className="text-left" style={{ width: "30%" }}>Proportion</th>
              </tr>
            </thead>
            <tbody>
              {sorted.map((db, i) => {
                const gb = diskGb(db);
                const pctDisk = totalGb > 0 ? (gb / totalGb) * 100 : 0;
                return (
                  <tr key={`db-${i}`}>
                    <td className="font-medium" style={{ fontFamily: "IBM Plex Sans, sans-serif" }}>{diskDbName(db)}</td>
                    <td className="text-right font-bold">{gb.toFixed(2)}</td>
                    <td className="text-right">{pctDisk.toFixed(1)}%</td>
                    <td>
                      <div className="progress-bar">
                        <div className="progress-fill" style={{ width: `${pctDisk}%`, background: "var(--ss-purple)" }} />
                      </div>
                    </td>
                  </tr>
                );
              })}
              {overheadGb > 0 && (
                <>
                  <tr
                    data-testid="overhead-parent-row"
                    onClick={() => setExpandedOverheadRow((prev) => (prev === "parent" ? null : "parent"))}
                    className="cursor-pointer hover:bg-amber-50/50 dark:hover:bg-amber-950/20 select-none transition-colors"
                    title="Click to expand details on Cluster Overhead"
                  >
                    <td className="font-bold flex items-center gap-1.5 py-2">
                      {expandedOverheadRow === "parent" ? (
                        <ChevronDown className="w-3.5 h-3.5 text-amber-600 shrink-0" />
                      ) : (
                        <ChevronRight className="w-3.5 h-3.5 text-amber-600 shrink-0" />
                      )}
                      <span>CLUSTER OVERHEAD</span>
                      <span className="text-[10px] font-normal text-muted-foreground ml-1">
                        (click to {expandedOverheadRow === "parent" ? "hide" : "show details"})
                      </span>
                    </td>
                    <td className="text-right font-bold">{overheadGb.toFixed(2)}</td>
                    <td className="text-right">{((overheadGb / totalGb) * 100).toFixed(1)}%</td>
                    <td>
                      <div className="progress-bar">
                        <div className="progress-fill" style={{ width: `${(overheadGb / totalGb) * 100}%`, background: "#FF9800" }} />
                      </div>
                    </td>
                  </tr>
                  {expandedOverheadRow === "parent" && (
                    <tr className="bg-amber-50/60 dark:bg-amber-950/25 border-b border-amber-200/50 dark:border-amber-900/40" data-testid="overhead-parent-detail">
                      <td colSpan={4} className="p-3 pl-8 text-xs">
                        <div className="flex items-start gap-2">
                          <Info className="w-4 h-4 text-amber-600 mt-0.5 shrink-0" />
                          <div>
                            <p className="font-semibold text-amber-900 dark:text-amber-200">What is Cluster Overhead?</p>
                            <p className="text-zinc-600 dark:text-zinc-400 mt-1 leading-relaxed">
                              Cluster Overhead represents non-table disk space consumed on cluster data mounts:
                              {" "}<strong>{overheadGb.toFixed(1)} GB</strong> ({((overheadGb / totalGb) * 100).toFixed(1)}% of total {totalGb.toFixed(1)} GB mount space used).
                              It is calculated as <em>Total Used Mount Space minus Attributed Table Data</em>, and accounts for transaction logs, snapshots, tracelogs, plancache, spill files, and uncaptured filesystem/OS metadata. Click any category below for details.
                            </p>
                          </div>
                        </div>
                      </td>
                    </tr>
                  )}
                  {childOrder.filter((k) => overheadChildren[k]?.bytes > 0).map((k) => {
                    const child = overheadChildren[k];
                    const gb = (child.bytes || 0) / (1024 ** 3);
                    const pct = childPct(child);
                    const isExpanded = expandedOverheadRow === k;
                    const desc = OVERHEAD_DESCRIPTIONS[k] || "Internal SingleStore engine non-table disk usage.";
                    return (
                      <Fragment key={`oh-${k}`}>
                        <tr
                          data-testid={`overhead-child-${k}`}
                          onClick={() => setExpandedOverheadRow((prev) => (prev === k ? null : k))}
                          className="cursor-pointer hover:bg-zinc-50 dark:hover:bg-zinc-800/40 select-none transition-colors"
                          title={`Click to expand details for ${overheadChildLabel(k)}`}
                        >
                          <td className="pl-6 text-[11px] flex items-center gap-1.5 py-1.5">
                            {isExpanded ? (
                              <ChevronDown className="w-3 h-3 text-muted-foreground shrink-0" />
                            ) : (
                              <ChevronRight className="w-3 h-3 text-muted-foreground shrink-0" />
                            )}
                            <span className="font-medium">{overheadChildLabel(k)}</span>
                          </td>
                          <td className="text-right font-mono text-[11px]">{gb.toFixed(2)}</td>
                          <td className="text-right font-mono text-[11px]">{pct.toFixed(1)}%</td>
                          <td />
                        </tr>
                        {isExpanded && (
                          <tr className="bg-amber-50/40 dark:bg-amber-950/20 border-b border-amber-200/40 dark:border-amber-900/30" data-testid={`overhead-detail-${k}`}>
                            <td colSpan={4} className="p-2.5 pl-10 text-xs">
                              <div className="flex items-start gap-2">
                                <Info className="w-3.5 h-3.5 text-amber-600 mt-0.5 shrink-0" />
                                <div>
                                  <p className="font-semibold text-amber-900 dark:text-amber-200 text-[11px]">
                                    {overheadChildLabel(k)}
                                  </p>
                                  <p className="text-zinc-600 dark:text-zinc-400 mt-0.5 text-[11px] leading-relaxed">
                                    {desc}
                                  </p>
                                </div>
                              </div>
                            </td>
                          </tr>
                        )}
                      </Fragment>
                    );
                  })}
                </>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {blobsDelta.status === "ok" && blobsDelta.per_node?.length > 0 && (
        <div className="border" style={{ borderColor: "var(--ss-divider)", background: "var(--ss-white)" }}>
          <div className="border-b px-4 py-3" style={{ borderColor: "var(--ss-divider)" }}>
            <h3 className="text-sm font-bold tracking-tight" style={{ fontFamily: "Chivo, sans-serif" }}>
              Blobs vs referenced columnstore (per node)
            </h3>
            {blobsDelta.ha_assumption && (
              <p className="text-[10px] mt-1" style={{ color: "var(--ss-mid-gray)" }}>{blobsDelta.ha_assumption}</p>
            )}
          </div>
          <div className="overflow-x-auto">
            <table className="w-full dense-table" data-testid="blobs-delta-table">
              <thead>
                <tr>
                  <th className="text-left">Node</th>
                  <th className="text-right">On-disk blobs</th>
                  <th className="text-right">Referenced (adj.)</th>
                  <th className="text-right">Delta</th>
                  <th className="text-right">Delta %</th>
                </tr>
              </thead>
              <tbody>
                {blobsDelta.per_node.map((row) => (
                  <tr key={row.node}>
                    <td>{row.node}{row.status === "incomplete" ? " (incomplete)" : ""}</td>
                    <td className="text-right">{row.on_disk_blobs_bytes != null ? formatBytes(row.on_disk_blobs_bytes) : "—"}</td>
                    <td className="text-right">{row.referenced_adjusted_bytes != null ? formatBytes(row.referenced_adjusted_bytes) : "—"}</td>
                    <td className="text-right">{row.delta_bytes != null ? formatBytes(row.delta_bytes) : "—"}</td>
                    <td className="text-right">{row.delta_pct != null ? `${row.delta_pct}%` : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}

export function PartitionsView({ partitions }) {
  const dbNames = Object.keys(partitions);
  const [selectedDb, setSelectedDb] = useState(dbNames[0] || "");
  const db = dbNames.includes(selectedDb) ? selectedDb : dbNames[0];
  const dbData = (db && partitions[db]) || {};
  const parts = asRowList(dbData.partitions);
  const pager = usePagination(parts, { initialPageSize: 100, resetKey: db });
  if (!dbNames.length) return <EmptyState text="No partition data" />;

  const expected = dbData.count ?? parts.length;
  const incomplete = !!dbData.truncated || expected > parts.length;
  const nodes = new Map();
  const column = (row, name) => Object.entries(row).find(([key]) => key.toLowerCase() === name.toLowerCase())?.[1];
  parts.forEach(p => {
    const host = String(column(p, "Host") ?? "?");
    const port = column(p, "Port");
    const key = JSON.stringify([host, String(port ?? "")]);
    if (!nodes.has(key)) nodes.set(key, { host, port, master: 0, replica: 0, other: 0, total: 0 });
    const counts = nodes.get(key);
    counts.total++;
    const role = String(column(p, "Role") ?? "").toLowerCase();
    if (["master", "primary", "0"].includes(role)) counts.master++;
    else if (["slave", "replica", "secondary", "1"].includes(role) || /slave|replica/.test(role)) counts.replica++;
    else counts.other++;
  });
  const nodeCounts = Array.from(nodes.values());
  const columns = Array.from(new Set(parts.flatMap(row => Object.keys(row))));
  const label = ({ host, port }) => port == null || port === "" ? host : `${host.includes(":") ? `[${host}]` : host}:${port}`;
  const avgPerNode = parts.length / Math.max(nodeCounts.length, 1);
  const skewed = incomplete ? [] : nodeCounts.filter(c => c.total > avgPerNode * 2);

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2 flex-wrap">
        {dbNames.map(name => (
          <button key={name} onClick={() => setSelectedDb(name)}
            className={`text-[10px] uppercase tracking-widest font-bold px-2 py-1 border ${
              db === name ? "bg-[#820DDF] text-white border-[#820DDF]" : "bg-white border-zinc-200"
            }`}>{name} ({partitions[name]?.count ?? asRowList(partitions[name]?.partitions).length})</button>
        ))}
      </div>
      {incomplete && (
        <p role="status" className="text-sm text-amber-700" data-testid="partition-sample-notice">
          This older report retained {parts.length.toLocaleString()} of {expected.toLocaleString()} partition records.
          Re-import the original Cluster Report to restore every record. Counts below cover the retained records only.
        </p>
      )}
      {skewed.length > 0 && (
        <p className="text-xs status-warning">
          Uneven partition copy counts (Sniffer heuristic, above 2× the average per node): {skewed.map(label).join(", ")}
        </p>
      )}
      <div className="border" style={{ borderColor: "var(--ss-divider)", background: "var(--ss-white)" }}>
        <div className="border-b px-4 py-3" style={{ borderColor: "var(--ss-divider)" }}>
          <h3 className="text-sm font-bold tracking-tight" style={{ fontFamily: "Chivo, sans-serif" }}>
            Partition Distribution: {db}
          </h3>
          <p className="text-xs mt-0.5" style={{ color: "var(--ss-mid-gray)" }} data-testid="partition-distribution-total">
            {parts.length.toLocaleString()} partition copies across {nodeCounts.length} nodes
          </p>
        </div>
        <div className="p-4 grid grid-cols-2 md:grid-cols-4 gap-3">
          {nodeCounts.sort((a, b) => b.total - a.total).map(counts => (
            <div key={JSON.stringify([counts.host, counts.port])} className="border p-3" data-testid="partition-node">
              <p className="text-[10px] font-mono break-all">{label(counts)}</p>
              <p className="text-lg font-mono font-bold mt-1">{counts.total.toLocaleString()}</p>
              <div className="flex gap-2 mt-1 text-[10px] flex-wrap">
                <span>Primary: {counts.master.toLocaleString()}</span>
                <span>Replica: {counts.replica.toLocaleString()}</span>
                {counts.other > 0 && <span>Other: {counts.other.toLocaleString()}</span>}
              </div>
            </div>
          ))}
        </div>
      </div>
      <div className="border" style={{ borderColor: "var(--ss-divider)" }}>
        <DataPagination
          page={pager.page}
          pageSize={pager.pageSize}
          total={pager.total}
          onPageChange={pager.setPage}
          onPageSizeChange={pager.setPageSize}
          itemLabel="partition records"
          label="Partition records pagination"
          testIdPrefix="partition-records"
          className="border-t-0 border-b"
        />
        <div className="overflow-auto max-h-[500px]">
          <table className="w-full dense-table" data-testid="partition-records">
            <thead><tr>{columns.map(col => <th key={col} className="text-left">{col}</th>)}</tr></thead>
            <tbody>{pager.pageItems.map((row, index) => (
              <tr key={pager.startIndex + index}>{columns.map(col => (
                <td key={col} className="whitespace-pre-wrap break-words">{row[col] == null ? "—" : typeof row[col] === "object" ? JSON.stringify(row[col]) : String(row[col])}</td>
              ))}</tr>
            ))}</tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

function TablesView({ storage, tableStorage }) {
  const [storageFilter, setStorageFilter] = useState("all");
  const inventory = tableStorage?.tables || [];
  const summary = tableStorage?.summary || {};
  const filteredInventory = useMemo(
    () => (storageFilter === "all" ? inventory : inventory.filter((table) => table.storage_type === storageFilter)),
    [inventory, storageFilter],
  );
  const cols = useMemo(() => {
    const keys = [];
    const seen = new Set();
    for (const row of storage) {
      if (!row || typeof row !== "object") continue;
      for (const key of Object.keys(row)) {
        if (!seen.has(key)) {
          seen.add(key);
          keys.push(key);
        }
      }
    }
    return keys;
  }, [storage]);
  const inventoryPager = usePagination(filteredInventory, { initialPageSize: 100, resetKey: storageFilter });
  const statsPager = usePagination(storage, { initialPageSize: 100 });
  if (!storage.length && !inventory.length) {
    return <EmptyState text="No information_schema.TABLES storage metadata available" />;
  }
  return (
    <div className="space-y-4">
      {inventory.length > 0 && (
        <div className="border" style={{ borderColor: "var(--ss-divider)", background: "var(--ss-white)" }} data-testid="table-storage-inventory">
          <div className="border-b px-4 py-3" style={{ borderColor: "var(--ss-divider)" }}>
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-sm font-bold tracking-tight" style={{ fontFamily: "Chivo, sans-serif" }}>
                Table storage types
              </h3>
              <InfoHint
                label="table storage types"
                content="Classified directly from information_schema.TABLES.STORAGE_TYPE. SingleStore reports COLUMNSTORE for columnstore tables and INMEMORY_ROWSTORE for rowstore tables; unknown values are not inferred."
              />
            </div>
            <p className="text-xs mt-1" style={{ color: "var(--ss-mid-gray)" }}>
              Columnstore is also known as Universal Storage. Rowstore tables are in-memory.
            </p>
          </div>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-px bg-border" data-testid="table-storage-summary">
            {[
              ["All", summary.total_tables || 0, "all"],
              ["Columnstore", summary.columnstore_tables || 0, "columnstore"],
              ["Rowstore", summary.rowstore_tables || 0, "rowstore"],
              ["Unknown", summary.unknown_tables || 0, "unknown"],
            ].map(([label, count, key]) => (
              <button
                type="button"
                key={key}
                onClick={() => setStorageFilter(key)}
                className={`p-3 text-left bg-white hover:bg-zinc-50 ${storageFilter === key ? "ring-2 ring-inset ring-[#820DDF]" : ""}`}
                data-testid={`table-storage-filter-${key}`}
              >
                <div className="text-xl font-bold">{count}</div>
                <div className="text-[10px] uppercase tracking-wider text-muted-foreground">{label}</div>
              </button>
            ))}
          </div>
          <div className="overflow-x-auto max-h-[500px] overflow-y-auto">
            <table className="w-full dense-table" data-testid="table-storage-table">
              <thead className="sticky top-0">
                <tr>
                  <th className="text-left">Database</th>
                  <th className="text-left">Table</th>
                  <th className="text-left">Storage type</th>
                  <th className="text-left">Distribution</th>
                  <th className="text-right">Rows</th>
                  <th className="text-left">Row format</th>
                </tr>
              </thead>
              <tbody>
                {inventoryPager.pageItems.map((table, i) => (
                  <tr key={`${table.database}.${table.table}.${table.table_type || "unknown"}.${inventoryPager.startIndex + i}`}>
                    <td>{table.database}</td>
                    <td>{table.table}</td>
                    <td>
                      <span className={`inline-flex px-2 py-0.5 text-[10px] font-bold uppercase rounded ${
                        table.storage_type === "columnstore" ? "bg-purple-100 text-purple-800"
                          : table.storage_type === "rowstore" ? "bg-blue-100 text-blue-800"
                          : "bg-zinc-100 text-zinc-700"
                      }`}>
                        {table.storage_type}
                      </span>
                    </td>
                    <td>{table.distributed == null ? "—" : table.distributed ? "Sharded" : "Reference/local"}</td>
                    <td className="text-right tabular-nums">{table.row_count == null ? "—" : formatNumber(table.row_count)}</td>
                    <td>{table.row_format || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <DataPagination
            page={inventoryPager.page}
            pageSize={inventoryPager.pageSize}
            total={inventoryPager.total}
            onPageChange={inventoryPager.setPage}
            onPageSizeChange={inventoryPager.setPageSize}
            itemLabel="matching tables"
            label="Table storage types pagination"
            testIdPrefix="table-storage"
          />
        </div>
      )}
      {storage.length > 0 && <div className="border" style={{ borderColor: "var(--ss-divider)", background: "var(--ss-white)" }}>
        <div className="border-b px-4 py-3" style={{ borderColor: "var(--ss-divider)" }}>
        <h3 className="text-sm font-bold tracking-tight" style={{ fontFamily: "Chivo, sans-serif" }}>
          Table Statistics ({storage.length})
        </h3>
        <p className="text-xs mt-0.5" style={{ color: "var(--ss-mid-gray)" }}>
          Oversized rowstore tables may indicate missing columnstore conversion. Large index sizes suggest over-indexing. Tap any cell to view the full value.
        </p>
        </div>
      <div className="overflow-x-auto max-h-[500px] overflow-y-auto">
        <table className="w-full dense-table" data-testid="storage-table">
          <thead className="sticky top-0">
            <tr>{cols.map(col => <th key={col} className="text-left whitespace-nowrap">{col}</th>)}</tr>
          </thead>
          <tbody>
            {statsPager.pageItems.map((row, i) => (
              <tr key={statsPager.startIndex + i}>
                {cols.map(c => (
                  <td key={c} className="text-[11px]">
                    <ExpandableCell value={row?.[c]} label={c} />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
        <DataPagination
          page={statsPager.page}
          pageSize={statsPager.pageSize}
          total={statsPager.total}
          onPageChange={statsPager.setPage}
          onPageSizeChange={statsPager.setPageSize}
          itemLabel="tables"
          label="Table statistics pagination"
          testIdPrefix="storage-table"
        />
      </div>}
    </div>
  );
}

function EmptyState({ text }) {
  return (
    <div className="text-center py-12 border" style={{ borderColor: "var(--ss-divider)", background: "var(--ss-white)" }}>
      <Database size={32} className="mx-auto mb-2" style={{ color: "var(--ss-mid-gray)" }} />
      <p className="text-sm" style={{ color: "var(--ss-mid-gray)" }}>{text}</p>
    </div>
  );
}
