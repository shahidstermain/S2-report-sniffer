import { useMemo } from "react";
import InfoHint from "./InfoHint";
import DataPagination from "./DataPagination";
import ExpandableText from "./ExpandableText";
import { asRowList } from "@/lib/utils";
import { usePagination } from "@/hooks/usePagination";

function PagedList({ items, initialPageSize, itemLabel, testIdPrefix, label, className, renderItem }) {
  const pager = usePagination(items, { initialPageSize });
  return (
    <>
      <div className={className}>
        {pager.pageItems.map((item, i) => renderItem(item, pager.startIndex + i))}
      </div>
      {pager.total > initialPageSize && (
        <DataPagination
          page={pager.page}
          pageSize={pager.pageSize}
          total={pager.total}
          onPageChange={pager.setPage}
          onPageSizeChange={pager.setPageSize}
          pageSizeOptions={[initialPageSize, 25, 50, 100]}
          itemLabel={itemLabel}
          label={label}
          testIdPrefix={testIdPrefix}
          className="px-0"
        />
      )}
    </>
  );
}

const CATEGORY_COLOR = {
  node_down:    "#F44336",
  node_up:      "#00C853",
  failover:     "#FF9800",
  state_change: "#2196F3",
};

const CATEGORY_ICON = {
  node_down:    "🔴",
  node_up:      "🟢",
  failover:     "🔄",
  state_change: "⚡",
};

function fmtTs(ts) {
  return ts ? ts.slice(0, 19).replace("T", " ") : "—";
}

function nodeMatchesEvent(node, evtNodeId, evtDesc) {
  const ip = (node.ip_addr || "").toLowerCase();
  const id = String(node.id || "").toLowerCase();
  const blob = `${evtNodeId} ${evtDesc}`.toLowerCase();
  return !!(ip && blob.includes(ip)) || !!(id && id.length > 0 && blob.includes(id));
}

function nodeMatchesHost(node, hostname) {
  const ip = (node.ip_addr || "").toLowerCase();
  const h = (hostname || "").toLowerCase();
  return !!(ip && (h.includes(ip) || ip.includes(h)));
}

export default function NodeDownDetails({
  nodeEvents,
  nodesDetail,
  dmesgEvents,
  detectedLogPatterns,
  logTimeframe,
}) {
  const offlineNodes = useMemo(
    () => asRowList(nodesDetail).filter(n => (n.state || "").toLowerCase() !== "online"),
    [nodesDetail]
  );

  const safeNodeEvents = useMemo(() => asRowList(nodeEvents), [nodeEvents]);
  const safeDmesgEvents = useMemo(() => asRowList(dmesgEvents), [dmesgEvents]);
  const safePatterns = useMemo(() => asRowList(detectedLogPatterns), [detectedLogPatterns]);

  const eventsPerNode = useMemo(() => {
    const map = {};
    for (const node of offlineNodes) {
      map[node.id] = safeNodeEvents.filter(e =>
        nodeMatchesEvent(node, e.node_id, e.description)
      );
    }
    return map;
  }, [offlineNodes, safeNodeEvents]);

  const dmesgPerNode = useMemo(() => {
    const map = {};
    for (const node of offlineNodes) {
      map[node.id] = safeDmesgEvents.filter(e => nodeMatchesHost(node, e.hostname));
    }
    return map;
  }, [offlineNodes, safeDmesgEvents]);

  const patternsPerNode = useMemo(() => {
    const map = {};
    for (const node of offlineNodes) {
      map[node.id] = safePatterns.filter(p =>
        asRowList(p.nodes).some(n => nodeMatchesHost(node, n))
      );
    }
    return map;
  }, [offlineNodes, safePatterns]);

  if (!offlineNodes.length) return null;

  const logPerNode = logTimeframe?.per_node || {};

  return (
    <div className="border" style={{ borderColor: "var(--ss-divider)", background: "var(--ss-white)" }}>
      <div className="border-b px-4 py-3" style={{ borderColor: "var(--ss-divider)" }}>
        <div className="flex items-center gap-1">
          <h3 className="text-sm font-bold tracking-tight" style={{ fontFamily: "Inter, sans-serif" }}>
            🔴 Offline Node Details
          </h3>
          <InfoHint
            label="offline node details"
            content="Correlates MV_EVENTS, tracelog coverage, kernel evidence, and known log patterns for nodes that were not ONLINE in the Cluster Report snapshot."
          />
        </div>
        <p className="text-xs mt-0.5" style={{ color: "var(--ss-mid-gray)" }}>
          MV_EVENTS timeline, tracelog window, and crash evidence for each node not currently ONLINE
        </p>
      </div>

      <div className="divide-y" style={{ borderColor: "var(--divider-light)" }}>
        {offlineNodes.map(node => {
          const events = eventsPerNode[node.id] || [];
          const dmesg = dmesgPerNode[node.id] || [];
          const patterns = patternsPerNode[node.id] || [];

          // Find log timeframe by IP
          const tfKey = Object.keys(logPerNode).find(k =>
            node.ip_addr && (k.includes(node.ip_addr) || node.ip_addr.includes(k))
          );
          const tf = tfKey ? logPerNode[tfKey] : null;

          // Infer crash reason
          const hasCrash = patterns.some(p => p.category === "crash");
          const hasOom = patterns.some(p => p.category === "oom") || dmesg.some(d => d.category === "oom");
          const hasDisk = patterns.some(p => p.category === "disk");
          const hasRestart = patterns.some(p => p.category === "restart");

          let crashReason = null;
          if (hasCrash)        crashReason = "Crash / backtrace detected in SingleStore tracelogs";
          else if (hasOom)     crashReason = "OOM kill detected — Linux OOM-killer terminated the process";
          else if (hasDisk)    crashReason = "Disk full condition detected — write operations likely failed";
          else if (hasRestart) crashReason = "Process restart detected in tracelogs — check preceding entries for cause";
          else if (events.length > 0) {
            const e = events[0];
            crashReason = e.event_type + (e.description ? ` — ${e.description}` : "");
          }

          const downEvent = events.find(e => e.category === "node_down");
          const upEvent   = events.find(e => e.category === "node_up");

          return (
            <div key={node.id} className="p-4">
              {/* Node header */}
              <div className="flex items-center gap-3 mb-3 flex-wrap">
                <span className={`text-[10px] uppercase tracking-widest font-bold px-1.5 py-0.5 ${
                  node.type === "MA" ? "bg-[var(--ss-purple-fill)] text-white"
                  : node.type === "CA" ? "bg-zinc-700 text-white"
                  : "bg-zinc-100 text-zinc-600"
                }`}>{node.type || "NODE"}</span>
                <span className="font-mono text-sm font-semibold">{node.ip_addr || `Node ${node.id}`}</span>
                <span className="text-[10px] uppercase tracking-widest font-bold px-1.5 py-0.5 badge-critical">
                  {(node.state || "offline").toUpperCase()}
                </span>
                {node.availability_group && node.availability_group !== "NULL" && (
                  <span className="text-[10px] font-mono px-1.5 py-0.5 border"
                    style={{ borderColor: "var(--ss-divider)", color: "var(--ss-mid-gray)" }}>
                    AG {node.availability_group}
                  </span>
                )}
                {tf && tf.first_log_entry && (
                  <span className="text-[10px] font-mono ml-auto" style={{ color: "var(--ss-mid-gray)" }}>
                    Tracelog: {fmtTs(tf.first_log_entry)} → {fmtTs(tf.last_log_entry)} ({tf.coverage_hours}h)
                  </span>
                )}
              </div>

              {/* Inferred crash reason */}
              {crashReason && (
                <div className="mb-3 text-xs rounded px-3 py-2" style={{
                  background: "rgba(244,67,54,0.07)",
                  border: "1px solid rgba(244,67,54,0.25)",
                  color: "var(--text-secondary)",
                }}>
                  ⚠️ <b>Likely cause:</b>{" "}
                  <ExpandableText text={crashReason} maxChars={200} label="likely cause" testId="offline-node-cause" />
                </div>
              )}

              {/* Down / up timestamps */}
              {(downEvent || upEvent) && (
                <div className="flex flex-wrap items-center gap-6 mb-3 text-[11px]">
                  {downEvent && (
                    <span>
                      <span style={{ color: "var(--ss-mid-gray)" }}>Went offline: </span>
                      <span className="font-mono font-semibold" style={{ color: "#F44336" }}>{fmtTs(downEvent.event_time)}</span>
                    </span>
                  )}
                  {upEvent && (
                    <span>
                      <span style={{ color: "var(--ss-mid-gray)" }}>Last recovery: </span>
                      <span className="font-mono font-semibold" style={{ color: "#00C853" }}>{fmtTs(upEvent.event_time)}</span>
                    </span>
                  )}
                </div>
              )}

              {/* MV_EVENTS timeline */}
              {events.length > 0 && (
                <div className="mb-3">
                  <p className="text-[9px] uppercase tracking-widest font-bold mb-1.5" style={{ color: "var(--ss-mid-gray)" }}>
                    MV_EVENTS Timeline
                  </p>
                  <PagedList
                    items={events}
                    initialPageSize={8}
                    itemLabel="events"
                    label={`MV_EVENTS for node ${node.id} pagination`}
                    testIdPrefix={`offline-node-${node.id}-events`}
                    className="space-y-1"
                    renderItem={(evt, i) => (
                      <div key={i} className="flex items-start gap-2 text-[10px]">
                        <span>{CATEGORY_ICON[evt.category] || "•"}</span>
                        <span className="font-mono flex-shrink-0" style={{ color: "var(--ss-mid-gray)", minWidth: "9.5rem" }}>
                          {fmtTs(evt.event_time)}
                        </span>
                        <span className="font-semibold flex-shrink-0 uppercase tracking-wide"
                          style={{ color: CATEGORY_COLOR[evt.category] || "var(--text-primary)", minWidth: "8rem" }}>
                          {evt.event_type}
                        </span>
                        {evt.description && (
                          <ExpandableText
                            text={evt.description}
                            maxChars={120}
                            label="event description"
                            className="min-w-0"
                            testId="offline-node-event-description"
                          />
                        )}
                      </div>
                    )}
                  />
                </div>
              )}

              {/* dmesg kernel evidence */}
              {dmesg.length > 0 && (
                <div className="mb-3">
                  <p className="text-[9px] uppercase tracking-widest font-bold mb-1.5" style={{ color: "var(--ss-mid-gray)" }}>
                    OS Kernel Evidence (dmesg)
                  </p>
                  <PagedList
                    items={dmesg}
                    initialPageSize={3}
                    itemLabel="kernel events"
                    label={`dmesg for node ${node.id} pagination`}
                    testIdPrefix={`offline-node-${node.id}-dmesg`}
                    renderItem={(d, i) => (
                      <div key={i} className="text-[10px] font-mono mb-1" style={{ color: "#F44336" }}>
                        [{d.severity}] {d.title} —{" "}
                        <ExpandableText text={d.line} maxChars={120} mono label="kernel log line" />
                      </div>
                    )}
                  />
                </div>
              )}

              {/* Critical tracelog patterns */}
              {patterns.length > 0 && (
                <div>
                  <p className="text-[9px] uppercase tracking-widest font-bold mb-1.5" style={{ color: "var(--ss-mid-gray)" }}>
                    Critical Tracelog Patterns
                  </p>
                  <PagedList
                    items={patterns}
                    initialPageSize={4}
                    itemLabel="patterns"
                    label={`Tracelog patterns for node ${node.id} pagination`}
                    testIdPrefix={`offline-node-${node.id}-patterns`}
                    renderItem={(p, i) => (
                      <div key={i} className="text-[10px] mb-1 flex items-center gap-2">
                        <span className={`text-[9px] uppercase tracking-widest font-bold px-1 py-0.5 ${p.severity === "critical" ? "badge-critical" : "badge-warning"}`}>
                          {p.severity}
                        </span>
                        <span className="font-medium">{p.title}</span>
                        {p.count > 1 && (
                          <span className="font-mono" style={{ color: "var(--ss-mid-gray)" }}>×{p.count}</span>
                        )}
                      </div>
                    )}
                  />
                </div>
              )}

              {!events.length && !dmesg.length && !patterns.length && !crashReason && (
                <p className="text-xs italic" style={{ color: "var(--ss-mid-gray)" }}>
                  No MV_EVENTS or tracelog evidence for this node in the Cluster Report. Check the Issues tab for recommended actions.
                </p>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
