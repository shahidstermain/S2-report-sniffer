import { describe, expect, test } from "vitest";
import { render, screen } from "@testing-library/react";
import StatePanel from "./StatePanel";

describe("StatePanel", () => {
  test("error tone is announced as an alert", () => {
    render(<StatePanel tone="error" title="Failed" description="Try again" testId="sp" />);
    const panel = screen.getByTestId("sp");
    expect(panel).toHaveAttribute("role", "alert");
    expect(screen.getByText("Failed")).toBeInTheDocument();
    expect(screen.getByText("Try again")).toBeInTheDocument();
  });

  test("loading tone is a busy status region", () => {
    render(<StatePanel tone="loading" title="Loading" testId="sp" />);
    const panel = screen.getByTestId("sp");
    expect(panel).toHaveAttribute("role", "status");
    expect(panel).toHaveAttribute("aria-busy", "true");
  });

  test("renders actions", () => {
    render(<StatePanel tone="empty" title="Nothing" actions={<button type="button">Upload</button>} />);
    expect(screen.getByRole("button", { name: "Upload" })).toBeInTheDocument();
  });
});
