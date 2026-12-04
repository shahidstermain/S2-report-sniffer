import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import NodeDownDetails from "./NodeDownDetails";

describe("NodeDownDetails", () => {
  it("paginates MV_EVENTS past the old 8-row cap and keeps full descriptions reachable", () => {
    const longDescription = `Node 10.0.0.5 went offline ${"z".repeat(200)} FULL_TAIL`;
    const nodeEvents = Array.from({ length: 10 }, (_, i) => ({
      node_id: "10.0.0.5",
      event_time: "2024-01-01T00:00:00",
      event_type: `NODE_EVENT_${i + 1}`,
      category: "state_change",
      description: i === 9 ? longDescription : "10.0.0.5 state change",
    }));
    render(
      <NodeDownDetails
        nodeEvents={nodeEvents}
        nodesDetail={[{ id: 5, ip_addr: "10.0.0.5", state: "offline", type: "LEAF" }]}
        dmesgEvents={[]}
        detectedLogPatterns={[]}
        logTimeframe={{}}
      />,
    );

    expect(screen.queryByText("NODE_EVENT_9")).not.toBeInTheDocument();
    fireEvent.click(screen.getByTestId("offline-node-5-events-next-page"));
    expect(screen.getByText("NODE_EVENT_10")).toBeInTheDocument();

    expect(screen.queryByText(/FULL_TAIL/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Show full event description/ }));
    expect(screen.getByText(/FULL_TAIL/)).toBeInTheDocument();
  });
});
