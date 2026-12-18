import { describe, expect, it, vi, beforeEach } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import Recommendations from "./Recommendations";
import { HISTORICAL_ADVICE_LABEL } from "./HistoricalAdviceNote";

const getReportRecommendations = vi.fn();
const getReportTriage = vi.fn();

vi.mock("@/lib/api", () => ({
  getReportRecommendations: (...args) => getReportRecommendations(...args),
  getReportTriage: (...args) => getReportTriage(...args),
  listQueryTraces: vi.fn().mockResolvedValue({ data: { traces: [] } }),
  getGleanPacket: vi.fn(),
  getAiExportJson: vi.fn(),
}));
vi.mock("@/lib/gleanHandoff", () => ({ handoffGleanPacket: vi.fn() }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const NOTE = "Saved advice assumed host free was the memory limit; Kubernetes uses a pod limit. The stored score was not recomputed.";

function finding(extra = {}) {
  return {
    id: 7,
    checker_id: "memoryUtilizationCritical",
    severity: "critical",
    title: "Memory utilization critical",
    description: "Memory is above the limit",
    evidence: "os_used_pct=95",
    risk_score: 85,
    confidence: 0.8,
    category: "Memory",
    nodes: ["leaf-1"],
    triage: { priority: 1 },
    ...extra,
  };
}

function triagePayload() {
  return {
    data: {
      summary: { act_now: 0, quick_wins: 0, act_soon: 0, backlog: 0, incident_clusters: 0 },
      act_now: [],
      quick_wins: [],
      act_soon: [],
      backlog: [],
      incident_clusters: [],
    },
  };
}

describe("Recommendations drawer historical note", () => {
  beforeEach(() => {
    getReportRecommendations.mockReset();
    getReportTriage.mockReset();
    getReportTriage.mockResolvedValue(triagePayload());
  });

  it("shows the note in the drawer when historical_advice is set, without changing score", async () => {
    getReportRecommendations.mockResolvedValue({
      data: { recommendations: [finding({ historical_advice: true, historical_note: NOTE })] },
    });
    render(<Recommendations reportId="00000000-0000-0000-0000-000000000001" />);
    fireEvent.click(await screen.findByText("Memory utilization critical"));
    const note = await screen.findByTestId("finding-historical-note");
    expect(note).toHaveTextContent(HISTORICAL_ADVICE_LABEL);
    expect(note).toHaveTextContent(NOTE);
    expect(screen.getAllByText("85").length).toBeGreaterThan(0);
  });

  it("shows no note in the drawer when the fields are absent", async () => {
    getReportRecommendations.mockResolvedValue({ data: { recommendations: [finding()] } });
    render(<Recommendations reportId="00000000-0000-0000-0000-000000000001" />);
    fireEvent.click(await screen.findByText("Memory utilization critical"));
    await screen.findByText("Description");
    expect(screen.queryByTestId("finding-historical-note")).not.toBeInTheDocument();
    expect(screen.queryByText(HISTORICAL_ADVICE_LABEL)).not.toBeInTheDocument();
  });
});
