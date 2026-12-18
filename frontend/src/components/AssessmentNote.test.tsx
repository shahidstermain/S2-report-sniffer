import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import AssessmentNotes, { notAssessedText } from "./AssessmentNote";
import MemoryUtilizationPanel from "./MemoryUtilizationPanel";
import type { MemoryCeilingAssessment } from "@/types/api";

const MEMORY_REASON = "host free is not the pod or container memory limit";
const SWAP_REASON = "the System Requirements state Kubernetes does not support swap";

const notAssessedMemory: MemoryCeilingAssessment = {
  status: "not_assessed",
  deployment_method: "Kubernetes Operator",
  reason: MEMORY_REASON,
};
const notAssessedSwap: MemoryCeilingAssessment = {
  status: "not_assessed",
  deployment_method: "Kubernetes Operator",
  reason: SWAP_REASON,
};
const assessed: MemoryCeilingAssessment = {
  status: "assessed",
  deployment_method: "Linux (sdb-deploy)",
  reason: null,
};

const perNode = {
  "leaf-1:3306": {
    engine_used_mb: 7200,
    engine_max_mb: 8000,
    engine_used_pct: 90,
    table_memory_mb: 3000,
    non_table_memory_mb: 4200,
    os_total_mb: 16000,
    os_used_mb: 14000,
    os_available_mb: 2000,
    os_used_pct: 87.5,
    swap_total_mb: null,
    swap_used_mb: null,
    swap_used_pct: null,
    status: "critical" as const,
  },
};
const summary = {
  total_engine_memory_mb: 8000,
  total_used_engine_mb: 7200,
  avg_engine_used_pct: 90,
  total_os_memory_mb: 16000,
  total_os_used_mb: 14000,
  nodes_over_80pct: 1,
  nodes_over_90pct: 0,
  highest_utilization_node: "leaf-1:3306",
  highest_utilization_pct: 90,
};

describe("notAssessedText", () => {
  it("formats only not_assessed", () => {
    expect(notAssessedText(notAssessedMemory)).toBe(`Not assessed: ${MEMORY_REASON}`);
    expect(notAssessedText({ status: "not_assessed" })).toBe("Not assessed");
    expect(notAssessedText(assessed)).toBeNull();
    expect(notAssessedText(null)).toBeNull();
    expect(notAssessedText(undefined)).toBeNull();
  });
});

describe("AssessmentNotes", () => {
  it("shows memory and swap not-assessed reasons", () => {
    render(<AssessmentNotes memoryCeilingAssessment={notAssessedMemory} swapAssessment={notAssessedSwap} />);
    expect(screen.getByTestId("memory-ceiling-not-assessed")).toHaveTextContent(`Not assessed: ${MEMORY_REASON}`);
    expect(screen.getByTestId("swap-not-assessed")).toHaveTextContent(`Not assessed: ${SWAP_REASON}`);
  });

  it("shows nothing for assessed or null assessments", () => {
    const { container, rerender } = render(
      <AssessmentNotes memoryCeilingAssessment={assessed} swapAssessment={assessed} />,
    );
    expect(container).toBeEmptyDOMElement();
    rerender(<AssessmentNotes memoryCeilingAssessment={null} swapAssessment={null} />);
    expect(container).toBeEmptyDOMElement();
    rerender(<AssessmentNotes />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("MemoryUtilizationPanel assessment notes", () => {
  const data = { per_node: perNode, cluster_summary: summary };

  it("shows not-assessed notes above the per-node rows", () => {
    render(
      <MemoryUtilizationPanel
        memoryUtilization={data}
        memoryCeilingAssessment={notAssessedMemory}
        swapAssessment={notAssessedSwap}
      />,
    );
    expect(screen.getByTestId("memory-ceiling-not-assessed")).toHaveTextContent(MEMORY_REASON);
    expect(screen.getByTestId("swap-not-assessed")).toHaveTextContent(SWAP_REASON);
  });

  it("still shows the note when the panel has no over-threshold nodes", () => {
    render(
      <MemoryUtilizationPanel
        memoryUtilization={{ per_node: perNode, cluster_summary: { ...summary, nodes_over_80pct: 0 } }}
        memoryCeilingAssessment={notAssessedMemory}
      />,
    );
    expect(screen.getByTestId("memory-ceiling-not-assessed")).toBeInTheDocument();
  });

  it("shows nothing new for assessed and null assessments", () => {
    const { rerender } = render(
      <MemoryUtilizationPanel memoryUtilization={data} memoryCeilingAssessment={assessed} swapAssessment={assessed} />,
    );
    expect(screen.queryByTestId("assessment-notes")).not.toBeInTheDocument();
    rerender(<MemoryUtilizationPanel memoryUtilization={data} memoryCeilingAssessment={null} swapAssessment={null} />);
    expect(screen.queryByTestId("assessment-notes")).not.toBeInTheDocument();
    rerender(<MemoryUtilizationPanel memoryUtilization={{ per_node: {} }} memoryCeilingAssessment={null} />);
    expect(screen.queryByText(/Not assessed/)).not.toBeInTheDocument();
  });
});
