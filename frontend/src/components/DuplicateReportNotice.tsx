import { Link } from "react-router-dom";
import { Copy, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  duplicateNoticeDetail,
  duplicateNoticeTitle,
  duplicateRefLabel,
  type DuplicateNotice,
  type DuplicateNoticePhase,
} from "@/lib/duplicateNotice";

interface DuplicateReportNoticeProps {
  notice: DuplicateNotice;
  phase: DuplicateNoticePhase;
  onDismiss: () => void;
}

/** Inline banner shown on the Cluster Report list when a submission matches an existing analysis. */
export default function DuplicateReportNotice({
  notice,
  phase,
  onDismiss,
}: DuplicateReportNoticeProps) {
  return (
    <div
      role="status"
      data-testid="duplicate-report-notice"
      data-notice-kind={notice.kind}
      data-notice-phase={phase}
      className="flex w-full items-start gap-3 rounded-lg border border-[var(--ss-warning)] bg-card px-4 py-3 text-sm"
    >
      <Copy className="mt-0.5 size-4 shrink-0 text-[var(--ss-warning)]" aria-hidden="true" />
      <div className="min-w-0 flex-1 space-y-1.5">
        <p className="font-medium text-foreground">{duplicateNoticeTitle()}</p>
        <p className="text-muted-foreground" data-testid="duplicate-report-notice-detail">
          <span className="font-medium text-foreground">{notice.submittedName}</span>
          {" — "}
          {duplicateNoticeDetail(notice, phase)}
        </p>
        <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs">
          {notice.existing.map((ref) => (
            <li key={ref.id}>
              {notice.kind === "replace" && phase === "replaced" ? (
                <span className="text-muted-foreground">{duplicateRefLabel(ref)}</span>
              ) : (
                <Link
                  to={`/report/${ref.id}`}
                  className="underline underline-offset-2 hover:text-primary"
                  data-testid={`duplicate-existing-link-${ref.id}`}
                >
                  {duplicateRefLabel(ref)}
                </Link>
              )}
            </li>
          ))}
          <li>
            <Link
              to={`/report/${notice.newReportId}`}
              className="underline underline-offset-2 hover:text-primary"
              data-testid="duplicate-new-link"
            >
              Open the new analysis
            </Link>
          </li>
        </ul>
      </div>
      <Button
        type="button"
        variant="ghost"
        size="icon"
        onClick={onDismiss}
        aria-label="Dismiss duplicate notice"
      >
        <X />
      </Button>
    </div>
  );
}
