import { useState, useEffect, useMemo } from "react";
import { Loader2 } from "lucide-react";
import { getReportQueries } from "@/lib/api";
import { asRowList } from "@/lib/utils";
import DataPagination from "@/components/DataPagination";
import ExpandableText from "@/components/ExpandableText";
import { usePagination } from "@/hooks/usePagination";
import InfoHint from "./InfoHint";
import QueryTracerPanel from "./QueryTracerPanel";
import QueryTracePicker from "./QueryTracePicker";

export default function WorkloadQueries({ reportId, initialTraceId = null }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [tab, setTab] = useState("queries");
  const [traceSelector, setTraceSelector] = useState(null);

  const openTrace = (selector) => setTraceSelector(selector);
  const openTraceById = (traceId) => setTraceSelector({ trace_id: traceId });
  const closeTrace = () => setTraceSelector(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setData(null);
    getReportQueries(reportId)
      .then((res) => {
        if (!cancelled) {
          setData(res.data);
          setLoading(false);
        }
      })
      .catch(() => {
        if (!cancelled) setLoading(false);
      });
    return () => { cancelled = true; };
  }, [reportId]);

  useEffect(() => {
    if (initialTraceId) {
      setTraceSelector({ trace_id: initialTraceId });
      setTab("queries");
    } else {
      setTraceSelector(null);
    }
  }, [initialTraceId, reportId]);

  if (loading) {
    return (
      <div className="animate-fade-in space-y-4">
        {traceSelector && (
          <QueryTracerPanel reportId={reportId} selector={traceSelector} onClose={closeTrace} />
        )}
        <div className="flex justify-center py-12">
          <Loader2 className="animate-spin" style={{ color: "var(--ss-purple)" }} />
        </div>
      </div>
    );
  }
  if (!data) return <p className="text-sm p-4" style={{ color: "var(--ss-mid-gray)" }}>No data available</p>;

  const queries = asRowList(data.queries);
  const wm = asRowList(data.workload_management);
  const blocked = asRowList(data.cluster_overview?.blocked_queries);
  const processlist = asRowList(data.cluster_overview?.processlist);
  const resourcePools = asRowList(data.resource_pools);
  const allocMemory = data.alloc_memory || { per_node: [], totals: [] };
  const queryAnalysis = data.query_analysis || { summary: {}, long_running: [], runaway_patterns: [], lock_holders: [] };
  const qaSummary = queryAnalysis.summary || {};
  const longRunningCount = qaSummary.long_running_count ?? queryAnalysis.long_running?.length ?? 0;
  const runawayCount = qaSummary.runaway_pattern_count ?? queryAnalysis.runaway_patterns?.length ?? 0;
  const lockHolderCount = qaSummary.lock_holder_count ?? queryAnalysis.lock_holders?.length ?? 0;

  return (
    <div className="animate-fade-in space-y-4">
      {traceSelector && (
        <QueryTracerPanel reportId={reportId} selector={traceSelector} onClose={closeTrace} />
      )}
      <QueryTracePicker reportId={reportId} onSelectTrace={openTraceById} />
      <div className="flex flex-col sm:flex-row sm:items-center gap-3 sm:gap-4">
        <div className="flex items-center gap-1">
          <h2 className="text-lg font-bold tracking-tight" style={{ fontFamily: "Chivo, sans-serif" }}>
            Workload & Queries
          </h2>
          <InfoHint label="workload and queries" content="Query activity, resource use, blocking, processlist, resource pool, and Workload Management data captured in the Cluster Report snapshot." />
        </div>
        <div className="sm:ml-auto w-full sm:w-auto overflow-x-auto">
        <div className="flex gap-0 border min-w-max" style={{ borderColor: "var(--ss-divider)" }}>
          {[
            { id: "queries", label: `Queries (${queries.length})` },
            { id: "patterns", label: `Patterns (${longRunningCount + runawayCount + lockHolderCount})` },
            { id: "alloc", label: `Alloc (${allocMemory.per_node?.length || 0})` },
            { id: "processlist", label: `Processlist (${processlist.length})` },
            { id: "blocked", label: `Blocked (${blocked.length})` },
            { id: "pools", label: `Pools (${resourcePools.length})` },
            { id: "workload", label: `WLM (${wm.length})` },
          ].map(t => (
            <button
              key={t.id}
              onClick={() => setTab(t.id)}
              className={`text-[10px] uppercase tracking-widest font-bold px-3 py-1.5 border-r last:border-r-0 ${
                tab === t.id ? "bg-[#820DDF] text-white" : "bg-white text-zinc-500 hover:bg-zinc-50"
              }`}
              style={{ borderColor: "var(--ss-divider)" }}
              data-testid={`queries-tab-${t.id}`}
            >
              {t.label}
            </button>
          ))}
        </div>
        </div>
      </div>

      {tab === "queries" && <QueriesTable queries={queries} onTrace={openTrace} />}
      {tab === "patterns" && <QueryPatternsPanel analysis={queryAnalysis} onTrace={openTrace} />}
      {tab === "alloc" && <AllocMemoryView allocMemory={allocMemory} />}
      {tab === "processlist" && <GenericTable rows={processlist} onTrace={openTrace} testIdPrefix="processlist-table" />}
      {tab === "blocked" && <GenericTable rows={blocked} emptyMsg="No blocked queries — no lock contention detected" onTrace={openTrace} testIdPrefix="blocked-table" />}
      {tab === "pools" && <ResourcePoolsView pools={resourcePools} />}
      {tab === "workload" && <WLMTable rows={wm} />}
    </div>
  );
}

function formatBytes(bytes) {
  const value = Number(bytes) || 0;
  if (value >= 1024 ** 3) return `${(value / (1024 ** 3)).toFixed(2)} GB`;
  if (value >= 1024 ** 2) return `${(value / (1024 ** 2)).toFixed(2)} MB`;
  if (value >= 1024) return `${(value / 1024).toFixed(2)} KB`;
  return `${value} B`;
}

function AllocMemoryView({ allocMemory }) {
  const perNode = allocMemory?.per_node || [];
  const totals = allocMemory?.totals || [];
  const totalsPager = usePagination(totals, { initialPageSize: 8 });

  if (perNode.length === 0 && totals.length === 0) {
    return (
      <div className="border p-8 text-center" style={{ borderColor: "var(--ss-divider)", background: "var(--ss-white)" }}>
        <p className="text-sm" style={{ color: "var(--ss-mid-gray)" }}>No Alloc_* memory metrics were found in this report</p>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="border" style={{ borderColor: "var(--ss-divider)", background: "var(--ss-white)" }}>
        <div className="border-b px-4 py-3" style={{ borderColor: "var(--ss-divider)" }}>
          <h3 className="text-sm font-bold tracking-tight" style={{ fontFamily: "Chivo, sans-serif" }}>
            Allocation Memory Breakdown
          </h3>
          <p className="text-xs mt-0.5" style={{ color: "var(--ss-mid-gray)" }}>
            These Alloc_* counters show where engine memory is being consumed. Large image/code allocation buckets often point to compile pressure or code-cache growth.
          </p>
        </div>
        <div className="p-4 grid grid-cols-1 xl:grid-cols-2 gap-4">
          <div className="min-w-0">
            <p className="text-[10px] uppercase tracking-widest font-bold mb-2" style={{ color: "var(--ss-mid-gray)" }}>
              Cluster Totals
            </p>
            <div className="space-y-2">
              {totalsPager.pageItems.map((item) => (
                <div key={item.metric} className="flex items-center justify-between gap-3 border px-3 py-2" style={{ borderColor: "var(--ss-divider)" }}>
                  <span className="text-[11px] font-mono break-all min-w-0">{item.metric}</span>
                  <span className="text-[11px] font-mono font-bold shrink-0">{formatBytes(item.value)}</span>
                </div>
              ))}
            </div>
            {totals.length > 0 && (
              <DataPagination
                page={totalsPager.page}
                pageSize={totalsPager.pageSize}
                total={totalsPager.total}
                onPageChange={totalsPager.setPage}
                onPageSizeChange={totalsPager.setPageSize}
                pageSizeOptions={[8, 25, 50, 100]}
                itemLabel="metrics"
                label="Alloc cluster totals pagination"
                testIdPrefix="alloc-totals"
              />
            )}
          </div>
          <div className="min-w-0">
            <p className="text-[10px] uppercase tracking-widest font-bold mb-2" style={{ color: "var(--ss-mid-gray)" }}>
              Per Node
            </p>
            <div className="space-y-3">
              {perNode.map((node) => (
                <div key={node.hostname} className="border p-3" style={{ borderColor: "var(--ss-divider)" }}>
                  <div className="flex items-center justify-between mb-2">
                    <div>
                      <div className="text-xs font-mono font-bold">{node.hostname}</div>
                      <div className="text-[10px] uppercase tracking-widest" style={{ color: "var(--ss-mid-gray)" }}>{node.role}</div>
                    </div>
                    <div className="text-right">
                      <div className="text-[10px]" style={{ color: "var(--ss-mid-gray)" }}>Total Alloc</div>
                      <div className="text-xs font-mono font-bold">{formatBytes(node.total_bytes)}</div>
                    </div>
                  </div>
                  <div className="space-y-1">
                    {(node.top_metrics || []).map((metric) => (
                      <div key={`${node.hostname}-${metric.metric}`} className="flex items-center justify-between text-[10px] font-mono">
                        <span className="break-all pr-3 min-w-0" title={metric.metric}>{metric.metric}</span>
                        <span className="font-bold shrink-0">{formatBytes(metric.value)}</span>
                      </div>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

function QueriesTable({ queries, onTrace }) {
  const pager = usePagination(queries, { initialPageSize: 50 });

  return (
    <div className="border" style={{ borderColor: "var(--ss-divider)", background: "var(--ss-white)" }}>
      <div className="overflow-x-auto max-h-[600px] overflow-y-auto">
        <table className="w-full dense-table" data-testid="queries-table">
          <thead className="sticky top-0">
            <tr>
              <th className="text-left w-12">#</th>
              <th className="text-left">Activity Name</th>
              <th className="text-left" style={{ minWidth: "400px" }}>Query Text</th>
              <th className="text-left">Warnings</th>
              {onTrace && <th className="text-left w-20">Trace</th>}
            </tr>
          </thead>
          <tbody>
            {pager.pageItems.map((q, i) => (
              <tr key={pager.startIndex + i}>
                <td className="text-zinc-400 align-top">{pager.startIndex + i + 1}</td>
                <td className="text-[11px] max-w-[240px] align-top">
                  <ExpandableText text={q.ACTIVITY_NAME} maxChars={60} label="activity name" />
                </td>
                <td className="text-[11px] align-top" style={{ color: "var(--ss-black)" }}>
                  <ExpandableText
                    text={q.QUERY_TEXT}
                    maxChars={120}
                    mono
                    label="query text"
                    testId={`query-text-${pager.startIndex + i}`}
                  />
                </td>
                <td className="text-[11px] align-top">
                  {q.PLAN_WARNINGS ? (
                    <ExpandableText text={q.PLAN_WARNINGS} maxChars={80} label="plan warnings" className="status-warning" />
                  ) : "—"}
                </td>
                {onTrace && (
                  <td>
                    <button
                      type="button"
                      className="text-[10px] uppercase font-bold px-2 py-1 border"
                      style={{ borderColor: "var(--ss-divider)", color: "#00d992" }}
                      onClick={() => onTrace({
                        activity_name: q.ACTIVITY_NAME,
                        query_text: q.QUERY_TEXT,
                      })}
                    >
                      Trace
                    </button>
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {queries.length > 0 && (
        <DataPagination
          page={pager.page}
          pageSize={pager.pageSize}
          total={pager.total}
          onPageChange={pager.setPage}
          onPageSizeChange={pager.setPageSize}
          itemLabel="queries"
          label="Queries pagination"
          testIdPrefix="queries"
        />
      )}
    </div>
  );
}

function cellText(value) {
  if (value == null || value === "") return "";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

function GenericTable({ rows, emptyMsg = "No data", onTrace, testIdPrefix = "generic-table" }) {
  const cols = useMemo(() => {
    const keys = [];
    const seen = new Set();
    for (const row of rows || []) {
      if (!row || typeof row !== "object") continue;
      for (const key of Object.keys(row)) {
        if (!seen.has(key)) {
          seen.add(key);
          keys.push(key);
        }
      }
    }
    return keys;
  }, [rows]);
  const pager = usePagination(rows, { initialPageSize: 50 });

  if (!rows || rows.length === 0) {
    return (
      <div className="border p-8 text-center" style={{ borderColor: "var(--ss-divider)", background: "var(--ss-white)" }}>
        <p className="text-sm" style={{ color: "var(--ss-mid-gray)" }}>{emptyMsg}</p>
      </div>
    );
  }
  const buildTraceSelector = (row) => {
    const pick = (...keys) => {
      for (const key of keys) {
        if (row[key] != null && row[key] !== "") return String(row[key]);
      }
      return undefined;
    };
    return {
      connection_id: pick("ID", "id", "CONNECTION_ID", "connection_id", "BLOCKED_QUERY_ID", "blocked_query_id"),
      query_text: pick("QUERY_TEXT", "query_text", "Info", "info", "BLOCKED_QUERY_TEXT", "blocked_query_text"),
      activity_name: pick("ACTIVITY_NAME", "activity_name"),
    };
  };

  return (
    <div className="border" style={{ borderColor: "var(--ss-divider)", background: "var(--ss-white)" }}>
      <div className="overflow-x-auto max-h-[500px] overflow-y-auto">
        <table className="w-full dense-table" data-testid={testIdPrefix}>
          <thead className="sticky top-0">
            <tr>
              {cols.map(c => <th key={c} className="text-left whitespace-nowrap">{c}</th>)}
              {onTrace && <th className="text-left w-20">Trace</th>}
            </tr>
          </thead>
          <tbody>
            {pager.pageItems.map((row, i) => (
              <tr key={pager.startIndex + i}>
                {cols.map(c => (
                  <td key={c} className="text-[11px] align-top min-w-[80px] max-w-[360px]">
                    <ExpandableText text={cellText(row?.[c])} maxChars={80} label={c} />
                  </td>
                ))}
                {onTrace && (
                  <td>
                    <button
                      type="button"
                      className="text-[10px] uppercase font-bold px-2 py-1 border"
                      style={{ borderColor: "var(--ss-divider)", color: "#00d992" }}
                      onClick={() => onTrace(buildTraceSelector(row))}
                    >
                      Trace
                    </button>
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <DataPagination
        page={pager.page}
        pageSize={pager.pageSize}
        total={pager.total}
        onPageChange={pager.setPage}
        onPageSizeChange={pager.setPageSize}
        itemLabel="rows"
        label={`${testIdPrefix} pagination`}
        testIdPrefix={testIdPrefix}
      />
    </div>
  );
}

function WLMTable({ rows }) {
  if (!rows || rows.length === 0) {
    return (
      <div className="border p-8 text-center" style={{ borderColor: "var(--ss-divider)", background: "var(--ss-white)" }}>
        <p className="text-sm" style={{ color: "var(--ss-mid-gray)" }}>No workload management data</p>
      </div>
    );
  }
  return (
    <div className="border" style={{ borderColor: "var(--ss-divider)", background: "var(--ss-white)" }}>
      <div className="overflow-x-auto">
        <table className="w-full dense-table" data-testid="wlm-table">
          <thead>
            <tr>
              <th className="text-left">Stat</th>
              <th className="text-left">Value</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row, i) => (
              <tr key={i}>
                <td className="font-medium" style={{ fontFamily: "IBM Plex Sans, sans-serif" }}>{row.Stat || "—"}</td>
                <td>{row.Value || "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function ResourcePoolsView({ pools }) {
  if (!pools || pools.length === 0) {
    return (
      <div className="border p-8 text-center" style={{ borderColor: "var(--ss-divider)", background: "var(--ss-white)" }}>
        <p className="text-sm" style={{ color: "var(--ss-mid-gray)" }}>No resource pool data</p>
      </div>
    );
  }
  return (
    <div className="space-y-4">
      <div className="border" style={{ borderColor: "var(--ss-divider)", background: "var(--ss-white)" }}>
        <div className="border-b px-4 py-3" style={{ borderColor: "var(--ss-divider)" }}>
          <h3 className="text-sm font-bold tracking-tight" style={{ fontFamily: "Chivo, sans-serif" }}>
            Resource Pools (SHOW RESOURCE POOLS)
          </h3>
          <p className="text-xs mt-0.5" style={{ color: "var(--ss-mid-gray)" }}>
            Workload management resource pools are SingleStore's primary mechanism for isolating mixed workloads.
          </p>
        </div>
        <div className="p-4 grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
          {pools.map((pool, i) => {
            const isDefault = (pool.Pool_Name || "").includes("default");
            const hasQueue = pool.Max_Queue_Depth && pool.Max_Queue_Depth !== "NULL" && pool.Max_Queue_Depth !== "0";
            return (
              <div key={i} className="border p-3" style={{ borderColor: "var(--ss-divider)" }} data-testid={`pool-${pool.Pool_Name}`}>
                <div className="flex items-center justify-between mb-2">
                  <span className="text-xs font-mono font-bold">{pool.Pool_Name}</span>
                  {isDefault && <span className="text-[9px] px-1 bg-zinc-100 text-zinc-500">DEFAULT</span>}
                </div>
                <div className="space-y-1 text-[10px] font-mono" style={{ color: "#525252" }}>
                  <div className="flex justify-between">
                    <span>Memory %</span>
                    <span className="font-bold">{pool.Memory_Percentage || "NULL"}</span>
                  </div>
                  <div className="flex justify-between">
                    <span>Max Concurrency</span>
                    <span className="font-bold">{pool.Max_Concurrency || "NULL"}</span>
                  </div>
                  <div className="flex justify-between">
                    <span>Queue Depth</span>
                    <span className={`font-bold ${hasQueue ? "status-warning" : ""}`}>{pool.Max_Queue_Depth || "NULL"}</span>
                  </div>
                  <div className="flex justify-between">
                    <span>Query Timeout</span>
                    <span className="font-bold">{pool.Query_Timeout || "NULL"}</span>
                  </div>
                  <div className="flex justify-between">
                    <span>Soft CPU %</span>
                    <span className="font-bold">{pool.Soft_CPU_Limit_Percentage || "NULL"}</span>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}

function PatternSection({ title, rows, count, renderRow, testIdPrefix }) {
  const pager = usePagination(rows, { initialPageSize: 25 });
  if (!(count > 0)) return null;
  return (
    <div className="surface-card p-4">
      <h3 className="text-sm font-semibold mb-3">{title}</h3>
      <div className="space-y-2">
        {pager.pageItems.map((row, i) => (
          <div key={pager.startIndex + i} className="text-xs font-mono p-2 border" style={{ borderColor: "var(--ss-divider)" }}>
            {renderRow(row)}
          </div>
        ))}
      </div>
      {rows.length > 0 && (
        <DataPagination
          page={pager.page}
          pageSize={pager.pageSize}
          total={pager.total}
          onPageChange={pager.setPage}
          onPageSizeChange={pager.setPageSize}
          itemLabel="entries"
          label={`${title} pagination`}
          testIdPrefix={testIdPrefix}
          note={count > rows.length ? `${count.toLocaleString()} detected; ${rows.length.toLocaleString()} included in the report payload` : undefined}
          className="mt-2 px-0"
        />
      )}
    </div>
  );
}

function QueryPatternsPanel({ analysis, onTrace }) {
  const summary = analysis?.summary || {};
  const longRunning = analysis?.long_running || [];
  const runaway = analysis?.runaway_patterns || [];
  const locks = analysis?.lock_holders || [];
  const longRunningCount = summary.long_running_count ?? longRunning.length;
  const runawayCount = summary.runaway_pattern_count ?? runaway.length;
  const lockHolderCount = summary.lock_holder_count ?? locks.length;
  const total = longRunningCount + runawayCount + lockHolderCount;

  if (total === 0) {
    return (
      <div className="surface-card p-6 text-center">
        <p className="text-sm" style={{ color: "var(--text-muted)" }}>
          No long-running, repeated, or lock-holding query patterns detected in the processlist snapshot.
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-3 gap-px bg-border">
        {[
          { label: "Long-running", value: longRunningCount, color: "#FF9800" },
          { label: "Long-running patterns (>5 min)", value: runawayCount, color: "#F44336" },
          { label: "Lock holders", value: lockHolderCount, color: "#9C27B0" },
        ].map((k) => (
          <div key={k.label} className="bg-white p-3 text-center">
            <div className="text-[10px] uppercase tracking-widest font-bold" style={{ color: "var(--ss-mid-gray)" }}>{k.label}</div>
            <div className="text-2xl font-bold tabular-nums mt-1" style={{ color: k.color }}>{k.value}</div>
          </div>
        ))}
      </div>

      <PatternSection
        testIdPrefix="patterns-long-running"
        title={`Long-running queries (${longRunningCount})`}
        rows={longRunning}
        count={longRunningCount}
        renderRow={(r) => (
          <>
            <span className="font-bold">{r.time_sec}s</span>
            <span className="mx-2" style={{ color: "var(--ss-mid-gray)" }}>|</span>
            {r.user}@{r.host} · {r.db || "—"}
            {r.query_preview && (
              <div className="mt-1" style={{ color: "var(--ss-mid-gray)" }}>
                <ExpandableText text={r.query_preview} maxChars={200} mono label="query preview" />
              </div>
            )}
            {onTrace && r.query_preview && (
              <button
                type="button"
                className="mt-2 text-[10px] uppercase font-bold px-2 py-1 border"
                style={{ borderColor: "var(--ss-divider)", color: "#00d992" }}
                onClick={() => onTrace({ query_text: r.query_preview, connection_id: r.connection_id })}
              >
                Trace query
              </button>
            )}
          </>
        )}
      />

      <PatternSection
        testIdPrefix="patterns-runaway"
        title={`Long-running query patterns (>5 min) (${runawayCount})`}
        rows={runaway}
        count={runawayCount}
        renderRow={(r) => (
          <>
            <span className="font-bold">{r.occurrences}×</span>
            <span className="mx-2" style={{ color: "var(--ss-mid-gray)" }}>max {r.max_time_sec}s</span>
            <div className="mt-1" style={{ color: "var(--ss-mid-gray)" }}>
              <ExpandableText text={r.fingerprint} maxChars={200} mono label="query fingerprint" />
            </div>
            {onTrace && r.fingerprint && (
              <button
                type="button"
                className="mt-2 text-[10px] uppercase font-bold px-2 py-1 border"
                style={{ borderColor: "var(--ss-divider)", color: "#00d992" }}
                onClick={() => onTrace({ query_text: r.fingerprint })}
              >
                Trace pattern
              </button>
            )}
          </>
        )}
      />

      <PatternSection
        testIdPrefix="patterns-lock-holders"
        title={`Sleeping lock holders (${lockHolderCount})`}
        rows={locks}
        count={lockHolderCount}
        renderRow={(r) => (
          <>
            <span className="font-bold">{r.time_sec}s</span>
            <span className="mx-2" style={{ color: "var(--ss-mid-gray)" }}>|</span>
            {r.user} · {r.db || "—"} · {r.state || "sleep"}
            {r.query_preview && (
              <div className="mt-1" style={{ color: "var(--ss-mid-gray)" }}>
                <ExpandableText text={r.query_preview} maxChars={200} mono label="query preview" />
              </div>
            )}
            {onTrace && r.query_preview && (
              <button
                type="button"
                className="mt-2 text-[10px] uppercase font-bold px-2 py-1 border"
                style={{ borderColor: "var(--ss-divider)", color: "#00d992" }}
                onClick={() => onTrace({ query_text: r.query_preview, connection_id: r.connection_id })}
              >
                Trace query
              </button>
            )}
          </>
        )}
      />
    </div>
  );
}
