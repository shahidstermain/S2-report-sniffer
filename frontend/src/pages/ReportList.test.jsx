import React from "react";
import { describe, test, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent, within } from "@testing-library/react";
import { BrowserRouter, MemoryRouter, Route, Routes } from "react-router-dom";
import ReportList from "./ReportList";
import { importReport, uploadReport } from "@/lib/api";
import { toast } from "sonner";

vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() } }));
const listReports = vi.fn().mockResolvedValue({ data: [] });

vi.mock("@/lib/api", () => ({
  listReports: (...args) => listReports(...args),
  listAllReports: (...args) => listReports(...args).then((res) => res.data),
  uploadReport: vi.fn(),
  importReport: vi.fn(),
  deleteReport: vi.fn(),
  compareReports: vi.fn(),
  getTelemetrySettings: vi.fn().mockResolvedValue({ data: { enabled: false, external_delivery: false } }),
  updateTelemetrySettings: vi.fn(),
  getGleanStatus: vi.fn().mockResolvedValue({ data: { enabled: false, configured: false, auth_mode: "bearer", auto_check: false, token_configured: false } }),
  updateGleanConfig: vi.fn(),
  saveGleanToken: vi.fn(),
  clearGleanToken: vi.fn(),
  testGleanConnection: vi.fn(),
}));
vi.mock("@/lib/utils-sdb", () => ({
  healthColor: vi.fn().mockReturnValue("green"),
  getHealthBucket: (r) => {
    const g = String(r?.health_grade || "").toUpperCase();
    if (g === "A" || g === "B") return "healthy";
    if (g === "C" || g === "D") return "warning";
    if (g === "F") return "critical";
    return "unknown";
  },
  getHealthScore: (v) => {
    const n = Number(v);
    if (!Number.isFinite(n)) return null;
    return Math.max(0, Math.min(100, Math.round(n)));
  },
  getHealthGrade: (r) => String(r?.health_grade || "").toUpperCase() || null,
}));
vi.mock("recharts", async (importOriginal) => {
  const actual = await importOriginal();
  return {
    ...actual,
    ResponsiveContainer: ({ children }) => <div>{children}</div>,
  };
});

describe('ReportList Component', () => {
  beforeEach(() => {
    listReports.mockReset();
    listReports.mockResolvedValue({ data: [] });
    toast.success.mockClear();
    toast.warning.mockClear();
    toast.error.mockClear();
  });

  test("renders backend-owned grade/score and clears fake missing file sizes", async () => {
    listReports.mockResolvedValueOnce({
      data: [
        {
          id: "11111111-1111-1111-1111-111111111111",
          report_name: "prod-a",
          status: "ready",
          health_score: 72,
          health_grade: "C",
          uploaded_at: "2026-07-14T08:00:00Z",
          detected_format: "tar.gz",
          file_size: null,
          diagnostics_ready: true,
        },
      ],
    });

    render(
      <BrowserRouter>
        <ReportList />
      </BrowserRouter>
    );

    const row = await screen.findByTestId("report-row-11111111-1111-1111-1111-111111111111");
    expect(within(row).getAllByText("C · 72").length).toBeGreaterThan(0);
    expect(within(row).getAllByText("—").length).toBeGreaterThan(0);
  });

  test("renders unknown health with a neutral report-table icon", async () => {
    listReports.mockResolvedValueOnce({
      data: [
        {
          id: "22222222-2222-4222-8222-222222222222",
          report_name: "unknown-health",
          status: "ready",
          health_score: null,
          health_grade: null,
          uploaded_at: "2026-07-14T08:00:00Z",
          detected_format: "zip",
          file_size: 1024,
        },
      ],
    });

    render(
      <BrowserRouter>
        <ReportList />
      </BrowserRouter>
    );

    const row = await screen.findByTestId(
      "report-row-22222222-2222-4222-8222-222222222222"
    );
    expect(within(row).getByText("unknown")).toBeInTheDocument();
    expect(row.querySelector(".lucide-circle-help")).toBeInTheDocument();
  });

  test('renders header and main sections', async () => {
    render(
      <BrowserRouter>
        <ReportList />
      </BrowserRouter>
    );
    expect(screen.getByTestId('app-logo')).toHaveClass('w-[120px]', 'sm:w-[150px]', 'shrink-0');
    expect(screen.getByTestId('app-title')).toHaveClass('hidden', 'sm:inline');
    expect(screen.getAllByText('Report Sniffer').length).toBeGreaterThan(0);
    // Use findByText because listReports is async
    expect(await screen.findByText('No reports uploaded yet')).toBeInTheDocument();
  });

  test('file input accepts all supported archive types', async () => {
    render(
      <BrowserRouter>
        <ReportList />
      </BrowserRouter>
    );

    const input = screen.getByTestId('file-input');
    expect(input).toHaveAttribute(
      'accept',
      '.zip,.tar,.tar.gz,.tgz,.gz,.log,.txt,.json,.tsv,.cnf,.conf,application/zip,application/x-tar,application/gzip,application/x-gzip,application/json,text/plain,application/octet-stream'
    );
    expect(screen.getByTestId('anonymize-toggle')).not.toBeChecked();
    expect(screen.getByText(/No report data leaves this machine/i)).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText('No reports uploaded yet')).toBeInTheDocument());
  });

  test("path imports do not anonymize unless the user opts in", async () => {
    importReport.mockResolvedValue({ data: {} });

    render(
      <BrowserRouter>
        <ReportList />
      </BrowserRouter>
    );

    expect(screen.getByTestId("anonymize-toggle")).not.toBeChecked();
    fireEvent.change(screen.getByTestId("import-path-input"), {
      target: { value: "/tmp/customer-report" },
    });
    fireEvent.click(screen.getByTestId("import-path-button"));

    await waitFor(() =>
      expect(importReport).toHaveBeenCalledWith(
        "/tmp/customer-report",
        { anonymize: false },
      ),
    );
  });

  test("passes the anonymization toggle to path imports when enabled", async () => {
    importReport.mockResolvedValue({ data: {} });

    render(
      <BrowserRouter>
        <ReportList />
      </BrowserRouter>
    );

    fireEvent.click(screen.getByTestId("anonymize-toggle"));
    fireEvent.change(screen.getByTestId("import-path-input"), {
      target: { value: "/tmp/customer-report" },
    });
    fireEvent.click(screen.getByTestId("import-path-button"));

    await waitFor(() =>
      expect(importReport).toHaveBeenCalledWith(
        "/tmp/customer-report",
        { anonymize: true },
      ),
    );
  });

  test("last 24h KPI applies a real time-window filter", async () => {
    listReports.mockResolvedValueOnce({
      data: [
        {
          id: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
          report_name: "recent",
          status: "ready",
          health_score: 90,
          health_grade: "A",
          uploaded_at: new Date(Date.now() - 2 * 60 * 60 * 1000).toISOString(),
          detected_format: "zip",
          file_size: 1024,
          diagnostics_ready: true,
        },
        {
          id: "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
          report_name: "older",
          status: "ready",
          health_score: 55,
          health_grade: "F",
          uploaded_at: new Date(Date.now() - 3 * 24 * 60 * 60 * 1000).toISOString(),
          detected_format: "zip",
          file_size: 1024,
          diagnostics_ready: true,
        },
      ],
    });

    render(
      <BrowserRouter>
        <ReportList />
      </BrowserRouter>
    );

    await screen.findByTestId("report-row-aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa");
    fireEvent.click(screen.getByTestId("kpi-last24h"));

    expect(screen.getByTestId("report-row-aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")).toBeInTheDocument();
  expect(screen.queryByTestId("report-row-bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")).not.toBeInTheDocument();
});

  test("paginates the report table so reports beyond the first page are reachable", async () => {
    const id = (n) => `00000000-0000-0000-0000-${String(n).padStart(12, "0")}`;
    listReports.mockResolvedValueOnce({
      data: Array.from({ length: 60 }, (_, i) => ({
        id: id(i + 1),
        report_name: `report-${i + 1}`,
        status: "ready",
        health_score: 90,
        health_grade: "A",
        uploaded_at: new Date(Date.UTC(2026, 0, 1, 0, 60 - i)).toISOString(),
        detected_format: "zip",
        file_size: 1024,
      })),
    });

    render(
      <BrowserRouter>
        <ReportList />
      </BrowserRouter>
    );

    await screen.findByTestId(`report-row-${id(1)}`);
    expect(screen.queryByTestId(`report-row-${id(55)}`)).not.toBeInTheDocument();
    expect(screen.getByTestId("reports-range")).toHaveTextContent("Showing 1–50 of 60 Cluster Reports");

    fireEvent.click(screen.getByTestId("reports-next-page"));
    expect(screen.getByTestId(`report-row-${id(55)}`)).toBeInTheDocument();
    expect(screen.getByTestId("reports-range")).toHaveTextContent("Showing 51–60 of 60 Cluster Reports");
  });

  test("filters and sorts the whole list before paging and returns to page 1 when they change", async () => {
    const id = (n) => `00000000-0000-0000-0000-${String(n).padStart(12, "0")}`;
    listReports.mockResolvedValueOnce({
      data: Array.from({ length: 60 }, (_, i) => ({
        id: id(i + 1),
        report_name: `report-${i + 1}`,
        status: "ready",
        health_score: 90,
        health_grade: "A",
        uploaded_at: new Date(Date.UTC(2026, 0, 1, 0, 60 - i)).toISOString(),
        detected_format: "zip",
        file_size: 1024,
      })),
    });

    render(
      <BrowserRouter>
        <ReportList />
      </BrowserRouter>
    );

    await screen.findByTestId(`report-row-${id(1)}`);
    fireEvent.click(screen.getByTestId("reports-next-page"));
    expect(screen.getByTestId("reports-range")).toHaveTextContent("Showing 51–60 of 60 Cluster Reports");

    // Sorting by name ascending puts report-1 first; the table returns to page 1.
    fireEvent.click(screen.getByTestId("sort-report_name"));
    expect(screen.getByTestId("reports-range")).toHaveTextContent("Showing 1–50 of 60 Cluster Reports");
    expect(screen.getByTestId(`report-row-${id(1)}`)).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("reports-next-page"));
    fireEvent.change(screen.getByTestId("search-input"), { target: { value: "report-5" } });
    // report-5 and report-50..59 match across both former pages.
    expect(screen.getByTestId("reports-range")).toHaveTextContent("Showing 1–11 of 11 Cluster Reports");
    expect(screen.getByTestId(`report-row-${id(5)}`)).toBeInTheDocument();
    expect(screen.getByTestId(`report-row-${id(59)}`)).toBeInTheDocument();
  });

  const twoReports = [
    {
      id: "cccccccc-cccc-4ccc-8ccc-cccccccccccc",
      report_name: "alpha-cluster",
      status: "ready",
      health_score: 90,
      health_grade: "A",
      uploaded_at: "2026-07-14T08:00:00Z",
      detected_format: "zip",
      file_size: 1024,
    },
    {
      id: "dddddddd-dddd-4ddd-8ddd-dddddddddddd",
      report_name: "zulu-cluster",
      status: "ready",
      health_score: 40,
      health_grade: "F",
      uploaded_at: "2026-07-15T08:00:00Z",
      detected_format: "zip",
      file_size: 2048,
    },
  ];

  test("sort headers are buttons that expose aria-sort", async () => {
    listReports.mockResolvedValueOnce({ data: twoReports });
    render(
      <BrowserRouter>
        <ReportList />
      </BrowserRouter>
    );
    await screen.findByTestId("report-row-cccccccc-cccc-4ccc-8ccc-cccccccccccc");
    const sortButton = screen.getByTestId("sort-report_name");
    expect(sortButton.tagName).toBe("BUTTON");
    fireEvent.click(sortButton);
    const header = sortButton.closest("th");
    expect(header).toHaveAttribute("aria-sort");
    expect(header.getAttribute("aria-sort")).not.toBe("none");
  });

  test("ready rows open with the keyboard", async () => {
    listReports.mockResolvedValueOnce({ data: twoReports });
    render(
      <MemoryRouter initialEntries={["/"]}>
        <Routes>
          <Route path="/" element={<ReportList />} />
          <Route path="/report/:reportId" element={<div>Dashboard opened</div>} />
        </Routes>
      </MemoryRouter>
    );
    const row = await screen.findByTestId("report-row-dddddddd-dddd-4ddd-8ddd-dddddddddddd");
    expect(row).toHaveAttribute("tabindex", "0");
    fireEvent.keyDown(row, { key: "Enter" });
    expect(await screen.findByText("Dashboard opened")).toBeInTheDocument();
  });

  test("slash focuses search and a non-matching query shows the filtered empty state", async () => {
    listReports.mockResolvedValueOnce({ data: twoReports });
    render(
      <BrowserRouter>
        <ReportList />
      </BrowserRouter>
    );
    await screen.findByTestId("report-row-cccccccc-cccc-4ccc-8ccc-cccccccccccc");
    fireEvent.keyDown(window, { key: "/" });
    const search = screen.getByTestId("search-input");
    expect(search).toHaveFocus();
    fireEvent.change(search, { target: { value: "no-such-cluster" } });
    expect(await screen.findByTestId("reports-filtered-empty")).toBeInTheDocument();
  });

  test("shows a retryable error state when the report list fails to load", async () => {
    listReports.mockRejectedValueOnce(new Error("boom"));
    render(
      <BrowserRouter>
        <ReportList />
      </BrowserRouter>
    );
    const panel = await screen.findByTestId("reports-error");
    expect(panel).toHaveAttribute("role", "alert");
    listReports.mockResolvedValueOnce({ data: twoReports });
    fireEvent.click(within(panel).getByRole("button", { name: /retry/i }));
    expect(
      await screen.findByTestId("report-row-cccccccc-cccc-4ccc-8ccc-cccccccccccc")
    ).toBeInTheDocument();
  });

  const EXISTING_ID = "cccccccc-cccc-4ccc-8ccc-cccccccccccc";
  const NEW_ID = "dddddddd-dddd-4ddd-8ddd-dddddddddddd";
  const duplicateResponse = (overrides = {}) => ({
    data: {
      id: NEW_ID,
      status: "processing",
      file_size: 10,
      detected_format: "zip",
      anonymized: false,
      duplicate_detected: true,
      duplicate_of: [
        { id: EXISTING_ID, report_name: "prod-report.zip", status: "ready", uploaded_at: "2026-07-14T08:00:00Z" },
      ],
      replace_duplicates: true,
      will_replace_duplicates: true,
      replaces_report_ids: [EXISTING_ID],
      message: "queued",
      ...overrides,
    },
  });

  test("uploading a duplicate Cluster Report toasts once and shows an inline replacement notice", async () => {
    uploadReport.mockResolvedValue(duplicateResponse());
    render(
      <BrowserRouter>
        <ReportList />
      </BrowserRouter>
    );

    const file = new File(["x"], "prod-report-again.zip", { type: "application/zip" });
    fireEvent.change(screen.getByTestId("file-input"), { target: { files: [file] } });

    const notice = await screen.findByTestId("duplicate-report-notice");
    expect(notice).toHaveAttribute("data-notice-kind", "replace");
    expect(notice).toHaveTextContent("This Cluster Report was already analyzed");
    expect(notice).toHaveTextContent("prod-report-again.zip");
    expect(notice).toHaveTextContent("1 existing analysis matches");
    expect(notice).toHaveTextContent("will be replaced once the new analysis is ready");
    expect(screen.getByTestId(`duplicate-existing-link-${EXISTING_ID}`)).toHaveAttribute(
      "href",
      `/report/${EXISTING_ID}`,
    );

    expect(toast.warning).toHaveBeenCalledTimes(1);
    const [title, opts] = toast.warning.mock.calls[0];
    expect(title).toBe("This Cluster Report was already analyzed");
    expect(opts.description).toContain("prod-report.zip (cccccccc)");
    expect(opts.description).toContain("will be replaced");
    expect(toast.success).not.toHaveBeenCalled();
  });

  test("duplicate notice updates when the new analysis is ready without a second toast", async () => {
    uploadReport.mockResolvedValue(duplicateResponse());
    listReports.mockResolvedValue({
      data: [{ id: NEW_ID, report_name: "prod-report-again.zip", status: "ready", uploaded_at: "2026-07-14T09:00:00Z" }],
    });
    render(
      <BrowserRouter>
        <ReportList />
      </BrowserRouter>
    );

    const file = new File(["x"], "prod-report-again.zip", { type: "application/zip" });
    fireEvent.change(screen.getByTestId("file-input"), { target: { files: [file] } });

    await waitFor(() =>
      expect(screen.getByTestId("duplicate-report-notice")).toHaveAttribute("data-notice-phase", "replaced"),
    );
    expect(screen.getByTestId("duplicate-report-notice-detail")).toHaveTextContent("was replaced by the new analysis");
    expect(toast.warning).toHaveBeenCalledTimes(1);
  });

  test("duplicate with replace_duplicates=false says it was already analyzed and links the existing report", async () => {
    importReport.mockResolvedValue(
      duplicateResponse({ replace_duplicates: false, will_replace_duplicates: false, replaces_report_ids: [] }),
    );
    render(
      <BrowserRouter>
        <ReportList />
      </BrowserRouter>
    );

    fireEvent.change(screen.getByTestId("import-path-input"), {
      target: { value: "/tmp/customer/prod-report.zip" },
    });
    fireEvent.click(screen.getByTestId("import-path-button"));

    const notice = await screen.findByTestId("duplicate-report-notice");
    expect(notice).toHaveAttribute("data-notice-kind", "kept");
    expect(notice).toHaveTextContent("prod-report.zip");
    expect(notice).toHaveTextContent("replace_duplicates=false");
    expect(notice).not.toHaveTextContent("will be replaced");
    expect(screen.getByTestId(`duplicate-existing-link-${EXISTING_ID}`)).toHaveAttribute(
      "href",
      `/report/${EXISTING_ID}`,
    );
    expect(toast.warning).toHaveBeenCalledTimes(1);
    expect(toast.warning.mock.calls[0][1].description).toContain("kept");
    // Stays on the list so the notice remains visible.
    expect(window.location.pathname).not.toContain("/diagnostics");
  });

  test("a new (non-duplicate) upload shows no duplicate notice", async () => {
    uploadReport.mockResolvedValue({
      data: {
        id: NEW_ID, status: "processing", file_size: 10, detected_format: "zip", anonymized: true,
        duplicate_detected: false, duplicate_of: [], replaces_report_ids: [], message: "queued",
      },
    });
    render(
      <BrowserRouter>
        <ReportList />
      </BrowserRouter>
    );
    const file = new File(["x"], "fresh.zip", { type: "application/zip" });
    fireEvent.change(screen.getByTestId("file-input"), { target: { files: [file] } });

    await waitFor(() => expect(toast.success).toHaveBeenCalledTimes(1));
    expect(screen.queryByTestId("duplicate-report-notice")).not.toBeInTheDocument();
    expect(toast.warning).not.toHaveBeenCalled();
  });
});
