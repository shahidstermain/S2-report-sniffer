import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";
import DataPagination from "./DataPagination";
import ExpandableText from "./ExpandableText";
import { usePagination } from "@/hooks/usePagination";

function Harness({ count, initialPageSize = 10 }: { count: number; initialPageSize?: number }) {
  const items = Array.from({ length: count }, (_, i) => `item-${i + 1}`);
  const pager = usePagination(items, { initialPageSize });
  return (
    <div>
      <ul>
        {pager.pageItems.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
      <DataPagination
        page={pager.page}
        pageSize={pager.pageSize}
        total={pager.total}
        onPageChange={pager.setPage}
        onPageSizeChange={pager.setPageSize}
        testIdPrefix="t"
        itemLabel="items"
      />
    </div>
  );
}

describe("DataPagination", () => {
  test("shows range text and reaches every item", () => {
    render(<Harness count={23} />);
    expect(screen.getByTestId("t-range")).toHaveTextContent("Showing 1–10 of 23 items");
    expect(screen.getAllByRole("listitem")).toHaveLength(10);

    fireEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(screen.getByTestId("t-range")).toHaveTextContent("Showing 11–20 of 23 items");

    fireEvent.click(screen.getByRole("button", { name: "Last page" }));
    expect(screen.getByTestId("t-range")).toHaveTextContent("Showing 21–23 of 23 items");
    expect(screen.getByText("item-23")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Next page" })).toBeDisabled();
    expect(screen.getByTestId("t-current-page")).toHaveTextContent("Page 3 of 3");

    fireEvent.click(screen.getByRole("button", { name: "First page" }));
    expect(screen.getByText("item-1")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Previous page" })).toBeDisabled();
  });

  test("jumps to a typed page, clamping out-of-range input", () => {
    render(<Harness count={45} />);
    fireEvent.change(screen.getByTestId("t-go-to-page-input"), { target: { value: "99" } });
    fireEvent.click(screen.getByTestId("t-go-to-page-button"));
    expect(screen.getByTestId("t-range")).toHaveTextContent("Showing 41–45 of 45 items");
  });

  test("page-size selector changes rows per page", () => {
    render(<Harness count={60} />);
    fireEvent.change(screen.getByTestId("t-page-size"), { target: { value: "50" } });
    expect(screen.getAllByRole("listitem")).toHaveLength(50);
    expect(screen.getByTestId("t-range")).toHaveTextContent("Showing 1–50 of 60 items");
  });

  test("hides navigation for a single page and reports empty lists", () => {
    const { rerender } = render(
      <DataPagination page={1} pageSize={25} total={3} onPageChange={vi.fn()} testIdPrefix="s" />,
    );
    expect(screen.queryByRole("button", { name: "Next page" })).not.toBeInTheDocument();
    expect(screen.getByTestId("s-range")).toHaveTextContent("Showing 1–3 of 3 rows");

    rerender(<DataPagination page={1} pageSize={25} total={0} onPageChange={vi.fn()} testIdPrefix="s" />);
    expect(screen.getByTestId("s-range")).toHaveTextContent("No rows");
  });

  test("renders a disclosure note next to the range", () => {
    render(
      <DataPagination page={1} pageSize={100} total={5000} onPageChange={vi.fn()} note="sampled from 48,213 parsed" />,
    );
    expect(screen.getByTestId("pagination-range")).toHaveTextContent("sampled from 48,213 parsed");
  });
});

describe("ExpandableText", () => {
  test("collapses long text and reveals the full value on demand", () => {
    const long = "x".repeat(50) + "TAIL";
    render(<ExpandableText text={long} maxChars={20} label="query" testId="e" />);
    expect(screen.getByTestId("e")).not.toHaveTextContent("TAIL");
    const toggle = screen.getByRole("button", { name: /Show full query/ });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(toggle);
    expect(screen.getByTestId("e")).toHaveTextContent("TAIL");
    expect(screen.getByRole("button", { name: "Show less query" })).toHaveAttribute("aria-expanded", "true");
  });

  test("renders short text unchanged and a dash when empty", () => {
    const { rerender } = render(<ExpandableText text="short" testId="e" />);
    expect(screen.getByTestId("e")).toHaveTextContent("short");
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    rerender(<ExpandableText text="" testId="e" />);
    expect(screen.getByTestId("e")).toHaveTextContent("—");
  });
});
