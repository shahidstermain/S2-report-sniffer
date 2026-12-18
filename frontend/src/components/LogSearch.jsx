import { useState, useCallback, useRef, useEffect } from "react";
import { Search, RegexIcon, Download, Filter, ChevronDown, ChevronUp, Copy, Check } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { toast } from "sonner";
import { searchReportLogs } from "@/lib/api";
import { copyTextToClipboard } from "@/lib/clipboard";
import InfoHint from "./InfoHint";
import DataPagination from "./DataPagination";

const SEVERITIES = ["ALL", "ERROR", "FATAL", "WARN", "INFO", "DEBUG"];
const PAGE_SIZE_OPTIONS = [50, 100, 200, 500];
const DEFAULT_PAGE_SIZE = 100;
const LEGACY_MAX_RESULTS = 2000;

function matchText(match) {
  return match?.line || match?.message || "";
}

export function formatMatchBlock(match) {
  const metaParts = [
    match.timestamp ? `[${match.timestamp}]` : "",
    match.severity ? `[${match.severity}]` : "",
    match.hostname ? `[${match.hostname}]` : "",
    match.source ? `file: ${match.source}` : "",
    match.line_number > 0 ? `line: ${match.line_number}` : "",
  ].filter(Boolean);

  const before = (match.context_before || []).join("\n");
  const line = matchText(match);
  const after = (match.context_after || []).join("\n");
  const body = [before, line, after].filter((part) => part !== "").join("\n");

  if (!metaParts.length) return body;
  return `${metaParts.join(" ")}\n\n${body}`;
}

export default function LogSearch({ reportId, initialKeyword = "", initialNode = "" }) {
  const [keyword, setKeyword] = useState(initialKeyword);
  const [regex, setRegex] = useState(false);
  const [severity, setSeverity] = useState("ALL");
  const [nodeFilter, setNodeFilter] = useState(initialNode);
  const [caseSensitive, setCaseSensitive] = useState(false);
  const [startTime, setStartTime] = useState("");
  const [endTime, setEndTime] = useState("");
  const [contextLines, setContextLines] = useState(2);
  const [results, setResults] = useState([]);
  const [total, setTotal] = useState(0);
  const [nodesSearched, setNodesSearched] = useState(0);
  const [truncated, setTruncated] = useState(false);
  const [searchMode, setSearchMode] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [expandedMatches, setExpandedMatches] = useState(new Set());
  const [copiedMatchIdx, setCopiedMatchIdx] = useState(null);
  const [searched, setSearched] = useState(false);
  const [query, setQuery] = useState(null);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(DEFAULT_PAGE_SIZE);
  const [serverPaged, setServerPaged] = useState(true);
  const [maxWindow, setMaxWindow] = useState(null);
  const inputRef = useRef(null);
  const copyResetRef = useRef(null);
  useEffect(() => () => clearTimeout(copyResetRef.current), []);
  const requestRef = useRef(0);
  // Prefill values last applied, so a parent re-render with the same props does not re-seed.
  const seededRef = useRef({ keyword: initialKeyword, node: initialNode });
  // Set when a prefill should run a search on the next render (mount or new deep link).
  const autoSearchRef = useRef(Boolean(initialKeyword.trim()));

  // Drop prior report matches as soon as reportId changes so Log Search never
  // paints report A's hits under report B's URL. Any in-flight request for the
  // previous report is ignored by the requestRef guard, so clear loading here.
  useEffect(() => {
    setLoading(false);
    setResults([]);
    setTotal(0);
    setNodesSearched(0);
    setTruncated(false);
    setSearchMode(null);
    setExpandedMatches(new Set());
    setError(null);
    setSearched(false);
    setCopiedMatchIdx(null);
    setQuery(null);
    setPage(1);
    setServerPaged(true);
    setMaxWindow(null);
    requestRef.current += 1;
  }, [reportId]);

  const fetchPage = useCallback(async (params, targetPage, size) => {
    const requestId = ++requestRef.current;
    setLoading(true);
    setExpandedMatches(new Set());
    setError(null);

    try {
      let res = await searchReportLogs(reportId, { ...params, max_results: size, offset: (targetPage - 1) * size });
      let data = res.data || {};
      const paged = data.offset !== undefined && data.offset !== null;
      // Backends that ignore `offset` only return the first window; fetch as
      // many as they allow and page through them client-side instead.
      if (!paged && data.truncated && size < LEGACY_MAX_RESULTS) {
        res = await searchReportLogs(reportId, { ...params, max_results: LEGACY_MAX_RESULTS });
        data = res.data || {};
      }
      if (requestId !== requestRef.current) return;

      setResults(data.matches || []);
      setTotal(data.total || 0);
      setNodesSearched(data.nodes_searched || 0);
      setTruncated(data.truncated || false);
      setSearchMode(data.search_mode || null);
      setServerPaged(paged);
      setMaxWindow(typeof data.max_window === "number" ? data.max_window : null);
      setPage(paged ? targetPage : 1);
      setPageSize(size);
    } catch (err) {
      if (requestId !== requestRef.current) return;
      const message =
        err?.response?.data?.message ||
        err?.response?.data?.detail?.message ||
        err?.message ||
        "Log search failed";
      setError(message);
      toast.error(message);
      setResults([]);
      setTotal(0);
      setSearchMode(null);
    }
    if (requestId === requestRef.current) setLoading(false);
  }, [reportId]);

  const doSearch = useCallback(async (e) => {
    if (e) e.preventDefault();
    if (!keyword.trim()) return;

    setSearched(true);
    const params = {
      keyword: keyword.trim(),
      regex,
      case_sensitive: caseSensitive,
    };
    if (severity !== "ALL") params.severity = severity;
    if (nodeFilter.trim()) params.node = nodeFilter.trim();
    if (startTime) params.start = new Date(startTime).toISOString();
    if (endTime) params.end = new Date(endTime).toISOString();
    params.context_lines = contextLines;

    setQuery(params);
    await fetchPage(params, 1, pageSize);
  }, [fetchPage, pageSize, keyword, regex, severity, caseSensitive, nodeFilter, startTime, endTime, contextLines]);

  const changePage = (nextPage) => {
    if (serverPaged && query) fetchPage(query, nextPage, pageSize);
    else setPage(nextPage);
  };

  const changePageSize = (size) => {
    if (serverPaged && query) {
      fetchPage(query, 1, size);
    } else {
      setPageSize(size);
      setPage(1);
    }
  };

  const browsableTotal = serverPaged ? Math.min(total, maxWindow ?? total) : results.length;
  const pageStart = (page - 1) * pageSize;
  const visibleResults = serverPaged ? results : results.slice(pageStart, pageStart + pageSize);
  const windowExceeded = serverPaged && maxWindow != null && total > maxWindow;
  const legacyTruncated = !serverPaged && truncated && total > results.length;

  // Re-seed the inputs when the investigation deep-link changes while mounted.
  useEffect(() => {
    if (initialKeyword === seededRef.current.keyword && initialNode === seededRef.current.node) return;
    seededRef.current = { keyword: initialKeyword, node: initialNode };
    setKeyword(initialKeyword);
    setNodeFilter(initialNode);
    autoSearchRef.current = Boolean(initialKeyword.trim());
  }, [initialKeyword, initialNode]);

  // Run the pre-filled search once the seeded keyword/node are in state.
  useEffect(() => {
    if (!autoSearchRef.current) return;
    autoSearchRef.current = false;
    doSearch();
  }, [doSearch]);

  const toggleExpand = (idx) => {
    setExpandedMatches((prev) => {
      const next = new Set(prev);
      if (next.has(idx)) next.delete(idx);
      else next.add(idx);
      return next;
    });
  };

  const copyMatch = useCallback(async (match, idx) => {
    const text = formatMatchBlock(match);
    if (!text) {
      toast.error("Nothing to copy");
      return;
    }
    try {
      await copyTextToClipboard(text);
      setCopiedMatchIdx(idx);
      if (copyResetRef.current) clearTimeout(copyResetRef.current);
      copyResetRef.current = setTimeout(() => setCopiedMatchIdx(null), 2000);
      toast.success("Log block copied");
    } catch {
      toast.error("Copy failed — check browser clipboard permissions");
    }
  }, []);

  const highlightText = (text) => {
    if (!text || !keyword) return text;
    try {
      const pattern = new RegExp(
        regex ? keyword : keyword.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"),
        caseSensitive ? "g" : "gi"
      );
      const parts = text.split(pattern);
      const matches = text.match(pattern) || [];
      return parts.flatMap((part, i) => [
        part,
        matches[i] ? (
          <mark key={i} style={{ backgroundColor: "#FFD54F", color: "#000", padding: "0 2px", borderRadius: "2px" }}>
            {matches[i]}
          </mark>
        ) : null,
      ]);
    } catch {
      return text;
    }
  };

  const sevColor = (sev) => {
    switch ((sev || "").toUpperCase()) {
      case "ERROR": return "#D32F2F";
      case "FATAL": return "#B71C1C";
      case "WARN": case "WARNING": return "#F57C00";
      case "DEBUG": return "#78909C";
      default: return "#558B2F";
    }
  };

  const exportResults = () => {
    const lines = results.map((m) => formatMatchBlock(m)).join("\n\n---\n\n");

    const blob = new Blob([lines], { type: "text/plain" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `log-search-${keyword.replace(/[^a-z0-9]/gi, "_")}-${Date.now()}.txt`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="ss-card">
      <div className="flex items-center justify-between mb-4">
        <div>
          <div className="flex items-center gap-1">
            <h2 className="text-lg font-bold flex items-center gap-2">
              <Search size={20} style={{ color: "var(--ss-purple)" }} />
              Tracelog Search
            </h2>
            <InfoHint label="log search" content="Searches tracelogs across report nodes. Raw mode includes surrounding lines when extracted files were retained; parsed mode searches the bounded log index." />
          </div>
          <p className="text-xs mt-1" style={{ color: "var(--ss-mid-gray)" }}>
            Search across all nodes' tracelogs — supports plain text and regex
          </p>
        </div>
        {results.length > 0 && (
          <Button variant="outline" size="sm" onClick={exportResults} className="flex items-center gap-1">
            <Download size={14} /> Export
          </Button>
        )}
      </div>

      <form onSubmit={doSearch} className="space-y-3">
        <div className="flex gap-2">
          <div className="flex-1 relative">
            <Input
              ref={inputRef}
              value={keyword}
              onChange={(e) => setKeyword(e.target.value)}
              placeholder="Search keyword or regex... (e.g., 'OOM killed', 'error.*timeout')"
              className="pr-10 font-mono text-sm"
              data-testid="log-search-input"
              spellCheck={false}
            />
            <Search size={16} className="absolute right-3 top-1/2 -translate-y-1/2" style={{ color: "var(--ss-mid-gray)" }} />
          </div>
          <Button type="submit" disabled={loading || !keyword.trim()} style={{ background: "#820DDF" }}>
            {loading ? "Searching..." : "Search"}
          </Button>
        </div>

        <div className="flex flex-wrap items-center gap-3 text-xs">
          <label className="flex items-center gap-1.5 cursor-pointer select-none">
            <input
              type="checkbox"
              checked={regex}
              onChange={(e) => setRegex(e.target.checked)}
              className="accent-purple-600"
            />
            <RegexIcon size={14} /> Regex
          </label>

          <label className="flex items-center gap-1.5 cursor-pointer select-none">
            <input
              type="checkbox"
              checked={caseSensitive}
              onChange={(e) => setCaseSensitive(e.target.checked)}
              className="accent-purple-600"
            />
            Case sensitive
          </label>

          <div className="flex items-center gap-1">
            <Filter size={12} style={{ color: "var(--ss-mid-gray)" }} />
            <span className="text-gray-500">Severity:</span>
            <div className="flex gap-1">
              {SEVERITIES.map((s) => (
                <button
                  key={s}
                  type="button"
                  onClick={() => setSeverity(s)}
                  className={`px-2 py-0.5 rounded text-[11px] font-semibold transition-colors ${
                    severity === s
                      ? "text-white"
                      : "bg-gray-100 text-gray-600 hover:bg-gray-200"
                  }`}
                  style={severity === s ? { background: sevColor(s) } : {}}
                >
                  {s}
                </button>
              ))}
            </div>
          </div>

          <Input
            value={nodeFilter}
            onChange={(e) => setNodeFilter(e.target.value)}
            placeholder="Node prefix filter"
            className="h-7 w-40 text-xs font-mono"
          />
          <label className="flex items-center gap-1">
            <span className="text-gray-500">From:</span>
            <Input type="datetime-local" value={startTime} onChange={(e) => setStartTime(e.target.value)} className="h-7 w-44 text-xs" aria-label="Search start time" />
          </label>
          <label className="flex items-center gap-1">
            <span className="text-gray-500">To:</span>
            <Input type="datetime-local" value={endTime} onChange={(e) => setEndTime(e.target.value)} className="h-7 w-44 text-xs" aria-label="Search end time" />
          </label>
          <label className="flex items-center gap-1">
            <span className="text-gray-500">Context:</span>
            <Input type="number" min="0" max="20" value={contextLines} onChange={(e) => setContextLines(Math.max(0, Math.min(20, Number(e.target.value) || 0)))} className="h-7 w-16 text-xs" aria-label="Context lines" />
          </label>
        </div>
      </form>

      {loading && (
        <div className="mt-6 text-center py-8">
          <div className="animate-spin mx-auto" style={{ width: 24, height: 24, border: "2px solid #e5e7eb", borderTopColor: "var(--ss-purple)", borderRadius: "50%" }} />
          <p className="text-sm mt-2" style={{ color: "var(--ss-mid-gray)" }}>Searching across all nodes...</p>
        </div>
      )}

      {error && !loading && (
        <div className="mt-4 text-sm text-red-600 border border-red-200 rounded p-3">{error}</div>
      )}

      {!loading && searched && total === 0 && !error && (
        <div className="mt-6 text-center py-8">
          <p className="text-sm font-medium">No matches found</p>
          <p className="text-xs mt-1" style={{ color: "var(--ss-mid-gray)" }}>
            Try a different keyword, enable regex, or adjust the severity filter
          </p>
        </div>
      )}

      {!loading && results.length > 0 && (
        <div className="mt-4">
          <div className="flex items-center justify-between mb-3 text-xs flex-wrap gap-2">
            <span style={{ color: "var(--ss-mid-gray)" }}>
              Found <strong className="text-gray-900">{total.toLocaleString()}</strong> matches across <strong className="text-gray-900">{nodesSearched}</strong> nodes
              {legacyTruncated && (
                <span data-testid="log-search-truncated-notice">
                  {" "}· Showing first {results.length.toLocaleString()} of {total.toLocaleString()} matches
                </span>
              )}
            </span>
            {searchMode && (
              <span
                className="px-2 py-0.5 rounded font-semibold uppercase tracking-wide"
                style={{
                  background: searchMode === "raw" ? "rgba(0,217,146,0.15)" : "rgba(130, 13, 223, 0.1)",
                  color: searchMode === "raw" ? "#00a86b" : "var(--ss-purple)",
                }}
              >
                {searchMode} mode{searchMode === "raw" ? " · context lines" : " · indexed logs"}
              </span>
            )}
          </div>

          {windowExceeded && (
            <p role="status" className="mb-3 text-xs font-medium" style={{ color: "var(--ss-warning)" }} data-testid="log-search-window-notice">
              {total.toLocaleString()} matches; the first {maxWindow.toLocaleString()} are browsable — narrow the search to see the rest.
            </p>
          )}

          <div className="space-y-1" data-testid="log-search-results">
            {visibleResults.map((match, localIdx) => {
              const idx = serverPaged ? localIdx : pageStart + localIdx;
              const isExpanded = expandedMatches.has(idx);
              const isCopied = copiedMatchIdx === idx;
              const blockText = formatMatchBlock(match);
              const hasContext = (match.context_before?.length > 0) || (match.context_after?.length > 0);

              return (
              <div
                key={idx}
                className="border rounded-lg overflow-hidden transition-colors hover:bg-gray-50"
                style={{ borderColor: "var(--ss-divider)" }}
                data-testid={`log-search-result-${idx}`}
              >
                <div className="flex items-center gap-1 px-2 py-2">
                  <button
                    type="button"
                    onClick={() => toggleExpand(idx)}
                    className="flex flex-1 min-w-0 items-start gap-3 text-left text-xs"
                    data-testid={`log-search-toggle-${idx}`}
                  >
                    <span
                      className="px-1.5 py-0.5 rounded font-bold text-white text-[10px] uppercase shrink-0"
                      style={{ background: sevColor(match.severity) }}
                    >
                      {match.severity || "INFO"}
                    </span>
                    <span className="font-mono text-gray-500 shrink-0" title={match.timestamp}>
                      {match.timestamp?.slice(0, 19) || ""}
                    </span>
                    <span className="font-mono text-gray-400 text-[10px] shrink-0 max-w-[160px] break-all">
                      {match.hostname || ""}
                    </span>
                    <span className="flex-1 min-w-0 whitespace-pre-wrap break-all font-mono" data-testid={`log-search-line-${idx}`}>
                      {highlightText(matchText(match))}
                    </span>
                    {isExpanded ? <ChevronUp size={14} className="shrink-0" /> : <ChevronDown size={14} className="shrink-0" />}
                  </button>
                  <button
                    type="button"
                    className="inline-flex h-7 items-center px-2 text-[10px] uppercase font-bold shrink-0 border bg-white hover:bg-zinc-50"
                    style={{ borderColor: "var(--ss-divider)" }}
                    onClick={() => copyMatch(match, idx)}
                    data-testid={`log-search-copy-${idx}`}
                    title="Copy full log line and context"
                  >
                    {isCopied ? <Check size={12} className="mr-1" /> : <Copy size={12} className="mr-1" />}
                    {isCopied ? "Copied" : "Copy"}
                  </button>
                </div>

                {isExpanded && (
                  <div className="px-3 pb-3 border-t" style={{ borderColor: "var(--ss-divider)" }} data-testid={`log-search-detail-${idx}`}>
                    <div className="flex flex-wrap items-center justify-between gap-2 mt-2 mb-2 text-[10px] text-gray-500">
                      <div className="flex flex-wrap gap-x-3 gap-y-1 font-mono">
                        {match.source && <span>File: {match.source}</span>}
                        {match.line_number > 0 && <span>Line: {match.line_number}</span>}
                        {hasContext && (
                          <span>
                            Context: {(match.context_before?.length || 0)} before · {(match.context_after?.length || 0)} after
                          </span>
                        )}
                      </div>
                      <span className="text-gray-400">Select text below or use Copy</span>
                    </div>
                    <pre
                      className="select-text max-h-[min(50vh,520px)] overflow-auto whitespace-pre-wrap break-all font-mono text-[11px] leading-relaxed rounded border p-3 bg-zinc-950 text-zinc-100"
                      style={{ borderColor: "var(--ss-divider)", scrollbarWidth: "thin" }}
                      data-testid={`log-search-block-${idx}`}
                    >
                      {blockText}
                    </pre>
                  </div>
                )}
              </div>
            );
            })}
          </div>

          <DataPagination
            page={page}
            pageSize={pageSize}
            total={browsableTotal}
            onPageChange={changePage}
            onPageSizeChange={changePageSize}
            pageSizeOptions={PAGE_SIZE_OPTIONS}
            itemLabel="matches"
            label="Search result pages"
            testIdPrefix="log-search"
            className="mt-2"
          />
        </div>
      )}
    </div>
  );
}
