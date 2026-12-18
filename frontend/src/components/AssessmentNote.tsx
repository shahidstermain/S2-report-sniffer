import type { MemoryCeilingAssessment, SwapAssessment } from "@/types/api";

type AssessmentLike = MemoryCeilingAssessment | SwapAssessment | null | undefined;

/**
 * Returns the display text for a backend assessment, or null when nothing new should show.
 * Only `not_assessed` renders; `assessed` and null (older saved reports) stay silent.
 */
export function notAssessedText(assessment: AssessmentLike): string | null {
  if (!assessment || assessment.status !== "not_assessed") return null;
  const reason = typeof assessment.reason === "string" ? assessment.reason.trim() : "";
  return reason ? `Not assessed: ${reason}` : "Not assessed";
}

interface AssessmentNotesProps {
  memoryCeilingAssessment?: MemoryCeilingAssessment | null;
  swapAssessment?: SwapAssessment | null;
  className?: string;
}

/**
 * Compact notes for host memory limit and swap checks the backend did not run.
 * Renders nothing when both assessments are assessed or absent.
 */
export default function AssessmentNotes({
  memoryCeilingAssessment,
  swapAssessment,
  className = "",
}: AssessmentNotesProps) {
  const memory = notAssessedText(memoryCeilingAssessment);
  const swap = notAssessedText(swapAssessment);
  if (!memory && !swap) return null;
  return (
    <div
      className={`space-y-1 text-xs ${className}`}
      style={{ color: "var(--text-secondary)" }}
      data-testid="assessment-notes"
    >
      {memory ? (
        <p data-testid="memory-ceiling-not-assessed">
          <span className="font-medium">Memory limit (maximum_memory vs host RAM): </span>
          {memory}
        </p>
      ) : null}
      {swap ? (
        <p data-testid="swap-not-assessed">
          <span className="font-medium">Swap: </span>
          {swap}
        </p>
      ) : null}
    </div>
  );
}
