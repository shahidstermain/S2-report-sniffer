import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import ConfigHealth from "./ConfigHealth";
import { getReportConfig } from "@/lib/api";

vi.mock("@/lib/api", () => ({
  getReportConfig: vi.fn(),
}));

const THP_REMEDIATION = "echo never > /sys/kernel/mm/transparent_hugepage/enabled";

function osCheck(overrides) {
  return {
    name: "Transparent Huge Pages",
    status: "pass",
    severity: "pass",
    detail: "detail text",
    doc_link: "https://docs.singlestore.com/example",
    remediation: THP_REMEDIATION,
    ...overrides,
  };
}

function mockChecks(checks) {
  getReportConfig.mockResolvedValue({
    data: { config_health: { os_checks: checks }, nodes: [], backup_history: [], users: [] },
  });
}

describe("ConfigHealth OS tuning statuses", () => {
  beforeEach(() => {
    getReportConfig.mockReset();
  });

  it("renders unknown as a neutral UNKNOWN badge without remediation or doc link", async () => {
    mockChecks([osCheck({ status: "unknown", severity: "unknown", detail: "THP collector unavailable; status unknown" })]);
    render(<ConfigHealth reportId="r1" />);

    const badge = await screen.findByTestId("status-badge-unknown");
    expect(badge).toHaveTextContent("UNKNOWN");
    expect(screen.queryByText("WARN")).not.toBeInTheDocument();
    expect(screen.queryByText("PASS")).not.toBeInTheDocument();
    expect(screen.getByTestId("status-icon-unknown")).toBeInTheDocument();
    expect(screen.getByTestId("os-check-0-not-assessed")).toHaveTextContent(/not present in report/i);
    expect(screen.queryByText(THP_REMEDIATION)).not.toBeInTheDocument();
    expect(screen.queryByText("Documentation")).not.toBeInTheDocument();
  });

  it("renders not_assessed as NOT ASSESSED and hides remediation", async () => {
    mockChecks([osCheck({ status: "not_assessed" })]);
    render(<ConfigHealth reportId="r1" />);

    expect(await screen.findByTestId("status-badge-unknown")).toHaveTextContent("NOT ASSESSED");
    expect(screen.queryByText("WARN")).not.toBeInTheDocument();
    expect(screen.queryByText(THP_REMEDIATION)).not.toBeInTheDocument();
  });

  it("shows neutral backup state when the collector is absent", async () => {
    getReportConfig.mockResolvedValue({
      data: {
        config_health: { os_checks: [] },
        nodes: [],
        backup_history: [],
        backup_collector_status: "absent",
        users: [],
      },
    });
    render(<ConfigHealth reportId="r1" />);

    await screen.findByText("Configuration & Security Health");
    fireEvent.click(screen.getByTestId("config-tab-backup"));
    expect(await screen.findByTestId("backup-not-assessed")).toHaveTextContent(/not assessed/i);
    expect(screen.queryByText(/configure regular backups immediately/i)).not.toBeInTheDocument();
  });

  it("compares successful backups by UTC time per database and overall, preserving the original text", async () => {
    const latest = "2026-01-02 09:45:00.123900";
    const backup = (DATABASE_NAME, START_TIMESTAMP, STATUS = "Success") => ({ DATABASE_NAME, START_TIMESTAMP, STATUS });
    getReportConfig.mockResolvedValue({ data: { backup_history: [
      backup("a", "2026-01-02T09:45:00.123100Z"),
      backup("a", latest),
      backup("a", "2026-01-02T11:30:00+02:00"),
      backup("a", "2026-01-03 00:00:00", "Failed"),
      backup("b", "2026-01-01T23:30:00-04:00"),
      backup("b", "2026-01-02 02:00:00"),
      backup("b", "unparseable"),
      backup("c", null),
    ] } });
    render(<ConfigHealth reportId="r1" />);
    fireEvent.click(await screen.findByTestId("config-tab-backup"));

    const table = within(screen.getByTestId("backup-table"));
    expect(table.getByRole("row", { name: /^a / })).toHaveTextContent(latest);
    expect(table.getByRole("row", { name: /^b / })).toHaveTextContent("2026-01-01T23:30:00-04:00");
    expect(table.getByRole("row", { name: /^c / })).toHaveTextContent(/unknown/i);
    expect(screen.getAllByText(latest)).toHaveLength(2);
  });

  it("keeps warn, fail, and pass behavior", async () => {
    mockChecks([
      osCheck({ name: "warn check", status: "warn" }),
      osCheck({ name: "fail check", status: "fail" }),
      osCheck({ name: "pass check", status: "pass" }),
    ]);
    render(<ConfigHealth reportId="r1" />);

    await waitFor(() => expect(screen.getByText("warn check")).toBeInTheDocument());
    expect(screen.getByText("WARN")).toBeInTheDocument();
    expect(screen.getByText("FAIL")).toBeInTheDocument();
    expect(screen.getByText("PASS")).toBeInTheDocument();
    expect(screen.queryByTestId("status-badge-unknown")).not.toBeInTheDocument();
    // Remediation shows for warn and fail only.
    expect(screen.getAllByText(THP_REMEDIATION)).toHaveLength(2);
  });
});
