import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import StorageDistribution from "./StorageDistribution";

vi.mock("@/lib/api", () => ({
  getReportStorage: vi.fn(),
}));

import { getReportStorage } from "@/lib/api";

describe("StorageDistribution", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("renders CLUSTER OVERHEAD child buckets when present", async () => {
    getReportStorage.mockResolvedValue({
      data: {
        databases: [],
        storage: [],
        database_disk_usage: [
          { DATABASE_NAME: "appdb", TOTAL_DISK_USAGE_GB: 200, _disk_bytes: 200 * 1024 ** 3 },
        ],
        partitions: {},
        cluster_overhead: {
          total_bytes: 600 * 1024 ** 3,
          pct_of_used_disk: 75,
          used_disk_bytes: 800 * 1024 ** 3,
          children: {
            logs: { bytes: 32 * 1024 ** 3, pct_of_used_disk: 4 },
            unreferenced_blobs: { bytes: 500 * 1024 ** 3, pct_of_used_disk: 62.5 },
            referenced_non_table: { bytes: 50 * 1024 ** 3, pct_of_used_disk: 6.25 },
          },
        },
        blobs_referenced_delta: { status: "skipped", skip_reason: "Re-collect with columnstore detail." },
      },
    });

    render(<StorageDistribution reportId="test-id" />);
    await waitFor(() => expect(screen.getByTestId("storage-tab-disk")).toBeInTheDocument());
    fireEvent.click(screen.getByTestId("storage-tab-disk"));

    expect(screen.getByTestId("treemap-cluster-overhead")).toBeInTheDocument();
    expect(screen.getByTestId("overhead-parent-row")).toHaveTextContent("CLUSTER OVERHEAD");
    expect(screen.getByTestId("overhead-child-unreferenced_blobs")).toBeInTheDocument();

    // Clicking parent row expands explanation
    fireEvent.click(screen.getByTestId("overhead-parent-row"));
    expect(screen.getByTestId("overhead-parent-detail")).toHaveTextContent(/What is Cluster Overhead\?/i);

    // Clicking child row expands its detailed description
    fireEvent.click(screen.getByTestId("overhead-child-unreferenced_blobs"));
    expect(screen.getByTestId("overhead-detail-unreferenced_blobs")).toHaveTextContent(/Columnstore blob files present on disk/i);
  });

  it("expands other_overhead details explaining uncaptured mount space on click", async () => {
    getReportStorage.mockResolvedValue({
      data: {
        databases: [],
        storage: [],
        database_disk_usage: [],
        partitions: {},
        cluster_overhead: {
          total_bytes: 100 * 1024 ** 3,
          pct_of_used_disk: 50,
          used_disk_bytes: 200 * 1024 ** 3,
          children: {
            other_overhead: { bytes: 50 * 1024 ** 3, pct_of_used_disk: 25 },
          },
        },
      },
    });

    render(<StorageDistribution reportId="test-id" />);
    await waitFor(() => expect(screen.getByTestId("storage-tab-disk")).toBeInTheDocument());
    fireEvent.click(screen.getByTestId("storage-tab-disk"));

    const otherRow = screen.getByTestId("overhead-child-other_overhead");
    expect(otherRow).toBeInTheDocument();

    fireEvent.click(otherRow);
    const detail = screen.getByTestId("overhead-detail-other_overhead");
    expect(detail).toHaveTextContent(/Any remaining used disk space on the mount not captured by the explicit categories above/i);
    expect(detail).toHaveTextContent(/filesystem metadata, OS temp files, or binaries/i);
  });

  it("shows disk usage derived from table statistics when databaseDiskUsage.json is absent", async () => {
    getReportStorage.mockResolvedValue({
      data: {
        databases: [],
        storage: [
          { DATABASE_NAME: "slateprod", MEMORY_USE: 2 * 1024 * 1024 * 1024 },
          { DATABASE_NAME: "slateprod", MEMORY_USE: 1024 * 1024 * 1024 },
        ],
        database_disk_usage: [
          {
            DATABASE_NAME: "slateprod",
            TOTAL_DISK_USAGE_GB: 3,
            _source: "table_statistics",
          },
        ],
        partitions: {},
        disk_intelligence: {
          summary: {
            is_estimate: true,
            ha_adjusted: true,
            incomplete_nodes: [],
          },
        },
      },
    });

    render(<StorageDistribution reportId="test-id" />);

    await waitFor(() => {
      expect(screen.getByTestId("storage-tab-disk")).toHaveTextContent("Disk Usage (1)");
    });

    fireEvent.click(screen.getByTestId("storage-tab-disk"));

    expect(screen.getByText(/Estimated from table statistics/)).toBeInTheDocument();
    expect(screen.getByText(/HA-adjusted/)).toBeInTheDocument();
    const table = screen.getByTestId("disk-usage-table");
    expect(table).toHaveTextContent("slateprod");
    expect(table).toHaveTextContent("3.00");
  });

  it("opens a dialog with the full cell value on tap", async () => {
    getReportStorage.mockResolvedValue({
      data: {
        databases: [],
        storage: [
          {
            COMPUTE_ID: "14883958144909418660:18000",
            DATABASE_NAME: "ml_analytics",
            TABLE_NAME: "example_table",
          },
        ],
        database_disk_usage: [],
        partitions: {},
      },
    });

    render(<StorageDistribution reportId="test-id" />);

    await waitFor(() => {
      expect(screen.getByTestId("storage-tab-tables")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId("storage-tab-tables"));

    const cell = await screen.findByText("14883958144909418660:18000");
    fireEvent.click(cell);

    await waitFor(() => {
      expect(screen.getByRole("dialog")).toBeInTheDocument();
      expect(screen.getByText(/complete untruncated value/i)).toBeInTheDocument();
      expect(screen.getAllByText("14883958144909418660:18000").length).toBeGreaterThan(1);
    });
  });

  it("clears prior storage payload while loading a different reportId", async () => {
    let resolveSecond;
    getReportStorage
      .mockResolvedValueOnce({
        data: {
          databases: [{ Database: "report_a_db", State: "online" }],
          storage: [],
          database_disk_usage: [],
          partitions: {},
        },
      })
      .mockReturnValueOnce(
        new Promise((resolve) => {
          resolveSecond = resolve;
        }),
      );

    const { rerender } = render(<StorageDistribution reportId="report-a" />);
    await waitFor(() => {
      expect(screen.getByText("report_a_db")).toBeInTheDocument();
    });

    rerender(<StorageDistribution reportId="report-b" />);
    await waitFor(() => {
      expect(screen.queryByText("report_a_db")).not.toBeInTheDocument();
      expect(document.querySelector(".animate-spin")).toBeInTheDocument();
    });

    resolveSecond({
      data: {
        databases: [{ Database: "report_b_db", State: "online" }],
        storage: [],
        database_disk_usage: [],
        partitions: {},
      },
    });
    await waitFor(() => {
      expect(screen.getByText("report_b_db")).toBeInTheDocument();
    });
  });

  it("does not crash when database_disk_usage arrives as {rows: [...]}", async () => {
    getReportStorage.mockResolvedValue({
      data: {
        databases: [],
        storage: [],
        database_disk_usage: {
          rows: [{ DATABASE_NAME: "wrapped_db", TOTAL_DISK_USAGE_GB: 2 }],
        },
        partitions: {},
      },
    });

    render(<StorageDistribution reportId="wrapped-id" />);
    await waitFor(() => {
      expect(screen.getByTestId("storage-tab-disk")).toHaveTextContent("Disk Usage (1)");
    });
    fireEvent.click(screen.getByTestId("storage-tab-disk"));
    expect(screen.getByTestId("disk-usage-table")).toHaveTextContent("wrapped_db");
  });

  it("displays and filters documented columnstore and rowstore table types", async () => {
    getReportStorage.mockResolvedValue({
      data: {
        databases: [],
        storage: [],
        database_disk_usage: [],
        partitions: {},
        table_storage: {
          summary: {
            total_tables: 3,
            columnstore_tables: 2,
            rowstore_tables: 1,
            unknown_tables: 0,
          },
          source: "information_schema.TABLES.STORAGE_TYPE",
          tables: [
            { database: "sales", table: "events", storage_type: "columnstore", distributed: true, row_count: 1200 },
            { database: "sales", table: "orders", storage_type: "columnstore", distributed: true, row_count: 300 },
            { database: "sales", table: "sessions", storage_type: "rowstore", distributed: false, row_count: 25 },
          ],
        },
      },
    });

    render(<StorageDistribution reportId="test-id" />);
    const tab = await screen.findByTestId("storage-tab-tables");
    expect(tab).toHaveTextContent("Tables (3)");
    fireEvent.click(tab);

    expect(screen.getByTestId("table-storage-summary")).toHaveTextContent("Columnstore");
    expect(screen.getByTestId("table-storage-summary")).toHaveTextContent("Rowstore");
    expect(screen.getByTestId("table-storage-table")).toHaveTextContent("events");
    expect(screen.getByTestId("table-storage-table")).toHaveTextContent("sessions");

    fireEvent.click(screen.getByTestId("table-storage-filter-rowstore"));
    expect(screen.getByTestId("table-storage-table")).not.toHaveTextContent("events");
    expect(screen.getByTestId("table-storage-table")).toHaveTextContent("sessions");
  });
});

describe("full partition records", () => {
  async function openPartitions(data) {
    getReportStorage.mockResolvedValue({ data: { partitions: data } });
    render(<StorageDistribution reportId="partitions" />);
    fireEvent.click(await screen.findByTestId("storage-tab-partitions"));
  }
  it("keeps colocated nodes separate and reaches the last record beyond the old cap", async () => {
    const rows = Array.from({ length: 6002 }, (_, i) => ({
      Ordinal: i, Host: "same-host", Port: i % 2 ? 3308 : 3307,
      Role: i % 2 ? "Slave" : "Master", Details: i === 6001 ? "final-record-with-full-message" : "",
    }));
    await openPartitions({ app: { count: rows.length, partitions: rows, truncated: false } });
    expect(screen.getByTestId("partition-distribution-total")).toHaveTextContent("6,002 partition copies across 2 nodes");
    const cards = screen.getAllByTestId("partition-node");
    expect(cards[0]).toHaveTextContent("same-host:3307");
    expect(cards[1]).toHaveTextContent("same-host:3308");
    expect(cards[0]).toHaveTextContent("3,001");
    expect(screen.queryByTestId("partition-sample-notice")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Last page" }));
    expect(screen.getByTestId("partition-records")).toHaveTextContent("final-record-with-full-message");
    expect(screen.getByRole("button", { name: "Next page" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "First page" }));
    expect(screen.getByRole("button", { name: "Previous page" })).toBeDisabled();
  });
  it("labels old saved samples and keeps unknown roles separate", async () => {
    await openPartitions({ old: { count: 6000, truncated: true, partitions: { rows: [
      { HOST: "leaf", PORT: 3306, ROLE: "unknown" },
    ] } } });
    expect(screen.getByTestId("partition-sample-notice")).toHaveTextContent("1 of 6,000");
    expect(screen.getByTestId("partition-node")).toHaveTextContent("Other: 1");
    expect(screen.getByTestId("partition-node")).toHaveTextContent("Replica: 0");
  });
});

describe("tables tab exposes every row and column", () => {
  it("reaches table inventory row #251+ through pagination", async () => {
    const tables = Array.from({ length: 260 }, (_, i) => ({
      database: "db",
      table: `inv_table_${String(i + 1).padStart(3, "0")}`,
      storage_type: "columnstore",
      distributed: true,
      row_count: i,
    }));
    getReportStorage.mockResolvedValue({
      data: {
        storage: [],
        partitions: {},
        table_storage: { summary: { total_tables: 260, columnstore_tables: 260 }, tables },
      },
    });
    render(<StorageDistribution reportId="inventory" />);
    fireEvent.click(await screen.findByTestId("storage-tab-tables"));

    expect(screen.getByTestId("table-storage-range")).toHaveTextContent("Showing 1–100 of 260 matching tables");
    expect(screen.getByTestId("table-storage-table")).not.toHaveTextContent("inv_table_251");
    fireEvent.click(screen.getByTestId("table-storage-last-page"));
    expect(screen.getByTestId("table-storage-table")).toHaveTextContent("inv_table_251");
    expect(screen.getByTestId("table-storage-table")).toHaveTextContent("inv_table_260");
    expect(screen.getByTestId("table-storage-range")).toHaveTextContent("Showing 201–260 of 260");
  });

  it("reaches Table Statistics row #101+ and shows all columns beyond 10", async () => {
    const storage = Array.from({ length: 120 }, (_, i) => {
      const row = { TABLE_NAME: `stat_table_${i + 1}` };
      for (let c = 1; c <= 12; c += 1) row[`COL_${c}`] = `v${c}`;
      if (i === 119) row.EXTRA_ONLY_ON_LAST = "late-column-value";
      return row;
    });
    getReportStorage.mockResolvedValue({ data: { storage, partitions: {} } });
    render(<StorageDistribution reportId="stats" />);
    fireEvent.click(await screen.findByTestId("storage-tab-tables"));

    const table = screen.getByTestId("storage-table");
    const headers = Array.from(table.querySelectorAll("th")).map((th) => th.textContent);
    expect(headers).toHaveLength(14);
    expect(headers).toContain("COL_12");
    expect(headers).toContain("EXTRA_ONLY_ON_LAST");

    expect(table).not.toHaveTextContent("stat_table_101");
    fireEvent.click(screen.getByTestId("storage-table-next-page"));
    expect(screen.getByTestId("storage-table")).toHaveTextContent("stat_table_101");
    expect(screen.getByTestId("storage-table")).toHaveTextContent("stat_table_120");
    expect(screen.getByTestId("storage-table")).toHaveTextContent("late-column-value");
  });
});
