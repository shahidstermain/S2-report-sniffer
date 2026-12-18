import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import HistoricalAdviceNote, { HISTORICAL_ADVICE_LABEL, hasHistoricalAdvice } from "./HistoricalAdviceNote";
import ClusterReportAnalysis from "./ClusterReportAnalysis";
import { buildClusterReportAnalysis } from "@/lib/clusterReportAnalysis";

const NOTE = "Saved advice assumed host free was the memory limit; Kubernetes uses a pod limit. The stored score was not recomputed.";

function finding(extra: Record<string, unknown> = {}) {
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

describe("HistoricalAdviceNote", () => {
  it("detects set fields only", () => {
    expect(hasHistoricalAdvice({ historical_advice: true, historical_note: NOTE })).toBe(true);
    expect(hasHistoricalAdvice({ historical_note: NOTE })).toBe(true);
    expect(hasHistoricalAdvice({ historical_advice: false, historical_note: "" })).toBe(false);
    expect(hasHistoricalAdvice({})).toBe(false);
    expect(hasHistoricalAdvice(null)).toBe(false);
  });

  it("renders the label and note when set", () => {
    render(<HistoricalAdviceNote finding={{ historical_advice: true, historical_note: NOTE }} />);
    const note = screen.getByTestId("historical-advice-note");
    expect(note).toHaveTextContent(HISTORICAL_ADVICE_LABEL);
    expect(note).toHaveTextContent(NOTE);
  });

  it("renders nothing when unset", () => {
    const { container } = render(<HistoricalAdviceNote finding={{ historical_advice: false, historical_note: null }} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("ClusterReportAnalysis historical note", () => {
  const overview = {
    status: "ready",
    report_name: "cluster-report.tar.gz",
    node_count: 0,
    cluster_overview: {},
    log_timeframe: {},
  };

  function source(recs: Record<string, unknown>[]) {
    return {
      overview,
      recommendations: { recommendations: recs, health_coverage: { level: "high", missing_critical_collectors: [] } },
      nodes: { nodes: [] },
      logs: { logs: [], total: 0 },
    };
  }

  it("shows the note on the finding only when historical_advice is set", () => {
    render(
      <ClusterReportAnalysis
        source={source([
          finding({ id: 1, checker_id: "memoryUtilizationCritical", historical_advice: true, historical_note: NOTE }),
          finding({ id: 2, checker_id: "oomKill", title: "OOM kill", severity: "warning" }),
        ])}
      />,
    );
    expect(screen.getByTestId("finding-historical-note-memoryUtilizationCritical")).toHaveTextContent(NOTE);
    expect(screen.getByTestId("finding-historical-note-memoryUtilizationCritical")).toHaveTextContent(
      HISTORICAL_ADVICE_LABEL,
    );
    expect(screen.queryByTestId("finding-historical-note-oomKill")).not.toBeInTheDocument();
  });

  it("keeps severity and ordering unchanged", () => {
    const withNote = buildClusterReportAnalysis(
      source([
        finding({ id: 1, checker_id: "a", severity: "warning", risk_score: 55, historical_advice: true, historical_note: NOTE }),
        finding({ id: 2, checker_id: "b", severity: "critical", risk_score: 85 }),
      ]),
    );
    const without = buildClusterReportAnalysis(
      source([
        finding({ id: 1, checker_id: "a", severity: "warning", risk_score: 55 }),
        finding({ id: 2, checker_id: "b", severity: "critical", risk_score: 85 }),
      ]),
    );
    expect(withNote.findings.map((f) => [f.id, f.severity])).toEqual(without.findings.map((f) => [f.id, f.severity]));
    expect(withNote.findings.find((f) => f.id === "a")?.historicalNote).toBe(NOTE);
    expect(without.findings.every((f) => f.historicalNote === null)).toBe(true);
  });
});
