import { describe, test, expect } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import InsightsPanel from "./InsightsPanel";

describe("InsightsPanel", () => {
  test("derives next steps from findings", () => {
    render(
      <InsightsPanel
        findings={[
          { checker_id: "tracelogOOM", severity: "critical", title: "OOM kills" },
          { checker_id: "slowQueries", severity: "warning", title: "Slow queries" },
        ]}
      />
    );

    expect(screen.getByTestId("insights-next-steps")).toBeInTheDocument();
    expect(screen.getAllByText(/OOM kills/i).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/Slow queries/i).length).toBeGreaterThan(0);
  });

  test("shows empty guidance when there are no findings", () => {
    render(<InsightsPanel findings={[]} />);
    expect(screen.getByText(/Load a report with findings/i)).toBeInTheDocument();
  });

  test("shows 8 next steps by default and pages to the rest", () => {
    const findings = Array.from({ length: 20 }, (_, i) => ({
      checker_id: `check${i + 1}`,
      severity: "warning",
      title: `Step finding ${i + 1}`,
    }));
    render(<InsightsPanel findings={findings} />);
    expect(screen.getByText("Step finding 8")).toBeInTheDocument();
    expect(screen.queryByText("Step finding 9")).not.toBeInTheDocument();
    expect(screen.getByTestId("insights-next-steps-range")).toHaveTextContent("Showing 1–8 of 20 next steps");
    fireEvent.click(screen.getByTestId("insights-next-steps-last-page"));
    expect(screen.getByText("Step finding 20")).toBeInTheDocument();
  });
});
