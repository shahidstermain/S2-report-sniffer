import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import LogSearch, { formatMatchBlock } from "./LogSearch";
import * as api from "@/lib/api";

vi.mock("@/lib/api", () => ({
  searchReportLogs: vi.fn(),
}));

vi.mock("sonner", () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
  },
}));

const REPORT_ID = "d0000000-0000-0000-0000-000000000001";

const SAMPLE_MATCH = {
  timestamp: "2026-07-09 04:03:50.068",
  severity: "INFO",
  hostname: "node-a",
  source: "memsql_memsql.log",
  line_number: 42,
  line: "INFO: BottleGrpcClientRefreshTask: Thread 115105 (ntid 828, conn id -1): Run: Found existing Bottle Service GRPC client.",
  context_before: ["388802442292 2026-07-09 04:03:49.900 DEBUG: prior line"],
  context_after: ["388802442292 2026-07-09 04:03:50.200 DEBUG: following line"],
};

describe("formatMatchBlock", () => {
  it("includes metadata, match line, and context", () => {
    const text = formatMatchBlock(SAMPLE_MATCH);
    expect(text).toContain("[2026-07-09 04:03:50.068]");
    expect(text).toContain("file: memsql_memsql.log");
    expect(text).toContain("prior line");
    expect(text).toContain("BottleGrpcClientRefreshTask");
    expect(text).toContain("following line");
  });
});

describe("LogSearch result panel", () => {
  const writeText = vi.fn().mockResolvedValue(undefined);
  const execCommand = vi.fn().mockReturnValue(true);

  beforeEach(() => {
    writeText.mockClear();
    writeText.mockResolvedValue(undefined);
    execCommand.mockClear();
    execCommand.mockReturnValue(true);
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: { writeText },
    });
    document.execCommand = execCommand;
    vi.mocked(api.searchReportLogs).mockClear();
    vi.mocked(api.searchReportLogs).mockResolvedValue({
      data: {
        matches: [SAMPLE_MATCH],
        total: 1,
        nodes_searched: 1,
        truncated: false,
        search_mode: "raw",
      },
    });
  });

  it("shows full wrapped log block when expanded", async () => {
    const user = userEvent.setup();
    render(<LogSearch reportId={REPORT_ID} />);

    await user.type(screen.getByTestId("log-search-input"), "BottleGrpc");
    await user.click(screen.getByRole("button", { name: "Search" }));

    await waitFor(() => {
      expect(screen.getByTestId("log-search-result-0")).toBeInTheDocument();
    });

    await user.click(screen.getByTestId("log-search-toggle-0"));

    const block = screen.getByTestId("log-search-block-0");
    expect(block).toHaveClass("whitespace-pre-wrap");
    expect(block.textContent).toContain("prior line");
    expect(block.textContent).toContain("following line");
    expect(block.textContent).toContain("BottleGrpcClientRefreshTask");
  });

  it("copies full log block in one tap without expanding", async () => {
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: undefined,
    });

    const user = userEvent.setup();
    render(<LogSearch reportId={REPORT_ID} />);

    await user.type(screen.getByTestId("log-search-input"), "BottleGrpc");
    await user.click(screen.getByRole("button", { name: "Search" }));

    await waitFor(() => {
      expect(screen.getByTestId("log-search-copy-0")).toBeInTheDocument();
    });

    await fireEvent.click(screen.getByTestId("log-search-copy-0"));

    await waitFor(() => {
      expect(screen.getByTestId("log-search-copy-0")).toHaveTextContent("Copied");
    });
  });

  it("sends timestamp and bounded context filters to the API", async () => {
    const user = userEvent.setup();
    render(<LogSearch reportId={REPORT_ID} />);

    await user.type(screen.getByTestId("log-search-input"), "timeout");
    fireEvent.change(screen.getByLabelText("Search start time"), {
      target: { value: "2026-07-09T04:00" },
    });
    fireEvent.change(screen.getByLabelText("Search end time"), {
      target: { value: "2026-07-09T05:00" },
    });
    fireEvent.change(screen.getByLabelText("Context lines"), {
      target: { value: "20" },
    });
    await user.click(screen.getByRole("button", { name: "Search" }));

    await waitFor(() => expect(api.searchReportLogs).toHaveBeenCalled());
    const [, params] = vi.mocked(api.searchReportLogs).mock.calls.at(-1);
    expect(params.start).toBe(new Date("2026-07-09T04:00").toISOString());
    expect(params.end).toBe(new Date("2026-07-09T05:00").toISOString());
    expect(params.context_lines).toBe(20);
  });

  it("clears prior matches when reportId changes", async () => {
    const user = userEvent.setup();
    const { rerender } = render(<LogSearch reportId={REPORT_ID} />);

    await user.type(screen.getByTestId("log-search-input"), "BottleGrpc");
    await user.click(screen.getByRole("button", { name: "Search" }));

    await waitFor(() => {
      expect(screen.getByTestId("log-search-result-0")).toBeInTheDocument();
    });

    rerender(<LogSearch reportId="e0000000-0000-0000-0000-000000000002" />);

    await waitFor(() => {
      expect(screen.queryByTestId("log-search-result-0")).not.toBeInTheDocument();
    });
  });
});

describe("LogSearch paging", () => {
  function makeMatches(count, start = 0) {
    return Array.from({ length: count }, (_, i) => ({
      ...SAMPLE_MATCH,
      context_before: [],
      context_after: [],
      line: `match number ${start + i}`,
    }));
  }

  beforeEach(() => {
    vi.mocked(api.searchReportLogs).mockReset();
  });

  async function runSearch(user) {
    await user.type(screen.getByTestId("log-search-input"), "match");
    await user.click(screen.getByRole("button", { name: "Search" }));
  }

  it("requests the next server page with an offset and discloses the browsable window", async () => {
    vi.mocked(api.searchReportLogs).mockImplementation(async (_id, params) => ({
      data: {
        matches: makeMatches(params.max_results, params.offset),
        total: 25000,
        nodes_searched: 3,
        truncated: true,
        search_mode: "raw",
        offset: params.offset,
        limit: params.max_results,
        max_window: 10000,
      },
    }));
    const user = userEvent.setup();
    render(<LogSearch reportId={REPORT_ID} />);
    await runSearch(user);

    expect(await screen.findByTestId("log-search-window-notice")).toHaveTextContent(
      "25,000 matches; the first 10,000 are browsable",
    );
    expect(api.searchReportLogs).toHaveBeenLastCalledWith(REPORT_ID, expect.objectContaining({ offset: 0, max_results: 100 }));
    expect(screen.getByTestId("log-search-range")).toHaveTextContent("Showing 1–100 of 10,000 matches");

    await user.click(screen.getByTestId("log-search-next-page"));
    await waitFor(() => {
      expect(api.searchReportLogs).toHaveBeenLastCalledWith(REPORT_ID, expect.objectContaining({ offset: 100, max_results: 100 }));
    });
    await waitFor(() => expect(screen.getByTestId("log-search-line-0")).toHaveTextContent("match number 100"));
    expect(screen.getByTestId("log-search-range")).toHaveTextContent("Showing 101–200 of 10,000 matches");

    await user.selectOptions(screen.getByTestId("log-search-page-size"), "500");
    await waitFor(() => {
      expect(api.searchReportLogs).toHaveBeenLastCalledWith(REPORT_ID, expect.objectContaining({ offset: 0, max_results: 500 }));
    });
  });

  it("resets to page 1 when a new search is submitted", async () => {
    vi.mocked(api.searchReportLogs).mockImplementation(async (_id, params) => ({
      data: { matches: makeMatches(params.max_results, params.offset), total: 300, nodes_searched: 1, offset: params.offset, max_window: 10000 },
    }));
    const user = userEvent.setup();
    render(<LogSearch reportId={REPORT_ID} />);
    await runSearch(user);
    await user.click(await screen.findByTestId("log-search-next-page"));
    await waitFor(() => expect(api.searchReportLogs).toHaveBeenLastCalledWith(REPORT_ID, expect.objectContaining({ offset: 100 })));
    await user.click(await screen.findByRole("button", { name: "Search" }));
    await waitFor(() => expect(api.searchReportLogs).toHaveBeenLastCalledWith(REPORT_ID, expect.objectContaining({ offset: 0 })));
    expect(screen.queryByTestId("log-search-window-notice")).not.toBeInTheDocument();
  });

  it("falls back to client-side paging when the backend ignores offset", async () => {
    vi.mocked(api.searchReportLogs).mockImplementation(async (_id, params) => ({
      data: { matches: makeMatches(Math.min(params.max_results, 2000)), total: 4500, nodes_searched: 2, truncated: true },
    }));
    const user = userEvent.setup();
    render(<LogSearch reportId={REPORT_ID} />);
    await runSearch(user);

    expect(await screen.findByTestId("log-search-truncated-notice")).toHaveTextContent("Showing first 2,000 of 4,500 matches");
    expect(api.searchReportLogs).toHaveBeenLastCalledWith(REPORT_ID, expect.objectContaining({ max_results: 2000 }));
    const callsBefore = vi.mocked(api.searchReportLogs).mock.calls.length;
    await user.click(screen.getByTestId("log-search-next-page"));
    expect(await screen.findByTestId("log-search-line-100")).toHaveTextContent("match number 100");
    expect(api.searchReportLogs).toHaveBeenCalledTimes(callsBefore);
  });

  it("shows the full matched line without truncation", async () => {
    const longLine = `ERROR: ${"x".repeat(400)} tail-marker`;
    vi.mocked(api.searchReportLogs).mockResolvedValue({
      data: { matches: [{ ...SAMPLE_MATCH, line: longLine }], total: 1, nodes_searched: 1, offset: 0 },
    });
    const user = userEvent.setup();
    render(<LogSearch reportId={REPORT_ID} />);
    await runSearch(user);
    const line = await screen.findByTestId("log-search-line-0");
    expect(line).toHaveClass("whitespace-pre-wrap");
    expect(line.textContent).toContain("tail-marker");
  });
});

describe("LogSearch request guard and deep-link prefill", () => {
  beforeEach(() => {
    vi.mocked(api.searchReportLogs).mockReset();
  });

  it("ignores a late response from the previous report and clears loading", async () => {
    let resolveFirst;
    vi.mocked(api.searchReportLogs).mockImplementationOnce(
      () => new Promise((resolve) => { resolveFirst = resolve; }),
    );
    const user = userEvent.setup();
    const { rerender } = render(<LogSearch reportId={REPORT_ID} />);

    await user.type(screen.getByTestId("log-search-input"), "BottleGrpc");
    await user.click(screen.getByRole("button", { name: "Search" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Searching..." })).toBeInTheDocument());

    rerender(<LogSearch reportId="e0000000-0000-0000-0000-000000000002" />);
    resolveFirst({
      data: { matches: [SAMPLE_MATCH], total: 1, nodes_searched: 1, truncated: false, search_mode: "raw", offset: 0 },
    });

    await waitFor(() => expect(screen.getByRole("button", { name: "Search" })).toBeEnabled());
    expect(screen.queryByTestId("log-search-result-0")).not.toBeInTheDocument();
  });

  it("re-seeds the keyword and searches when the deep-link prefill changes while mounted", async () => {
    vi.mocked(api.searchReportLogs).mockResolvedValue({
      data: { matches: [], total: 0, nodes_searched: 0, truncated: false, search_mode: "raw", offset: 0 },
    });
    const { rerender } = render(<LogSearch reportId={REPORT_ID} initialKeyword="first" />);

    await waitFor(() => expect(api.searchReportLogs).toHaveBeenCalledWith(
      REPORT_ID,
      expect.objectContaining({ keyword: "first" }),
    ));

    rerender(<LogSearch reportId={REPORT_ID} initialKeyword="second" />);

    await waitFor(() => expect(api.searchReportLogs).toHaveBeenLastCalledWith(
      REPORT_ID,
      expect.objectContaining({ keyword: "second" }),
    ));
    expect(screen.getByTestId("log-search-input")).toHaveValue("second");
  });
});
