import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import PressureEventsChart, { buildPressureChartData, PRESSURE_BRUSH_THRESHOLD } from "./PressureEventsChart";

describe("PressureEventsChart edge cases", () => {
  it("shows empty state when there are no pressure events", () => {
    render(<PressureEventsChart pressureEvents={{}} />);
    expect(screen.getByText(/No write stalls or network timeouts detected/)).toBeInTheDocument();
  });

  it("treats all-zero buckets as empty", () => {
    render(<PressureEventsChart pressureEvents={{ etimedout: { "2024-01-01 10": 0 } }} />);
    expect(screen.getByText(/No write stalls or network timeouts detected/)).toBeInTheDocument();
  });

  it("aggregates event counts across hour buckets", () => {
    render(
      <PressureEventsChart
        pressureEvents={{
          etimedout: { "2024-01-01 10": 3, "2024-01-01 11": 7 },
          fsync_behind: { "2024-01-01 10": 2 },
        }}
      />
    );
    // 3 + 7 + 2 = 12 total events.
    expect(screen.getByText(/total events/)).toBeInTheDocument();
    expect(screen.getByText("12")).toBeInTheDocument();
  });

  it("zero-fills missing intermediate hour buckets before charting", () => {
    const chartData = buildPressureChartData({
      etimedout: {
        "2024-01-01 10": 3,
        "2024-01-01 12": 7,
      },
    });

    expect(chartData.map((row) => row._raw)).toEqual([
      "2024-01-01 10",
      "2024-01-01 11",
      "2024-01-01 12",
    ]);
    expect(chartData[1].etimedout).toBe(0);
  });

  it("handles undefined pressureEvents prop", () => {
    render(<PressureEventsChart pressureEvents={undefined} />);
    expect(screen.getByText(/No write stalls or network timeouts detected/)).toBeInTheDocument();
  });

  it("accepts hour keys with trailing :mm:ss", () => {
    const chartData = buildPressureChartData({
      etimedout: {
        "2024-01-01 10:00:00": 4,
        "2024-01-01 11:30:00": 6,
      },
    });

    expect(chartData.map((row) => row._raw)).toEqual([
      "2024-01-01 10",
      "2024-01-01 11",
    ]);
    expect(chartData[0].etimedout).toBe(4);
    expect(chartData[1].etimedout).toBe(6);
  });

  it("does not claim a clean empty state when events exist but buckets are unparsable", () => {
    render(
      <PressureEventsChart
        pressureEvents={{
          etimedout: { "not-a-valid-hour": 5 },
        }}
      />
    );
    expect(screen.queryByText(/No write stalls or network timeouts detected/)).not.toBeInTheDocument();
    expect(screen.getByText(/could not be parsed for charting/)).toBeInTheDocument();
    expect(screen.getByText(/5 stress event/)).toBeInTheDocument();
  });
});

describe("PressureEventsChart long series", () => {
  it("keeps every hour bucket for multi-day series (slider instead of a cap)", () => {
    const hours = {};
    for (let i = 0; i < 72; i += 1) {
      const day = String(1 + Math.floor(i / 24)).padStart(2, "0");
      hours[`2024-01-${day} ${String(i % 24).padStart(2, "0")}`] = 1;
    }
    const data = buildPressureChartData({ etimedout: hours });
    expect(data).toHaveLength(72);
    expect(data.length).toBeGreaterThan(PRESSURE_BRUSH_THRESHOLD);
    expect(data[71]._raw).toBe("2024-01-03 23");
  });
});
