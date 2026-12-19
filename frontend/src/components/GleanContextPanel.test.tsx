import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, test, vi } from "vitest";
import GleanContextPanel from "./GleanContextPanel";
import { enrichReportWithGlean, getGleanStatus } from "@/lib/api";

vi.mock("@/lib/api", () => ({
  enrichReportWithGlean: vi.fn(),
  getGleanStatus: vi.fn(),
}));

const enrich = vi.mocked(enrichReportWithGlean);
const gleanStatus = vi.mocked(getGleanStatus);

describe("GleanContextPanel", () => {
  beforeEach(() => {
    enrich.mockReset();
    gleanStatus.mockReset();
    gleanStatus.mockResolvedValue({
      data: { enabled: false, auth_mode: "bearer", auto_check: false, token_configured: false },
    } as never);
  });

  test("shows the live context badge", () => {
    render(<GleanContextPanel reportId="report-1" />);
    expect(screen.getByTestId("glean-live-badge")).toHaveTextContent(
      "Live Glean context — not saved to report.json or exports",
    );
  });

  test("accepts a case id with one leading hash", () => {
    enrich.mockResolvedValue({ data: { status: "ok", summary: "None", zendesk: [], slack: [] } } as never);
    render(<GleanContextPanel reportId="report-1" />);
    fireEvent.change(screen.getByLabelText("Case ID"), { target: { value: "#123456" } });
    fireEvent.click(screen.getByRole("button", { name: "Check Zendesk & Slack via Glean" }));
    expect(enrich).toHaveBeenCalledWith(
      "report-1",
      expect.objectContaining({ caseId: "#123456" }),
    );
  });

  test("reports offline, auth failure, and timeout", async () => {
    enrich.mockRejectedValueOnce({ code: "ERR_NETWORK", message: "Network Error" });
    const view = render(<GleanContextPanel reportId="report-1" />);
    fireEvent.click(screen.getByRole("button", { name: "Check Zendesk & Slack via Glean" }));
    expect(await screen.findByText("Glean MCP is unreachable from this machine.")).toBeInTheDocument();

    enrich.mockRejectedValueOnce({ response: { status: 401 } });
    view.rerender(<GleanContextPanel reportId="report-1" />);
    fireEvent.click(screen.getByRole("button", { name: "Check Zendesk & Slack via Glean" }));
    expect(await screen.findByText(/Glean sign-in is required/)).toBeInTheDocument();

    enrich.mockRejectedValueOnce({ code: "ECONNABORTED", message: "timeout" });
    view.rerender(<GleanContextPanel reportId="report-1" />);
    fireEvent.click(screen.getByRole("button", { name: "Check Zendesk & Slack via Glean" }));
    expect(await screen.findByText("The Glean check timed out.")).toBeInTheDocument();
  });

  test("shows partial Zendesk and Slack groups", async () => {
    enrich.mockResolvedValue({
      data: {
        status: "partial",
        summary: "Partial match",
        critical_flags: [{ title: "Outage", priority: "P0" }],
        zendesk: [{ title: "Ticket", url: "https://example.com/item/1", snippet: "open", timestamp: "2026-12-10T00:00:00Z" }],
        slack: [],
      },
    } as never);
    render(<GleanContextPanel reportId="report-1" />);
    fireEvent.click(screen.getByRole("button", { name: "Check Zendesk & Slack via Glean" }));
    expect(await screen.findByText("Some Glean results were incomplete.")).toBeInTheDocument();
    expect(screen.getByText("Partial match")).toBeInTheDocument();
    expect(screen.getByTestId("glean-zendesk")).toBeInTheDocument();
    expect(screen.getByTestId("glean-slack")).toBeInTheDocument();
    expect(screen.getByTestId("glean-critical")).toBeInTheDocument();
  });

  test("shows the cluster report findings used for the search", async () => {
    enrich.mockResolvedValue({
      data: {
        status: "ok",
        summary: "Report findings: Swap activity detected. 1 closely related Zendesk item and 0 Slack items matched those symptoms.",
        report_findings: [{ title: "Swap activity detected", severity: "critical" }],
        zendesk: [{ title: "Swap on a leaf", url: "https://example.com/item/9", snippet: "swap", timestamp: "2026-12-10T00:00:00Z" }],
        slack: [],
      },
    } as never);
    render(<GleanContextPanel reportId="report-1" />);
    fireEvent.click(screen.getByRole("button", { name: "Check Zendesk & Slack via Glean" }));
    expect(await screen.findByTestId("glean-report-findings")).toHaveTextContent("Swap activity detected");
    expect(screen.getByTestId("glean-summary")).toHaveTextContent("closely related");
  });

  test("cancels an in-flight check", async () => {
    enrich.mockImplementation((_id, options) => new Promise((_resolve, reject) => {
      options?.signal?.addEventListener("abort", () => {
        const error = new Error("canceled");
        error.name = "CanceledError";
        reject(error);
      });
    }));
    render(<GleanContextPanel reportId="report-1" />);
    fireEvent.click(screen.getByRole("button", { name: "Check Zendesk & Slack via Glean" }));
    fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    expect(await screen.findByText("The Glean check was cancelled.")).toBeInTheDocument();
  });

  test("shows unparsed Glean text when no items could be read", async () => {
    enrich.mockResolvedValue({
      data: {
        status: "ok",
        summary: "No Zendesk or Slack items were returned.",
        parsed: false,
        raw_text: "opaque glean text <b>not html</b>",
        zendesk: [],
        slack: [],
      },
    } as never);
    render(<GleanContextPanel reportId="report-1" />);
    fireEvent.click(screen.getByRole("button", { name: "Check Zendesk & Slack via Glean" }));
    const block = await screen.findByTestId("glean-raw-text");
    expect(block).toHaveTextContent("opaque glean text <b>not html</b>");
    expect(block.querySelector("b")).toBeNull();
  });

  test("hides the unparsed block when items were parsed", async () => {
    enrich.mockResolvedValue({
      data: {
        status: "ok",
        summary: "1 Zendesk items were returned.",
        parsed: true,
        raw_text: "title: Ticket",
        zendesk: [{ title: "Ticket", url: "https://example.com/item/2", snippet: "ok", timestamp: "2026-12-10T00:00:00Z" }],
        slack: [],
      },
    } as never);
    render(<GleanContextPanel reportId="report-1" />);
    fireEvent.click(screen.getByRole("button", { name: "Check Zendesk & Slack via Glean" }));
    expect(await screen.findByRole("link", { name: "Ticket" })).toBeInTheDocument();
    expect(screen.queryByTestId("glean-raw-text")).toBeNull();
  });

  test("renders non-https URLs as text", async () => {
    enrich.mockResolvedValue({
      data: {
        status: "ok",
        summary: "Links",
        zendesk: [
          { title: "Script", url: "javascript:alert(1)", snippet: "no", timestamp: "2026-12-01T00:00:00Z" },
          { title: "Plain", url: "http://example.com/a", snippet: "no", timestamp: "2026-12-01T00:00:00Z" },
          { title: "Creds", url: "https://user:pass@example.com/hidden", snippet: "no", timestamp: "2026-12-01T00:00:00Z" },
          { title: "Safe", url: "https://example.com/item/1", snippet: "ok", timestamp: "2026-12-01T00:00:00Z" },
        ],
        slack: [],
      },
    } as never);
    render(<GleanContextPanel reportId="report-1" />);
    fireEvent.click(screen.getByRole("button", { name: "Check Zendesk & Slack via Glean" }));
    expect(await screen.findByRole("link", { name: "Safe" })).toHaveAttribute("href", "https://example.com/item/1");
    expect(screen.getAllByRole("link")).toHaveLength(1);
    expect(screen.getByText("javascript:alert(1)")).toBeInTheDocument();
    expect(screen.getByText("http://example.com/a")).toBeInTheDocument();
    expect(screen.getByText("https://user:pass@example.com/hidden")).toBeInTheDocument();
  });

  test("shows an explicit prompt when bearer mode is enabled without a Keychain token", async () => {
    gleanStatus.mockResolvedValue({
      data: { enabled: true, auth_mode: "bearer", auto_check: false, token_configured: false },
    } as never);
    render(<GleanContextPanel reportId="report-1" />);
    expect(await screen.findByTestId("glean-missing-token-prompt")).toHaveTextContent(
      "Add your Glean MCP token in Settings → Glean, or switch to Browser OAuth",
    );
  });

  test("auto-checks on mount when auto_check is enabled and credentials are ready", async () => {
    gleanStatus.mockResolvedValue({
      data: { enabled: true, auth_mode: "bearer", auto_check: true, token_configured: true },
    } as never);
    enrich.mockResolvedValue({
      data: { status: "ok", summary: "Auto checked", zendesk: [], slack: [] },
    } as never);
    render(<GleanContextPanel reportId="report-1" />);
    expect(await screen.findByText("Auto checked")).toBeInTheDocument();
    expect(enrich).toHaveBeenCalledTimes(1);
  });
});
