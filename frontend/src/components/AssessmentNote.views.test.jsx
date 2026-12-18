import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import MemoryUtilizationChart from "./charts/MemoryUtilizationChart";
import ConfigHealth from "./ConfigHealth";
import { getReportConfig } from "@/lib/api";

vi.mock("@/lib/api", () => ({
  getReportConfig: vi.fn(),
}));

const MEMORY_REASON = "host free is not the pod or container memory limit";
const SWAP_REASON = "the System Requirements state Kubernetes does not support swap";
const notAssessedMemory = { status: "not_assessed", deployment_method: "Kubernetes Operator", reason: MEMORY_REASON };
const notAssessedSwap = { status: "not_assessed", deployment_method: "Kubernetes Operator", reason: SWAP_REASON };
const assessed = { status: "assessed", deployment_method: "Linux (sdb-deploy)", reason: null };

const perNode = {
  "leaf-1:3306": { engine_used_pct: 90, os_used_pct: 87.5, status: "critical" },
};
const summary = { avg_engine_used_pct: 90, nodes_over_80pct: 1 };

describe("MemoryUtilizationChart assessment notes", () => {
  const data = { per_node: perNode, cluster_summary: summary };

  it("shows not-assessed notes with and without node data", () => {
    const { rerender } = render(
      <MemoryUtilizationChart
        memoryUtilization={data}
        memoryCeilingAssessment={notAssessedMemory}
        swapAssessment={notAssessedSwap}
      />,
    );
    expect(screen.getByTestId("memory-ceiling-not-assessed")).toHaveTextContent(`Not assessed: ${MEMORY_REASON}`);
    expect(screen.getByTestId("swap-not-assessed")).toHaveTextContent(`Not assessed: ${SWAP_REASON}`);
    rerender(<MemoryUtilizationChart memoryUtilization={{}} memoryCeilingAssessment={notAssessedMemory} />);
    expect(screen.getByTestId("memory-ceiling-not-assessed")).toBeInTheDocument();
  });

  it("shows nothing new for assessed and null assessments", () => {
    const { rerender } = render(
      <MemoryUtilizationChart memoryUtilization={data} memoryCeilingAssessment={assessed} swapAssessment={assessed} />,
    );
    expect(screen.queryByText(/Not assessed/)).not.toBeInTheDocument();
    rerender(<MemoryUtilizationChart memoryUtilization={data} memoryCeilingAssessment={null} swapAssessment={null} />);
    expect(screen.queryByText(/Not assessed/)).not.toBeInTheDocument();
  });
});

describe("ConfigHealth assessment notes", () => {
  beforeEach(() => {
    getReportConfig.mockReset();
    getReportConfig.mockResolvedValue({
      data: { config_health: { os_checks: [] }, nodes: [], backup_history: [], users: [] },
    });
  });

  it("shows not-assessed notes on the OS tuning tab", async () => {
    render(
      <ConfigHealth reportId="r1" memoryCeilingAssessment={notAssessedMemory} swapAssessment={notAssessedSwap} />,
    );
    expect(await screen.findByTestId("memory-ceiling-not-assessed")).toHaveTextContent(MEMORY_REASON);
    expect(screen.getByTestId("swap-not-assessed")).toHaveTextContent(SWAP_REASON);
  });

  it("shows nothing new when assessed or null", async () => {
    render(<ConfigHealth reportId="r1" memoryCeilingAssessment={assessed} swapAssessment={null} />);
    await screen.findByText("OS Tuning Checklist");
    expect(screen.queryByText(/Not assessed/)).not.toBeInTheDocument();
  });
});
