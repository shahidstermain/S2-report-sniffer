import { CheckCircle2, AlertTriangle, XCircle, Loader2, Server } from "lucide-react";
import DataPagination from "@/components/DataPagination";
import { usePagination } from "@/hooks/usePagination";

function HealthRow({ label, count, total, color, icon: Icon }) {
  const pct = total > 0 ? Math.round((count / total) * 100) : 0;
  return (
    <div className="flex items-center gap-3 py-2">
      <Icon size={14} style={{ color }} />
      <span className="text-xs flex-1 truncate" style={{ color: "var(--text-primary)" }}>{label}</span>
      <span className="text-xs tabular-nums font-semibold" style={{ color: "var(--text-primary)" }}>{count}</span>
      <span className="text-[10px] tabular-nums w-9 text-right" style={{ color: "var(--text-muted)" }}>{pct}%</span>
    </div>
  );
}

function Bar({ pct, color }) {
  return (
    <div className="h-1 rounded-full overflow-hidden mt-1" style={{ background: "var(--border-default)" }}>
      <div className="h-full rounded-full" style={{ width: `${pct}%`, background: color }} />
    </div>
  );
}

export default function ReportsBreakdown({ status, deployments, totalReady }) {
  const readyTotal = totalReady || (status.healthy + status.warning + status.critical);
  const reportTotal = status.ready + status.processing + status.error + status.unknown;
  const items = [
    { label: "Healthy", count: status.healthy, total: readyTotal, color: "#00C853", icon: CheckCircle2 },
    { label: "Warning", count: status.warning, total: readyTotal, color: "#FF9800", icon: AlertTriangle },
    { label: "Critical", count: status.critical, total: readyTotal, color: "#F44336", icon: XCircle },
    { label: "Processing", count: status.processing, total: reportTotal, color: "var(--ss-purple)", icon: Loader2 },
    { label: "Errored", count: status.error, total: reportTotal, color: "#6B6B80", icon: XCircle },
  ];

  return (
    <div className="space-y-3">
      <div className="surface-card p-4">
        <h3 className="text-sm font-semibold mb-2" style={{ color: "var(--text-primary)" }}>
          Health breakdown
        </h3>
        <p className="text-[11px] mb-3" style={{ color: "var(--text-muted)" }}>
          {readyTotal} ready reports · {reportTotal} total
        </p>
        <div className="divide-y" style={{ borderColor: "var(--border-default)" }}>
          {items.map((it) => (
            <HealthRow key={it.label} {...it} />
          ))}
        </div>
      </div>

      <div className="surface-card p-4">
        <h3 className="text-sm font-semibold mb-2" style={{ color: "var(--text-primary)" }}>
          Top deployments
        </h3>
        {deployments.length === 0 ? (
          <p className="text-[11px]" style={{ color: "var(--text-muted)" }}>No data yet</p>
        ) : (
          <DeploymentList deployments={deployments} />
        )}
      </div>
    </div>
  );
}

const DEPLOYMENT_PAGE_SIZE = 5;

function DeploymentList({ deployments }) {
  const pager = usePagination(deployments, { initialPageSize: DEPLOYMENT_PAGE_SIZE });
  return (
    <>
      <div className="space-y-3">
        {pager.pageItems.map((d) => (
          <div key={d.label}>
            <div className="flex items-center gap-2">
              <Server size={12} style={{ color: "var(--text-muted)" }} />
              <span className="text-xs flex-1 truncate" style={{ color: "var(--text-primary)" }} title={d.label}>{d.label}</span>
              <span className="text-xs tabular-nums font-semibold" style={{ color: "var(--text-primary)" }}>{d.count}</span>
              <span className="text-[10px] tabular-nums w-9 text-right" style={{ color: "var(--text-muted)" }}>{d.pct}%</span>
            </div>
            <Bar pct={d.pct} color="var(--ss-purple)" />
          </div>
        ))}
      </div>
      {pager.total > DEPLOYMENT_PAGE_SIZE && (
        <DataPagination
          page={pager.page}
          pageSize={pager.pageSize}
          total={pager.total}
          onPageChange={pager.setPage}
          onPageSizeChange={pager.setPageSize}
          pageSizeOptions={[DEPLOYMENT_PAGE_SIZE, 25, 50, 100]}
          itemLabel="deployments"
          label="Deployments pagination"
          testIdPrefix="deployments"
          className="mt-3 px-0"
        />
      )}
    </>
  );
}
