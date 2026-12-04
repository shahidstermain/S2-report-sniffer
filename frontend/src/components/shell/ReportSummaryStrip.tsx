import { AlertCircle, AlertTriangle, ArrowRight, Info } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export interface SummaryFinding {
  id?: string;
  title?: string;
  severity?: string;
  category?: string;
}

export interface ReportSummaryStripProps {
  /** Backend-owned letter grade; `null` renders as unknown. */
  grade: string | null;
  /** Backend-owned numeric score; `null` renders as unknown. */
  score: number | null;
  bucket: "healthy" | "warning" | "critical" | "unknown";
  /** `null` when the report carries no findings payload at all. */
  findings: SummaryFinding[] | null;
  onOpenIssues: () => void;
}

const BUCKET_TEXT: Record<ReportSummaryStripProps["bucket"], string> = {
  critical: "text-[var(--ss-critical)]",
  warning: "text-[var(--ss-warning)]",
  healthy: "text-[var(--ss-success)]",
  unknown: "text-muted-foreground",
};

function countBySeverity(findings: SummaryFinding[], severity: string): number {
  return findings.filter((f) => String(f.severity || "").toLowerCase() === severity).length;
}

/**
 * Overview orientation strip: Sniffer-heuristic finding severity, finding counts by
 * severity, and a jump to Issues. Shows "—" / "unknown" instead of inventing values.
 */
export default function ReportSummaryStrip({ grade, score, bucket, findings, onOpenIssues }: ReportSummaryStripProps) {
  const critical = findings ? countBySeverity(findings, "critical") : null;
  const warning = findings ? countBySeverity(findings, "warning") : null;
  const total = findings ? findings.length : null;
  const severityLabel = grade && score != null ? `${grade} · ${score}` : bucket === "unknown" ? "unknown" : bucket;

  const cells = [
    { id: "critical", label: "Critical findings", value: critical, icon: AlertCircle, tone: "text-[var(--ss-critical)]" },
    { id: "warning", label: "Warning findings", value: warning, icon: AlertTriangle, tone: "text-[var(--ss-warning)]" },
    { id: "total", label: "All findings", value: total, icon: Info, tone: "text-muted-foreground" },
  ];

  return (
    <section
      aria-label="Report summary"
      className="mb-4 grid grid-cols-2 gap-px overflow-hidden rounded-lg border bg-border md:grid-cols-[1.4fr_repeat(3,1fr)_auto]"
      data-testid="report-summary-strip"
    >
      <div className="col-span-2 bg-card p-4 md:col-span-1">
        <p className="text-[10px] font-semibold uppercase tracking-[0.12em] text-muted-foreground">Finding severity</p>
        <p className={cn("mt-1 font-mono text-2xl font-semibold tabular-nums", BUCKET_TEXT[bucket])} data-testid="summary-severity">
          {severityLabel}
        </p>
        <p className="mt-0.5 text-[11px] text-muted-foreground">Sniffer heuristic, not an official SingleStore verdict</p>
      </div>
      {cells.map((cell) => {
        const Icon = cell.icon;
        return (
          <div key={cell.id} className="bg-card p-4">
            <p className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-[0.12em] text-muted-foreground">
              <Icon aria-hidden="true" className={cn("size-3.5", cell.tone)} />
              {cell.label}
            </p>
            <p className="mt-1 font-mono text-2xl font-semibold tabular-nums text-foreground">{cell.value ?? "—"}</p>
          </div>
        );
      })}
      <div className="col-span-2 flex items-center bg-card p-4 md:col-span-1">
        <Button type="button" size="sm" onClick={onOpenIssues} className="w-full md:w-auto" data-testid="summary-open-issues">
          Review issues <ArrowRight aria-hidden="true" />
        </Button>
      </div>
    </section>
  );
}
