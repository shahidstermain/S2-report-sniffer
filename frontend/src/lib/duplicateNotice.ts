import type { DuplicateReportRef, UploadResponse } from "@/types/api";

/**
 * Duplicate-submission notice for a freshly uploaded/imported Cluster Report.
 *
 * Detection happens on the backend at submission time (matching
 * `content_fingerprint`, or the resolved path for directory imports), so the
 * notice can be shown immediately. The phase only tracks what later happens to
 * the new analysis; it never produces a second toast.
 */
export type DuplicateNoticeKind = "replace" | "kept";
export type DuplicateNoticePhase = "pending" | "replaced" | "failed";

export interface DuplicateNotice {
  kind: DuplicateNoticeKind;
  newReportId: string;
  submittedName: string;
  existing: DuplicateReportRef[];
}

export interface ReportStatusRow {
  id?: string;
  status?: string;
}

export function buildDuplicateNotice(
  data: Partial<UploadResponse> | null | undefined,
  submittedName: string
): DuplicateNotice | null {
  if (!data?.id) return null;
  const existing = Array.isArray(data.duplicate_of) ? data.duplicate_of : [];
  const replaceIds = Array.isArray(data.replaces_report_ids) ? data.replaces_report_ids : [];
  // Older backends only return replaces_report_ids; synthesize refs from them.
  const refs: DuplicateReportRef[] = existing.length
    ? existing
    : replaceIds.map((id) => ({ id }));
  if (!refs.length) return null;
  const willReplace = data.will_replace_duplicates ?? replaceIds.length > 0;
  return {
    kind: willReplace ? "replace" : "kept",
    newReportId: data.id,
    submittedName,
    existing: refs,
  };
}

export function duplicateRefLabel(ref: DuplicateReportRef): string {
  const name = ref.report_name?.trim() || "Cluster Report";
  return `${name} (${ref.id.slice(0, 8)})`;
}

export function duplicateNoticeTitle(): string {
  return "This Cluster Report was already analyzed";
}

export function duplicateNoticeDetail(
  notice: DuplicateNotice,
  phase: DuplicateNoticePhase = "pending"
): string {
  const count = notice.existing.length;
  const matches =
    count === 1 ? "1 existing analysis matches" : `${count} existing analyses match`;
  if (notice.kind === "kept") {
    return `${matches} this submission. Replacement is turned off (replace_duplicates=false), so the earlier ${
      count === 1 ? "analysis is" : "analyses are"
    } kept alongside the new one.`;
  }
  const earlier = count === 1 ? "The earlier analysis" : `The ${count} earlier analyses`;
  if (phase === "replaced") {
    return `${earlier} ${count === 1 ? "was" : "were"} replaced by the new analysis.`;
  }
  if (phase === "failed") {
    return `The new analysis did not complete, so the earlier ${
      count === 1 ? "analysis was" : "analyses were"
    } kept.`;
  }
  return `${matches} this submission. ${earlier} will be replaced once the new analysis is ready.`;
}

export function duplicateNoticePhase(
  notice: DuplicateNotice,
  reports: ReportStatusRow[]
): DuplicateNoticePhase {
  const current = reports.find((r) => r.id === notice.newReportId);
  if (current?.status === "ready") return "replaced";
  if (current?.status === "error") return "failed";
  return "pending";
}

/** Toast copy: one concise line plus the matched names. */
export function duplicateToastCopy(notice: DuplicateNotice): {
  message: string;
  description: string;
} {
  const names = notice.existing.map(duplicateRefLabel).join(", ");
  const count = notice.existing.length;
  const matched = `Already analyzed: ${names}.`;
  if (notice.kind === "kept") {
    return {
      message: duplicateNoticeTitle(),
      description: `${matched} Replacement is off, so the earlier ${
        count === 1 ? "analysis is" : "analyses are"
      } kept.`,
    };
  }
  return {
    message: duplicateNoticeTitle(),
    description: `${matched} The earlier ${
      count === 1 ? "analysis" : "analyses"
    } will be replaced once this one is ready.`,
  };
}
