import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import MvEventsTimeline from "./MvEventsTimeline";

function makePoints(count: number) {
  return Array.from({ length: count }, (_, i) => ({
    node_id: i % 2 === 0 ? "1" : "2",
    event_time: `2024-01-01T00:${String(Math.floor(i / 60) % 60).padStart(2, "0")}:${String(i % 60).padStart(2, "0")}Z`,
    severity: "NOTICE",
    event_type: `EVT_${i + 1}`,
    details: i === 404 ? `Long details ${"d".repeat(300)} DETAILS_TAIL` : `details ${i + 1}`,
  }));
}

describe("MvEventsTimeline table pagination", () => {
  it("reaches rows beyond the old 400-row cap", () => {
    render(<MvEventsTimeline timeline={{ points: makePoints(450), nodes: ["1", "2"] }} />);

    expect(screen.getAllByTestId("mv-events-row")).toHaveLength(100);
    expect(screen.getByTestId("mv-events-range")).toHaveTextContent("Showing 1–100 of 450 events");

    fireEvent.click(screen.getByTestId("mv-events-last-page"));
    expect(screen.getByText("EVT_401")).toBeInTheDocument();
    expect(screen.getByText("EVT_450")).toBeInTheDocument();
  });

  it("expands long event details instead of truncating them", () => {
    render(<MvEventsTimeline timeline={{ points: makePoints(450), nodes: ["1", "2"] }} />);
    fireEvent.click(screen.getByTestId("mv-events-last-page"));

    expect(screen.queryByText(/DETAILS_TAIL/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Show full event details/ }));
    expect(screen.getByText(/DETAILS_TAIL/)).toBeInTheDocument();
  });
});
