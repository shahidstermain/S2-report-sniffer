import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import MemoryUtilizationChart, { normalizeMemoryChartRows } from "./MemoryUtilizationChart";

function getEngineAvgElement(container) {
  return container.querySelector(".tabular-nums");
}

describe("MemoryUtilizationChart edge cases", () => {
  it("shows empty state when per_node is missing", () => {
    render(<MemoryUtilizationChart memoryUtilization={{}} />);
    expect(screen.getByText(/No per-node memory metrics are available in this Cluster Report/)).toBeInTheDocument();
  });

  it("renders without crashing when node rows are missing pct fields", () => {
    const { container } = render(
      <MemoryUtilizationChart
        memoryUtilization={{
          per_node: [{ hostname: "leaf-1:3306" }, { hostname: "leaf-2:3306" }],
        }}
      />
    );
    // Heading still renders; no NaN thrown from missing os_used_pct/engine_used_pct.
    expect(screen.getByText(/Memory Utilization by Node/)).toBeInTheDocument();
    expect(getEngineAvgElement(container)).toHaveTextContent("—");
  });

  it("handles per_node object map from backend", () => {
    render(
      <MemoryUtilizationChart
        memoryUtilization={{
          per_node: {
            "leaf-1:3306": {
              engine_used_pct: 42,
              os_used_pct: 55,
              status: "healthy",
            },
            "leaf-2:3306": {
              engine_used_pct: 88,
              os_used_pct: 72,
              status: "warning",
            },
          },
          cluster_summary: {
            avg_engine_used_pct: 65,
            nodes_over_80pct: 1,
            nodes_over_90pct: 0,
          },
        }}
      />
    );
    expect(screen.getByText(/Memory Utilization by Node/)).toBeInTheDocument();
    expect(screen.getByText(/avg/)).toBeInTheDocument();
    expect(screen.getByText(/65%/)).toBeInTheDocument();
  });

  it("keeps OS and engine percentages as separate series", () => {
    const rows = normalizeMemoryChartRows({
      per_node: {
        "leaf-1:3306": {
          engine_used_pct: 42,
          os_used_pct: 55,
        },
      },
    });

    expect(rows).toEqual([
      expect.objectContaining({
        hostname: "leaf-1:3306",
        os_used_pct: 55,
        engine_used_pct: 42,
      }),
    ]);
  });

  it("treats null memory pcts as missing (not fake zero) for hot recount", () => {
    const rows = normalizeMemoryChartRows({
      per_node: [
        { hostname: "leaf-1", os_used_pct: null, engine_used_pct: undefined },
        { hostname: "leaf-2", os_used_pct: 85, engine_used_pct: null },
      ],
    });

    expect(rows[0].os_used_pct).toBeNull();
    expect(rows[0].engine_used_pct).toBeNull();
    const hotRecount = rows.filter(
      (node) =>
        (node.os_used_pct != null && node.os_used_pct > 80) ||
        (node.engine_used_pct != null && node.engine_used_pct > 80)
    ).length;
    expect(hotRecount).toBe(1);
  });

  it("keeps the bare host label when the host is unique", () => {
    const rows = normalizeMemoryChartRows({
      per_node: {
        "leaf-1:3306": { engine_used_pct: 42, os_used_pct: 55 },
        "leaf-2:3306": { engine_used_pct: 10, os_used_pct: 20 },
      },
    });
    expect(rows.map((r) => r.label)).toEqual(["leaf-1", "leaf-2"]);
  });

  it("adds the port to labels only for hosts shared by colocated nodes", () => {
    const rows = normalizeMemoryChartRows({
      per_node: {
        "host-a:3306": { engine_used_pct: 42, os_used_pct: 55 },
        "host-a:3307": { engine_used_pct: 10, os_used_pct: 20 },
        "host-b:3306": { engine_used_pct: 30, os_used_pct: 40 },
      },
    });
    expect(rows.map((r) => r.label)).toEqual(["host-a:3306", "host-a:3307", "host-b"]);
    expect(new Set(rows.map((r) => r.label)).size).toBe(rows.length);
    // Tooltip reads the full key from hostname.
    expect(rows.map((r) => r.hostname)).toEqual(["host-a:3306", "host-a:3307", "host-b:3306"]);
  });

  it("handles undefined memoryUtilization prop", () => {
    render(<MemoryUtilizationChart memoryUtilization={undefined} />);
    expect(screen.getByText(/No per-node memory metrics are available in this Cluster Report/)).toBeInTheDocument();
  });
});
