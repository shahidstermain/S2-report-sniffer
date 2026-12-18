import { describe, it, expect } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { MiniTable, SkewChart } from "./DiagnosticsDashboard";

describe("DiagnosticsDashboard MiniTable", () => {
  it("paginates rows past maxRows instead of hiding them", () => {
    const rows = Array.from({ length: 30 }, (_, i) => ({ node: `leaf-${i + 1}`, breach_count: i }));
    render(<MiniTable headers={["node", "breach_count"]} rows={rows} maxRows={12} testIdPrefix="netstat" />);
    expect(screen.getByText("leaf-12")).toBeInTheDocument();
    expect(screen.queryByText("leaf-13")).not.toBeInTheDocument();
    expect(screen.getByTestId("netstat-range")).toHaveTextContent("Showing 1–12 of 30 rows");
    fireEvent.click(screen.getByTestId("netstat-last-page"));
    expect(screen.getByText("leaf-30")).toBeInTheDocument();
  });

  it("keeps long cell values (e.g. pipeline ERROR_MESSAGE) fully reachable", () => {
    const message = `Kafka broker unreachable: ${"detail ".repeat(40)}END-OF-MESSAGE`;
    render(<MiniTable headers={["node", "ERROR_MESSAGE"]} rows={[{ node: "agg-1", ERROR_MESSAGE: message }]} />);
    expect(screen.queryByText(/END-OF-MESSAGE/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Show full ERROR_MESSAGE/ }));
    expect(screen.getByText(/END-OF-MESSAGE/)).toBeInTheDocument();
  });

  it("renders an em dash for absent values rather than inventing zeros", () => {
    render(<MiniTable headers={["node", "breach_count"]} rows={[{ node: "leaf-1" }]} />);
    expect(screen.getByText("—")).toBeInTheDocument();
  });
});

describe("DiagnosticsDashboard SkewChart", () => {
  it("pages through every skewed table, 15 per page", () => {
    const tables = Array.from({ length: 40 }, (_, i) => ({
      table: `db.very_long_table_name_number_${i + 1}`,
      row_skew_cv_pct: 12,
      memory_skew_cv_pct: 9,
    }));
    render(<SkewChart tables={tables} />);
    expect(screen.getByTestId("diagnostics-skew-chart-range")).toHaveTextContent("Showing 1–15 of 40 tables");
    fireEvent.click(screen.getByTestId("diagnostics-skew-chart-next-page"));
    expect(screen.getByTestId("diagnostics-skew-chart-range")).toHaveTextContent("Showing 16–30 of 40 tables");
  });
});
