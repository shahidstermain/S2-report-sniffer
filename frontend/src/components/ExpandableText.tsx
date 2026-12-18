import { useState } from "react";
import { cn } from "@/lib/utils";

export interface ExpandableTextProps {
  text: string | null | undefined;
  /** Characters shown while collapsed. */
  maxChars?: number;
  className?: string;
  /** Rendered when `text` is empty. */
  fallback?: string;
  /** Use a monospace font (SQL, tracelog lines). */
  mono?: boolean;
  /** Accessible noun for the toggle, e.g. "query text". */
  label?: string;
  testId?: string;
}

/**
 * Shows a collapsed preview of long text with a "Show more" toggle that
 * reveals the full, wrapped value. Short text renders unchanged.
 */
export default function ExpandableText({
  text,
  maxChars = 160,
  className,
  fallback = "—",
  mono = false,
  label = "text",
  testId,
}: ExpandableTextProps) {
  const [expanded, setExpanded] = useState(false);
  const value = text == null ? "" : String(text);
  if (!value) {
    return <span className={className} data-testid={testId}>{fallback}</span>;
  }
  const long = value.length > maxChars;
  const shown = !long || expanded ? value : `${value.slice(0, maxChars).trimEnd()}…`;

  return (
    <span
      className={cn("whitespace-pre-wrap break-words [overflow-wrap:anywhere]", mono && "font-mono", className)}
      data-testid={testId}
      title={long && !expanded ? value : undefined}
    >
      {shown}
      {long && (
        <button
          type="button"
          onClick={(event) => {
            event.stopPropagation();
            setExpanded((prev) => !prev);
          }}
          className="ml-1 font-sans text-[10px] font-bold uppercase tracking-wide text-[#820DDF] hover:underline dark:text-[#D199FF] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#820DDF]"
          aria-expanded={expanded}
          aria-label={expanded ? `Show less ${label}` : `Show full ${label} (${value.length.toLocaleString()} characters)`}
          data-testid={testId ? `${testId}-toggle` : undefined}
        >
          {expanded ? "Show less" : "Show more"}
        </button>
      )}
    </span>
  );
}
