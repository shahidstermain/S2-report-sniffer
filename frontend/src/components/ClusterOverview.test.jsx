import { render, screen, within } from "@testing-library/react";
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
