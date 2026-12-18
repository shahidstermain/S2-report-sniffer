import type { HistoricalAdviceFields } from "@/types/api";

export const HISTORICAL_ADVICE_LABEL = "Saved report advice corrected on read";

/** True when a finding or triage row carries a read-time advice correction. */
export function hasHistoricalAdvice(finding: HistoricalAdviceFields | null | undefined): boolean {
  if (!finding) return false;
  const note = typeof finding.historical_note === "string" ? finding.historical_note.trim() : "";
  return finding.historical_advice === true || note.length > 0;
}

interface HistoricalAdviceNoteProps {
  finding?: HistoricalAdviceFields | null;
  testId?: string;
  className?: string;
}

/**
 * Compact note for saved findings whose advice was corrected on read.
 * It is display-only: severity, score, and ordering are never changed here.
 */
export default function HistoricalAdviceNote({
  finding,
  testId = "historical-advice-note",
  className = "",
}: HistoricalAdviceNoteProps) {
  if (!hasHistoricalAdvice(finding)) return null;
  const note = typeof finding?.historical_note === "string" ? finding.historical_note.trim() : "";
  return (
    <div
      className={`rounded border px-3 py-2 text-xs leading-relaxed [overflow-wrap:anywhere] ${className}`}
      style={{ borderColor: "var(--ss-divider)", color: "var(--text-secondary)", background: "var(--bg-zinc-100)" }}
      data-testid={testId}
    >
      <span className="font-semibold">{HISTORICAL_ADVICE_LABEL}</span>
      {note ? <span>: {note}</span> : null}
    </div>
  );
}
