import { useEffect, useId, useState, type FormEvent } from "react";
import { ChevronLeft, ChevronRight, ChevronsLeft, ChevronsRight } from "lucide-react";
import { cn } from "@/lib/utils";
import { DEFAULT_PAGE_SIZE_OPTIONS } from "@/hooks/usePagination";

export interface DataPaginationProps {
  /** 1-based current page. */
  page: number;
  pageSize: number;
  /** Total number of items across all pages. */
  total: number;
  onPageChange: (page: number) => void;
  /** Omit to hide the page-size selector. */
  onPageSizeChange?: (size: number) => void;
  pageSizeOptions?: readonly number[];
  /** Plural noun used in "Showing 1–25 of 300 rows". */
  itemLabel?: string;
  /** Accessible name for the navigation landmark. */
  label?: string;
  /** Prefix for data-testid attributes (e.g. "log" → "log-next-page"). */
  testIdPrefix?: string;
  /** Extra context appended to the range text, e.g. sampling disclosure. */
  note?: string;
  className?: string;
}

const buttonClass =
  "inline-flex h-7 min-w-7 items-center justify-center gap-1 border px-2 text-[10px] font-bold uppercase " +
  "bg-[var(--ss-white)] hover:bg-zinc-50 dark:hover:bg-white/5 disabled:opacity-30 disabled:cursor-not-allowed " +
  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#820DDF]";

/**
 * Shared pagination bar: First / Prev / page jump / Next / Last, a page-size
 * selector and a "Showing X–Y of N" range. Works for both client-side lists
 * (via `usePagination`) and server-paginated endpoints.
 */
export default function DataPagination({
  page,
  pageSize,
  total,
  onPageChange,
  onPageSizeChange,
  pageSizeOptions = DEFAULT_PAGE_SIZE_OPTIONS,
  itemLabel = "rows",
  label = "Pagination",
  testIdPrefix = "pagination",
  note,
  className,
}: DataPaginationProps) {
  const inputId = useId();
  const sizeId = useId();
  const safeSize = Math.max(1, pageSize);
  const pageCount = Math.max(1, Math.ceil(total / safeSize));
  const current = Math.min(Math.max(1, page), pageCount);
  const [jump, setJump] = useState(String(current));

  useEffect(() => {
    setJump(String(current));
  }, [current]);

  const first = total === 0 ? 0 : (current - 1) * safeSize + 1;
  const last = Math.min(current * safeSize, total);
  const atStart = current <= 1;
  const atEnd = current >= pageCount;
  const sizes = Array.from(new Set([...pageSizeOptions, safeSize])).sort((a, b) => a - b);
  const showControls = pageCount > 1;
  const showSizes = !!onPageSizeChange && total > Math.min(...sizes);

  const go = (target: number) => {
    const clamped = Math.min(Math.max(1, target), pageCount);
    if (clamped !== current) onPageChange(clamped);
  };

  const submitJump = (event: FormEvent) => {
    event.preventDefault();
    const parsed = Number.parseInt(jump.trim(), 10);
    if (Number.isFinite(parsed)) go(parsed);
    else setJump(String(current));
  };

  return (
    <nav
      aria-label={label}
      className={cn(
        "flex flex-col gap-2 border-t px-3 py-2 text-xs sm:flex-row sm:items-center sm:justify-between",
        className,
      )}
      style={{ borderColor: "var(--ss-divider)" }}
      data-testid={`${testIdPrefix}-pagination`}
    >
      <p className="font-mono" style={{ color: "var(--ss-mid-gray)" }} aria-live="polite" data-testid={`${testIdPrefix}-range`}>
        {total === 0
          ? `No ${itemLabel}`
          : `Showing ${first.toLocaleString()}–${last.toLocaleString()} of ${total.toLocaleString()} ${itemLabel}`}
        {note ? <span className="ml-1">· {note}</span> : null}
      </p>
      {(showControls || showSizes) && (
        <div className="flex flex-wrap items-center gap-1">
          {showSizes && (
            <span className="mr-2 flex items-center gap-1">
              <label htmlFor={sizeId} style={{ color: "var(--ss-mid-gray)" }}>
                Per page
              </label>
              <select
                id={sizeId}
                value={safeSize}
                onChange={(e) => onPageSizeChange?.(Number(e.target.value))}
                className="h-7 border bg-[var(--ss-white)] px-1 font-mono text-[11px]"
                style={{ borderColor: "var(--ss-divider)" }}
                data-testid={`${testIdPrefix}-page-size`}
              >
                {sizes.map((size) => (
                  <option key={size} value={size}>
                    {size}
                  </option>
                ))}
              </select>
            </span>
          )}
          {showControls && (
            <>
              <button
                type="button"
                className={buttonClass}
                style={{ borderColor: "var(--ss-divider)" }}
                onClick={() => go(1)}
                disabled={atStart}
                aria-label="First page"
                data-testid={`${testIdPrefix}-first-page`}
              >
                <ChevronsLeft size={12} aria-hidden="true" />
              </button>
              <button
                type="button"
                className={buttonClass}
                style={{ borderColor: "var(--ss-divider)" }}
                onClick={() => go(current - 1)}
                disabled={atStart}
                aria-label="Previous page"
                data-testid={`${testIdPrefix}-prev-page`}
              >
                <ChevronLeft size={12} aria-hidden="true" /> Prev
              </button>
              <form onSubmit={submitJump} className="flex items-center gap-1">
                <label htmlFor={inputId} className="sr-only">
                  Go to page
                </label>
                <input
                  id={inputId}
                  type="text"
                  inputMode="numeric"
                  pattern="[0-9]*"
                  value={jump}
                  onChange={(e) => setJump(e.target.value)}
                  className="h-7 w-14 border bg-[var(--ss-white)] px-1 text-center font-mono text-[11px]"
                  style={{ borderColor: "var(--ss-divider)" }}
                  data-testid={`${testIdPrefix}-go-to-page-input`}
                />
                <span className="font-mono" style={{ color: "var(--ss-mid-gray)" }} aria-hidden="true">
                  / {pageCount.toLocaleString()}
                </span>
                <span className="sr-only" aria-current="page" data-testid={`${testIdPrefix}-current-page`}>
                  Page {current} of {pageCount}
                </span>
                <button
                  type="submit"
                  className={buttonClass}
                  style={{ borderColor: "var(--ss-divider)" }}
                  data-testid={`${testIdPrefix}-go-to-page-button`}
                >
                  Go
                </button>
              </form>
              <button
                type="button"
                className={buttonClass}
                style={{ borderColor: "var(--ss-divider)" }}
                onClick={() => go(current + 1)}
                disabled={atEnd}
                aria-label="Next page"
                data-testid={`${testIdPrefix}-next-page`}
              >
                Next <ChevronRight size={12} aria-hidden="true" />
              </button>
              <button
                type="button"
                className={buttonClass}
                style={{ borderColor: "var(--ss-divider)" }}
                onClick={() => go(pageCount)}
                disabled={atEnd}
                aria-label="Last page"
                data-testid={`${testIdPrefix}-last-page`}
              >
                <ChevronsRight size={12} aria-hidden="true" />
              </button>
            </>
          )}
        </div>
      )}
    </nav>
  );
}
