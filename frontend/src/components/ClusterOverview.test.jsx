import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

vi.mock("./ClusterTopologyMap", () => ({ default: () => null }));

import ClusterOverview from "./ClusterOverview";

describe("ClusterOverview metric cards", () => {
  it("shows an em dash instead of 0 when node counts are missing", () => {
    render(
      <MemoryRouter>
        <ClusterOverview reportId="r1" overview={{ cluster_overview: {} }} />
      </MemoryRouter>,
    );
    const nodes = screen.getByTestId("metric-nodes");
    expect(within(nodes).getByText("—")).toBeInTheDocument();
    expect(within(nodes).getByText("node count unavailable")).toBeInTheDocument();
    expect(within(screen.getByTestId("metric-topology")).getByText("—L / —A")).toBeInTheDocument();
  });
});

function renderOverview(overview) {
  return render(
    <MemoryRouter>
      <ClusterOverview reportId="r1" overview={{ cluster_overview: {}, ...overview }} />
    </MemoryRouter>,
  );
}

describe("ClusterOverview pagination", () => {
  it("reaches the 31st cluster state event via the next-page control", () => {
    const events = Array.from({ length: 35 }, (_, i) => ({
      event_time: `2024-01-01 00:00:${String(i).padStart(2, "0")}`,
      severity: "NOTICE",
      event_type: `EVENT_${i + 1}`,
      node_id: String(i + 1),
    }));
    renderOverview({ events });
    expect(screen.getAllByTestId("overview-event-row")).toHaveLength(30);
    expect(screen.queryByText("EVENT_31")).not.toBeInTheDocument();
    expect(screen.getByTestId("overview-events-range")).toHaveTextContent("Showing 1–30 of 35 events");

    fireEvent.click(screen.getByTestId("overview-events-next-page"));
    expect(screen.getByText("EVENT_31")).toBeInTheDocument();
    expect(screen.getByText("EVENT_35")).toBeInTheDocument();
  });

  it("reaches the 21st dmesg event and expands a long kernel line", () => {
    const longLine = `kernel: Out of memory: Killed process 1234 (memsqld) ${"x".repeat(300)} END_OF_LINE`;
    const dmesg_events = Array.from({ length: 22 }, (_, i) => ({
      severity: "critical",
      title: `dmesg-title-${i + 1}`,
      hostname: "leaf-1",
      line: i === 20 ? longLine : `short line ${i + 1}`,
    }));
    renderOverview({ dmesg_events });
    expect(screen.getAllByTestId("overview-dmesg-row")).toHaveLength(20);
    fireEvent.click(screen.getByTestId("overview-dmesg-next-page"));
    expect(screen.getByText(/dmesg-title-21/)).toBeInTheDocument();

    expect(screen.queryByText(/END_OF_LINE/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByTestId("overview-dmesg-line-toggle"));
    expect(screen.getByText(/END_OF_LINE/)).toBeInTheDocument();
  });

  it("paginates issues beyond the old top-6 cap", () => {
    const recommendations = Array.from({ length: 8 }, (_, i) => ({
      id: `rec-${i + 1}`,
      severity: "warning",
      category: "storage",
      title: `Issue title ${i + 1}`,
      description: "desc",
    }));
    renderOverview({ recommendations });
    expect(screen.getAllByTestId("overview-issue-row")).toHaveLength(6);
    fireEvent.click(screen.getByTestId("overview-issues-next-page"));
    expect(screen.getByText("Issue title 8")).toBeInTheDocument();
  });
});
