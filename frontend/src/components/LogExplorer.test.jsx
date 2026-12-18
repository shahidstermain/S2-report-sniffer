import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import LogExplorer from "./LogExplorer";
import * as api from "@/lib/api";

vi.mock("@/lib/api", () => ({
  getReportLogs: vi.fn(),
}));

const REPORT_ID = "d0000000-0000-0000-0000-000000000001";

function mockLogsPage(page, totalPages = 50) {
  vi.mocked(api.getReportLogs).mockImplementation(async (_id, params) => ({
    data: {
      logs: [
        {
          timestamp: "2024-01-01 00:00:00",
          severity: "INFO",
          hostname: "node-a",
          role: "LEAF",
          message: `page ${params.page} entry`,
        },
      ],
      total: totalPages * 100,
      page: params.page,
      total_pages: totalPages,
      log_summary: { per_node: { "node-a": {} }, severity_counts: {} },
    },
  }));
}

describe("LogExplorer pagination", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockLogsPage(1);
  });

  it("renders go-to page controls when logs are paginated", async () => {
    render(<LogExplorer reportId={REPORT_ID} />);

    await waitFor(() => {
      expect(screen.getByTestId("log-go-to-page-input")).toBeInTheDocument();
    });
    expect(screen.getByTestId("log-first-page")).toBeInTheDocument();
    expect(screen.getByTestId("log-last-page")).toBeInTheDocument();
    expect(screen.getByTestId("log-range")).toHaveTextContent("Showing 1–100 of 5,000 entries");
  });

  it("jumps to a specific page via go-to input", async () => {
    const user = userEvent.setup();
    render(<LogExplorer reportId={REPORT_ID} />);

    await waitFor(() => {
      expect(screen.getByTestId("log-go-to-page-input")).toHaveValue("1");
    });

    const input = screen.getByTestId("log-go-to-page-input");
    await user.clear(input);
    await user.type(input, "37");
    await user.click(screen.getByTestId("log-go-to-page-button"));

    await waitFor(() => {
      expect(api.getReportLogs).toHaveBeenCalledWith(
        REPORT_ID,
        expect.objectContaining({ page: 37 })
      );
    });
  });

  it("jumps to last page via Last button", async () => {
    const user = userEvent.setup();
    render(<LogExplorer reportId={REPORT_ID} />);

    await waitFor(() => {
      expect(screen.getByTestId("log-last-page")).toBeEnabled();
    });

    await user.click(screen.getByTestId("log-last-page"));

    await waitFor(() => {
      expect(api.getReportLogs).toHaveBeenCalledWith(
        REPORT_ID,
        expect.objectContaining({ page: 50 })
      );
    });
  });

  it("clamps out-of-range go-to page to valid bounds", async () => {
    const user = userEvent.setup();
    render(<LogExplorer reportId={REPORT_ID} />);

    await waitFor(() => {
      expect(screen.getByTestId("log-go-to-page-input")).toBeInTheDocument();
    });

    const input = screen.getByTestId("log-go-to-page-input");
    await user.clear(input);
    await user.type(input, "99");
    fireEvent.submit(input.closest("form"));

    await waitFor(() => {
      expect(api.getReportLogs).toHaveBeenCalledWith(
        REPORT_ID,
        expect.objectContaining({ page: 50 })
      );
    });
  });

  it("refetches and clears prior rows when reportId changes", async () => {
    const reportB = "d0000000-0000-0000-0000-000000000002";
    vi.mocked(api.getReportLogs).mockImplementation(async (id) => ({
      data: {
        logs: [
          {
            timestamp: "2024-01-01 00:00:00",
            severity: "INFO",
            hostname: "node-a",
            role: "LEAF",
            message: id === REPORT_ID ? "logs for report A" : "logs for report B",
          },
        ],
        total: 1,
        page: 1,
        total_pages: 1,
        log_summary: { per_node: { "node-a": {} }, severity_counts: {} },
      },
    }));

    const { rerender } = render(<LogExplorer reportId={REPORT_ID} />);
    await waitFor(() => {
      expect(screen.getByText("logs for report A")).toBeInTheDocument();
    });

    rerender(<LogExplorer reportId={reportB} />);
    await waitFor(() => {
      expect(screen.queryByText("logs for report A")).not.toBeInTheDocument();
    });
    await waitFor(() => {
      expect(screen.getByText("logs for report B")).toBeInTheDocument();
    });
    expect(api.getReportLogs).toHaveBeenCalledWith(
      reportB,
      expect.objectContaining({ page: 1 }),
    );
  });
});

it("offers every node, including colocated engines, when a filter returns no entries", async () => {
  const user = userEvent.setup();
  const nodes = [{ hostname: "db-1", role: "MA", port: "3306" }, { hostname: "db-1", role: "LEAF", port: "3307" }];
  api.getReportLogs.mockResolvedValue({ data: { logs: [], total: 0, log_nodes: nodes } });
  render(<LogExplorer reportId={REPORT_ID} />);
  const select = await screen.findByRole("combobox", { name: "Node" });
  const option = await screen.findByRole("option", { name: "db-1:3306 (MA)" });
  await user.selectOptions(select, option);
  expect(api.getReportLogs).toHaveBeenLastCalledWith(REPORT_ID, expect.objectContaining({
    page: 1, node: "db-1", node_exact: true, node_role: "MA", node_port: "3306",
  }));
  expect(await screen.findByText("No tracelog entries match these filters.")).toBeInTheDocument();
  expect(screen.getAllByRole("option")).toHaveLength(3);
  await user.selectOptions(select, "");
  expect(api.getReportLogs).toHaveBeenLastCalledWith(REPORT_ID, { page: 1, page_size: 100 });
});

describe("LogExplorer page size and sampling disclosure", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("sends the selected page size and resets to page 1", async () => {
    const user = userEvent.setup();
    mockLogsPage(1);
    render(<LogExplorer reportId={REPORT_ID} />);
    await user.click(await screen.findByTestId("log-next-page"));
    await waitFor(() => {
      expect(api.getReportLogs).toHaveBeenLastCalledWith(REPORT_ID, expect.objectContaining({ page: 2, page_size: 100 }));
    });
    await user.selectOptions(await screen.findByTestId("log-page-size"), "500");
    await waitFor(() => {
      expect(api.getReportLogs).toHaveBeenLastCalledWith(REPORT_ID, expect.objectContaining({ page: 1, page_size: 500 }));
    });
  });

  it("discloses sampling when the legacy index holds fewer entries than were parsed", async () => {
    api.getReportLogs.mockResolvedValue({
      data: {
        logs: [{ timestamp: "2024-01-01 00:00:00", severity: "INFO", hostname: "node-a", role: "LEAF", message: "x" }],
        total: 5000,
        timeline_indexed: false,
        log_summary: { parse_total: 120000, indexed_note: "Re-import to index every entry" },
      },
    });
    render(<LogExplorer reportId={REPORT_ID} />);
    const notice = await screen.findByTestId("log-sample-notice");
    expect(notice).toHaveTextContent("Showing 5,000 sampled of 120,000 parsed tracelog entries");
    expect(notice).toHaveTextContent("Re-import to index every entry");
    expect(screen.getByTestId("log-range")).toHaveTextContent("sampled of 120,000");
  });

  it("shows no sampling notice when parse_total is absent", async () => {
    api.getReportLogs.mockResolvedValue({
      data: { logs: [{ timestamp: "t", severity: "INFO", hostname: "h", role: "LEAF", message: "x" }], total: 1, timeline_indexed: false, log_summary: {} },
    });
    render(<LogExplorer reportId={REPORT_ID} />);
    await screen.findByText("x");
    expect(screen.queryByTestId("log-sample-notice")).not.toBeInTheDocument();
  });

  it("shows the full host:port without truncation", async () => {
    api.getReportLogs.mockResolvedValue({
      data: { logs: [{ timestamp: "t", severity: "INFO", hostname: "very-long-hostname.internal.example.com", node_port: 3307, role: "LEAF", message: "x" }], total: 1 },
    });
    render(<LogExplorer reportId={REPORT_ID} />);
    expect(await screen.findByText(/very-long-hostname\.internal\.example\.com:3307/)).toBeInTheDocument();
  });
});
