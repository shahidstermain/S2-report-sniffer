import { describe, test, expect } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import QueryPatternsPanel from "./QueryPatternsPanel";

const mockQueryEntry = {
  elapsed_sec: 42.5,
  query_text: "SELECT * FROM large_table WHERE id = 1",
  user: "app_user",
  database: "prod_db",
  memory_used_mb: 128,
  node_id: "node-1",
};

const mockRepeated = {
  normalized_sql: "SELECT * FROM large_table WHERE id = ?",
  count: 15,
  max_elapsed_sec: 38.2,
  sample_query: "SELECT * FROM large_table WHERE id = 1",
};

const mockQueryPatterns = {
  slow_queries: [mockQueryEntry],
  runaway_queries: [mockQueryEntry],
  top_by_memory: [mockQueryEntry],
  repeated_patterns: [mockRepeated],
  slow_count: 1,
  runaway_count: 1,
  max_elapsed_sec: 42.5,
  total_memory_used_mb: 128,
};

describe("QueryPatternsPanel", () => {
  test("renders without crashing with valid data", () => {
    const { container } = render(
      <QueryPatternsPanel queryPatterns={mockQueryPatterns} />
    );
    expect(container.firstChild).not.toBeNull();
  });

  test("renders null when queryPatterns is undefined", () => {
    const { container } = render(<QueryPatternsPanel />);
    expect(container.firstChild).toBeNull();
  });

  test("renders null when pattern arrays are empty", () => {
    const { container } = render(
      <QueryPatternsPanel
        queryPatterns={{
          slow_queries: [],
          runaway_queries: [],
          top_by_memory: [],
          repeated_patterns: [],
          slow_count: 0,
          runaway_count: 0,
          max_elapsed_sec: 0,
          total_memory_used_mb: 0,
        }}
      />
    );
    expect(container.firstChild).toBeNull();
  });

  test("uses documentation-aligned labels while accepting stable legacy fields", () => {
    render(<QueryPatternsPanel queryPatterns={mockQueryPatterns} />);
    expect(screen.getByText(/Long-Running Queries/i)).toBeInTheDocument();
    expect(screen.getByText(/Queries Above the Sniffer Elapsed-Time Threshold/i)).toBeInTheDocument();
    expect(screen.queryByText(/Runaway Queries/i)).not.toBeInTheDocument();
  });

  test("reaches the 6th repeated pattern through pagination", () => {
    const repeated = Array.from({ length: 7 }, (_, i) => ({
      normalized_sql: `SELECT ? FROM t${i + 1}`,
      count: 10 + i,
      max_elapsed_sec: 1,
      sample_query: `SELECT 1 FROM pattern_table_${i + 1}`,
    }));
    render(<QueryPatternsPanel queryPatterns={{ repeated_patterns: repeated }} />);

    expect(screen.getAllByTestId("repeated-pattern-row")).toHaveLength(5);
    expect(screen.queryByText("SELECT 1 FROM pattern_table_6")).not.toBeInTheDocument();
    fireEvent.click(screen.getByTestId("repeated-patterns-next-page"));
    expect(screen.getByText("SELECT 1 FROM pattern_table_6")).toBeInTheDocument();
    expect(screen.getByText("SELECT 1 FROM pattern_table_7")).toBeInTheDocument();
  });

  test("reveals the full query text of a long-running query", () => {
    const longText = `SELECT ${"x, ".repeat(120)}end_marker FROM t`;
    render(
      <QueryPatternsPanel queryPatterns={{ runaway_queries: [{ ...mockQueryEntry, query_text: longText }] }} />
    );
    expect(screen.queryByText(/end_marker/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Show full query text/i }));
    expect(screen.getByText(/end_marker/)).toBeInTheDocument();
  });
});
