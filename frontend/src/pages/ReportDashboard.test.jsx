import { beforeEach, describe, expect, test, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router-dom";

import { toast } from "sonner";

import ReportDashboard from "./ReportDashboard";
import {
  exportReportHtml,
  exportReportMarkdown,
  getReportOverview,
  getReportStatus,
  getGleanStatus,
  listAllReports,
} from "@/lib/api";

vi.mock("@/lib/api", () => ({
  exportReportHtml: vi.fn(),
  exportReportMarkdown: vi.fn(),
  extractReplacedReportId: (err) => {
    const data = err?.response?.data;
    const detail = data?.detail && typeof data.detail === "object" ? data.detail : data;
    return detail?.code === "report_replaced" ? detail.replaced_by : null;
  },
  getGleanStatus: vi.fn().mockResolvedValue({ data: { enabled: false } }),
  getReportOverview: vi.fn(),
  getReportStatus: vi.fn(),
  listAllReports: vi.fn(),
  onReportReplaced: vi.fn(() => () => {}),
}));

vi.mock("sonner", () => ({
  toast: { error: vi.fn(), success: vi.fn(), info: vi.fn() },
}));

vi.mock("@/components/ClusterOverview", () => ({ default: () => <div>Overview content</div> }));
vi.mock("@/components/NodeHealth", () => ({ default: () => <div>Nodes content</div> }));
vi.mock("@/components/StorageDistribution", () => ({ default: () => <div>Storage content</div> }));
vi.mock("@/components/WorkloadQueries", () => ({ default: () => <div>Queries content</div> }));
vi.mock("@/components/LogExplorer", () => ({ default: () => <div>Logs content</div> }));
vi.mock("@/components/LogSearch", () => ({ default: () => <div>Search content</div> }));
vi.mock("@/components/Recommendations", () => ({ default: () => <div>Issues content</div> }));
vi.mock("@/components/ClusterReportAnalysis", () => ({ default: () => <div>Cluster report analysis</div> }));
vi.mock("@/components/ConfigHealth", () => ({ default: () => <div>Config content</div> }));
vi.mock("@/components/InsightsPanel", () => ({ default: () => <div>Insights content</div> }));
vi.mock("@/components/ChartsDashboard", () => ({ default: () => <div>Charts content</div> }));
vi.mock("@/components/DiagnosticsDashboard", () => ({ default: () => <div>Diagnostics content</div> }));
vi.mock("@/components/DiskIntelligence", () => ({ default: () => <div>Disk content</div> }));

function renderDashboard(path) {
  const router = createMemoryRouter(
    [{ path: "/report/:reportId/*", element: <ReportDashboard /> }],
    { initialEntries: [path] },
  );
  render(<RouterProvider router={router} />);
  return router;
}

describe("ReportDashboard", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    getReportStatus.mockResolvedValue({
      data: { status: "ready", detected_format: "zip" },
    });
    getReportOverview.mockResolvedValue({
      data: {
        report_name: "Anonymized Report",
        health_score: "healthy",
        privacy: { anonymized: true },
        cluster_overview: { total_nodes: 1, leaves: 1, aggregators: 0 },
        recommendations: [],
      },
    });
    exportReportMarkdown.mockResolvedValue({ data: new Blob(["markdown"]) });
    exportReportHtml.mockResolvedValue({ data: new Blob(["html"]) });
  });

  test("opens Logs on the timeline and preserves the dedicated search link", async () => {
    const router = renderDashboard("/report/report-1/logs");
    expect(await screen.findByText("Logs content")).toBeInTheDocument();
    await router.navigate("/report/report-1/log-search");
    expect(await screen.findByText("Search content")).toBeInTheDocument();
    await router.navigate("/report/report-1/logs");
    expect(await screen.findByText("Logs content")).toBeInTheDocument();
  });

  test("shows the Cluster Report analysis above the existing Issues list", async () => {
    renderDashboard("/report/report-1/recommendations");

    const analysis = await screen.findByText("Cluster report analysis");
    const issues = await screen.findByText("Issues content");
    expect(analysis.compareDocumentPosition(issues) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  test("renders ready report export controls without crashing", async () => {
    renderDashboard("/report/report-1/overview");

    await waitFor(() => expect(getReportOverview).toHaveBeenCalledWith("report-1"));
    expect(screen.getByRole("button", { name: "Markdown" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "HTML" })).toBeInTheDocument();
  });

  test("exposes tour availability and report summary target", async () => {
    getReportOverview.mockResolvedValueOnce({
      data: {
        report_name: "Cluster Report",
        status: "ready",
        health_score: 70,
        privacy: { anonymized: true },
        capabilities: {
          features: {
            overview: { available: true },
            storage: { available: false, reason: "No disk data" },
            recommendations: { available: true },
          },
        },
        cluster_overview: { total_nodes: 4, leaves: 3, aggregators: 1 },
        recommendations: [],
      },
    });

    renderDashboard("/report/report-1/overview");

    await waitFor(() => expect(getReportOverview).toHaveBeenCalledWith("report-1"));
    expect(screen.getByTestId("tab-storage")).toHaveAttribute(
      "data-guide-available",
      "false",
    );
    expect(
      document.querySelectorAll('[data-guide-id="dashboard.summary"]'),
    ).toHaveLength(1);
  });

  test("clears prior report overview when reportId changes", async () => {
    getReportOverview
      .mockResolvedValueOnce({
        data: {
          report_name: "Report Alpha",
          health_score: "healthy",
          privacy: { anonymized: true },
          cluster_overview: { total_nodes: 3, leaves: 2, aggregators: 1, version: "8.0" },
          recommendations: [],
        },
      })
      .mockResolvedValueOnce({
        data: {
          report_name: "Report Beta",
          health_score: "warning",
          privacy: { anonymized: true },
          cluster_overview: { total_nodes: 1, leaves: 1, aggregators: 0, version: "8.1" },
          recommendations: [],
        },
      });

    const router = renderDashboard("/report/report-1/overview");

    await waitFor(() => expect(screen.getAllByText("Report Alpha").length).toBeGreaterThan(0));

    await router.navigate("/report/report-2/overview");

    // Prior overview must not remain painted under the new report URL.
    await waitFor(() => {
      expect(screen.queryAllByText("Report Alpha")).toHaveLength(0);
    });
    await waitFor(() => expect(getReportOverview).toHaveBeenCalledWith("report-2"));
    await waitFor(() => expect(screen.getAllByText("Report Beta").length).toBeGreaterThan(0));
  });

  test("marks the active section with aria-current and groups navigation", async () => {
    renderDashboard("/report/report-1/storage");
    expect(await screen.findByText("Storage content")).toBeInTheDocument();
    expect(screen.getByTestId("tab-storage")).toHaveAttribute("aria-current", "page");
    expect(screen.getByTestId("tab-overview")).not.toHaveAttribute("aria-current");
    const nav = screen.getByTestId("dashboard-tabs");
    for (const group of ["Triage", "Cluster", "Workload", "Tools"]) {
      expect(within(nav).getByText(group)).toBeInTheDocument();
    }
    const breadcrumb = screen.getByRole("navigation", { name: "Breadcrumb" });
    expect(within(breadcrumb).getByText("Storage")).toHaveAttribute("aria-current", "page");
  });

  test("g-chord keyboard shortcut jumps to a section", async () => {
    const router = renderDashboard("/report/report-1/overview");
    expect(await screen.findByText("Overview content")).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "g" });
    fireEvent.keyDown(window, { key: "i" });
    expect(await screen.findByText("Issues content")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/report/report-1/recommendations");
  });

  test("Cmd+K opens the command palette with sections and other ready reports", async () => {
    listAllReports.mockResolvedValue([
      { id: "report-1", report_name: "Anonymized Report", status: "ready" },
      { id: "report-2", report_name: "Other Cluster", status: "ready", version: "8.9.1", node_count: 3 },
      { id: "report-3", report_name: "Still Parsing", status: "processing" },
    ]);
    renderDashboard("/report/report-1/overview");
    expect(await screen.findByText("Overview content")).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "k", metaKey: true });
    const palette = await screen.findByTestId("command-palette");
    expect(within(palette).getByTestId("palette-section-logs")).toBeInTheDocument();
    expect(await within(palette).findByText("Other Cluster")).toBeInTheDocument();
    expect(within(palette).queryByText("Still Parsing")).not.toBeInTheDocument();
  });

  test("summary strip shows unknown severity and dashes instead of invented values", async () => {
    getReportOverview.mockResolvedValueOnce({
      data: {
        report_name: "Sparse Report",
        health_score: null,
        privacy: {},
        cluster_overview: {},
      },
    });
    renderDashboard("/report/report-1/overview");
    const strip = await screen.findByTestId("report-summary-strip");
    expect(within(strip).getByTestId("summary-severity")).toHaveTextContent("unknown");
    expect(within(strip).getAllByText("—")).toHaveLength(3);
  });

  test("shows an error toast when a report export fails", async () => {
    exportReportMarkdown.mockRejectedValueOnce({ response: { data: { message: "Export backend unavailable" } } });
    renderDashboard("/report/report-1/overview");

    await waitFor(() => expect(getReportOverview).toHaveBeenCalledWith("report-1"));
    fireEvent.click(screen.getByRole("button", { name: "Markdown" }));

    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Export backend unavailable"));
  });

  test("sidebar health badge stays neutral when health is unknown", async () => {
    getReportOverview.mockResolvedValueOnce({
      data: {
        report_name: "Unscored Report",
        health_score: null,
        privacy: {},
        cluster_overview: {},
        recommendations: [],
      },
    });
    renderDashboard("/report/report-1/overview");

    const badge = await screen.findByTestId("health-badge");
    expect(badge).toHaveTextContent("unknown");
    expect(badge.className).not.toMatch(/badge-healthy/);
    expect(badge.className).not.toMatch(/badge-critical|badge-warning/);
  });

  test("auto-switches to the newer report when the open report is replaced", async () => {
    getReportStatus.mockRejectedValueOnce({
      response: {
        status: 404,
        data: { detail: { code: "report_replaced", replaced_by: "report-2" } },
      },
    });
    const router = renderDashboard("/report/report-1/recommendations");

    await waitFor(() => {
      expect(router.state.location.pathname).toBe("/report/report-2/recommendations");
    });
    expect(toast.info).toHaveBeenCalledWith("Switched to the newer analysis of this report");
  });

  test("shows a jump pill to Glean on Overview when Glean MCP is enabled", async () => {
    getGleanStatus.mockResolvedValueOnce({ data: { enabled: true } });
    const router = renderDashboard("/report/report-1/overview");

    const pill = await screen.findByTestId("overview-glean-jump");
    fireEvent.click(pill);
    await waitFor(() => {
      expect(router.state.location.pathname).toBe("/report/report-1/recommendations");
    });
  });
});
