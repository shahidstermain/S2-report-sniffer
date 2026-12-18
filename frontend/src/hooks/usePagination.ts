import { useEffect, useMemo, useState } from "react";

export const DEFAULT_PAGE_SIZE_OPTIONS = [10, 25, 50, 100, 250] as const;

export interface UsePaginationOptions {
  /** Rows per page on first render. */
  initialPageSize?: number;
  /** Any value whose change should send the user back to page 1 (filters, tabs). */
  resetKey?: unknown;
}

export interface PaginationState<T> {
  /** 1-based current page, always clamped to [1, pageCount]. */
  page: number;
  pageSize: number;
  pageCount: number;
  total: number;
  /** 0-based index of the first item on the current page. */
  startIndex: number;
  pageItems: T[];
  setPage: (page: number) => void;
  setPageSize: (size: number) => void;
}

/**
 * Client-side pagination over an already-loaded list. Use with
 * `DataPagination` so every list in the dashboard exposes every row.
 */
export function usePagination<T>(
  items: readonly T[] | null | undefined,
  { initialPageSize = 25, resetKey }: UsePaginationOptions = {},
): PaginationState<T> {
  const list = useMemo(() => (Array.isArray(items) ? items : []), [items]);
  const [requestedPage, setRequestedPage] = useState(1);
  const [pageSize, setPageSizeState] = useState(Math.max(1, initialPageSize));

  useEffect(() => {
    setRequestedPage(1);
  }, [resetKey]);

  const total = list.length;
  const pageCount = Math.max(1, Math.ceil(total / pageSize));
  const page = Math.min(Math.max(1, requestedPage), pageCount);
  const startIndex = (page - 1) * pageSize;
  const pageItems = useMemo(
    () => list.slice(startIndex, startIndex + pageSize),
    [list, startIndex, pageSize],
  );

  return {
    page,
    pageSize,
    pageCount,
    total,
    startIndex,
    pageItems,
    setPage: (next: number) => setRequestedPage(Math.min(Math.max(1, Math.trunc(next) || 1), pageCount)),
    setPageSize: (size: number) => {
      const nextSize = Math.max(1, Math.trunc(size) || initialPageSize);
      // Keep the first visible row on screen when the page size changes.
      setRequestedPage(Math.floor(startIndex / nextSize) + 1);
      setPageSizeState(nextSize);
    },
  };
}
