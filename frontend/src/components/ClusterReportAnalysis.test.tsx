import { describe, expect, it } from "vitest";
import { render, screen, within } from "@testing-library/react";
import ClusterReportAnalysis from "./ClusterReportAnalysis";
import {
  IMPACT_NOT_ESTABLISHED,
  NO_CORRELATION,
  NO_FINDINGS_SENTENCE,
  NO_ROOT_CAUSE,
  type AnalysisSource,
} from "@/lib/clusterReportAnalysis";

const RAW_LINE =
  "Jul 10 02:15:01 host1 memsqld: ETIMEDOUT sync replica\n" +
  "marker-raw-line ".repeat(40);

function readyOverview(extra: Record<string, unknown> = {}) {
  return {
    status: "ready",
    report_name: "cluster-report.tar.gz",
    uploaded_at: "2026-07-14T12:00:00Z",
    detected_format: "tar.gz",
    node_count: 0,
    version: "0",
    cluster_overview: {},
    log_timeframe: {},
    ...extra,
  };
}

function coverage(level: "high" | "low", missing: string[] = []) {
  return {
    recommendations: [],
    health_coverage: {
      level,
      missing_critical_collectors: missing,
      available_collectors: level === "high" ? 5 : 1,
      expected_collectors: 5,
    },
  };
}

function renderAnalysis(source: AnalysisSource) {
  return render(<ClusterReportAnalysis source={source} />);
}

describe("ClusterReportAnalysis", () => {
  it("leads with the strongest report-backed finding", () => {
    renderAnalysis({
      overview: readyOverview(),
      recommendations: {
        ...coverage("high"),
        recommendations: [
          {
            id: 2,
            checker_id: "swapEnabled",
            severity: "info",
            title: "Swap setting recorded",
            evidence: "vm.swappiness=10",
            risk_score: 20,
            confidence: 0.4,
            nodes: ["leaf-2"],
            triage: { priority: 3 },
            grounding: { basis: "heuristic", criterion: "swappiness above 1", source: "" },
          },
          {
            id: 1,
            checker_id: "oomKill",
            severity: "critical",
            title: "OOM kill recorded on host1",
            evidence: "Jul 10 02:15:00 host1 kernel: Out of memory: Kill process 1234 (memsqld)",
            risk_score: 40,
            confidence: 0.91,
            nodes: ["host1"],
            triage: { priority: 1 },
            related_views: ["dmesg"],
            grounding: { basis: "observed", criterion: "dmesg OOM line present", source: "dmesg" },
          },
        ],
      },
      nodes: { nodes: [] },
      logs: { logs: [], total: 0 },
    });

    const lead = screen.getByTestId("key-findings-lead");
    expect(lead).toHaveTextContent("oomKill - OOM kill recorded on host1");
    expect(lead).not.toHaveTextContent("swapEnabled");
    expect(screen.getByTestId("key-finding-0")).toHaveTextContent("OOM kill recorded on host1");
    expect(screen.getByTestId("key-finding-0")).toHaveTextContent("critical");
    expect(screen.getByTestId("key-finding-1")).toHaveTextContent("Swap setting recorded");
    expect(screen.getByTestId("key-finding-1")).toHaveTextContent("info");
    const oom = screen.getByTestId("finding-oomKill");
    const swap = screen.getByTestId("finding-swapEnabled");
    expect(oom.compareDocumentPosition(swap) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("does not use the no-findings sentence when recommendations were not returned", () => {
    renderAnalysis({
      overview: readyOverview(),
      recommendations: null,
      loadNotes: ["The recommendations request did not return a payload."],
    });

    expect(screen.getByTestId("analysis-overall-status")).toHaveTextContent("Incomplete analysis");
    expect(screen.getByTestId("findings-unavailable")).toHaveTextContent(
      "The recommendations payload was not returned, so this view cannot say whether the report contains findings.",
    );
    expect(screen.queryByTestId("no-findings-sentence")).not.toBeInTheDocument();
    expect(screen.queryByText("Healthy")).not.toBeInTheDocument();
  });

  it("uses the no-findings sentence when nothing is report-backed", () => {
    renderAnalysis({
      overview: readyOverview(),
      recommendations: coverage("high"),
      nodes: { nodes: [] },
      logs: { logs: [], total: 0 },
    });

    expect(screen.getByTestId("no-findings-sentence")).toHaveTextContent(NO_FINDINGS_SENTENCE);
    expect(screen.queryByTestId("key-findings-lead")).not.toBeInTheDocument();
  });

  it("labels incomplete, healthy, and findings identified from saved coverage and findings", () => {
    const { unmount } = renderAnalysis({
      overview: readyOverview({ parse_warnings: ["tracelog file unreadable"] }),
      recommendations: coverage("low", ["tracelogs"]),
      nodes: { nodes: [] },
      logs: { logs: [], total: 0 },
    });
    expect(screen.getByTestId("analysis-overall-status")).toHaveTextContent("Incomplete analysis");
    expect(screen.queryByText("Healthy")).not.toBeInTheDocument();
    expect(screen.queryByText("Findings identified")).not.toBeInTheDocument();
    unmount();

    renderAnalysis({
      overview: readyOverview(),
      recommendations: coverage("high"),
      nodes: { nodes: [] },
      logs: { logs: [], total: 0 },
    });
    expect(screen.getByTestId("analysis-overall-status")).toHaveTextContent("Healthy");
    expect(screen.queryByText("Findings identified")).not.toBeInTheDocument();
    expect(screen.queryByText("Incomplete analysis")).not.toBeInTheDocument();
    expect(screen.queryByText(/^0$/)).not.toBeInTheDocument();
  });

  it("shows Findings identified when coverage is complete and a finding has evidence", () => {
    renderAnalysis({
      overview: readyOverview({ version: "8.9.16" }),
      recommendations: {
        ...coverage("high"),
        recommendations: [
          {
            id: 1,
            checker_id: "oomKill",
            severity: "critical",
            title: "OOM kill recorded on host1",
            evidence: "Jul 10 02:15:00 host1 kernel: Out of memory: Kill process 1234 (memsqld)",
            risk_score: 90,
            confidence: 0.91,
            nodes: ["host1"],
            grounding: { basis: "observed", source: "dmesg", criterion: "dmesg OOM line present" },
          },
        ],
      },
    });

    expect(screen.getByTestId("analysis-overall-status")).toHaveTextContent("Findings identified");
    expect(screen.queryByText("Healthy")).not.toBeInTheDocument();
    expect(screen.queryByText(NO_FINDINGS_SENTENCE)).not.toBeInTheDocument();
  });

  it("uses not present in report instead of invented cluster, version, or node count values", () => {
    const { container } = renderAnalysis({
      overview: readyOverview(),
      recommendations: coverage("high"),
      nodes: { nodes: [] },
      logs: { logs: [], total: 0 },
    });

    expect(screen.getByTestId("overview-cluster")).toHaveTextContent("not present in report");
    expect(screen.getByTestId("overview-engine-version")).toHaveTextContent("not present in report");
    expect(screen.getByTestId("overview-engine-version").textContent).not.toMatch(/\b0\b/);
    expect(container.querySelector("[data-testid='context-node-count']")?.textContent).toContain(
      "not present in report",
    );
    expect(container.querySelector("[data-testid='context-engine-version']")?.textContent).not.toMatch(/\b0\b/);
    expect(screen.queryByText(/^0$/)).not.toBeInTheDocument();
  });

  it("omits the event timeline when no timed events were returned", () => {
    renderAnalysis({
      overview: readyOverview({
        dmesg_events: [{ hostname: "host1", line: "kernel: Out of memory: Kill process 1234", title: "OOM" }],
      }),
      recommendations: coverage("high"),
      nodes: { nodes: [{ hostname: "host1", role: "LEAF" }] },
      logs: { logs: [{ hostname: "host1", message: "no timestamp on this line", severity: "ERROR" }], total: 1 },
    });

    expect(screen.queryByTestId("section-timeline")).not.toBeInTheDocument();
    expect(screen.queryByText("Event timeline")).not.toBeInTheDocument();
  });

  it("orders timed node events from earliest to latest", () => {
    renderAnalysis({
      overview: readyOverview({
        node_events: [
          { event_time: "2026-07-14T02:00:00Z", node_id: "2", event_type: "LEAF_ONLINE", description: "leaf online" },
          { event_time: "2026-07-14T01:00:00Z", node_id: "1", event_type: "LEAF_OFFLINE", description: "leaf offline" },
        ],
      }),
      recommendations: coverage("high"),
    });

    const text = screen.getByTestId("section-timeline").textContent || "";
    expect(text.indexOf("2026-07-14T01:00:00Z")).toBeGreaterThanOrEqual(0);
    expect(text.indexOf("2026-07-14T01:00:00Z")).toBeLessThan(text.indexOf("2026-07-14T02:00:00Z"));
    expect(text).toContain("LEAF_OFFLINE: leaf offline");
    expect(text).toContain("overview.node_events");
  });

  it("states that the report does not establish a root cause and keeps raw evidence intact", () => {
    renderAnalysis({
      overview: readyOverview(),
      recommendations: {
        ...coverage("high"),
        recommendations: [
          {
            id: 4,
            checker_id: "replicaTimeout",
            severity: "warning",
            title: "Replica timeout recorded",
            evidence: RAW_LINE,
            risk_score: 55,
            confidence: 0.7,
            nodes: ["host1"],
            related_views: ["memsql.log"],
            grounding: { basis: "observed", criterion: "ETIMEDOUT line present", source: "memsql.log" },
          },
        ],
      },
      logs: { logs: [], total: 0 },
    });

    expect(screen.getByTestId("finding-root-cause-replicaTimeout")).toHaveTextContent(NO_ROOT_CAUSE);
    expect(screen.getByTestId("finding-root-cause-replicaTimeout").textContent).toBe(NO_ROOT_CAUSE);
    expect(screen.getByTestId("finding-evidence-replicaTimeout").textContent).toBe(RAW_LINE);
    expect(screen.getByTestId("evidence-detail-replicaTimeout").textContent).toBe(RAW_LINE);
  });

  it("states the root cause sentence once per finding without a separate Cause row", () => {
    renderAnalysis({
      overview: readyOverview(),
      recommendations: {
        ...coverage("high"),
        recommendations: [
          { id: 1, checker_id: "vmSwappiness", severity: "warning", title: "Swappiness", evidence: "vm.swappiness=60", nodes: ["leaf-1"] },
          { id: 2, checker_id: "maxMapCount", severity: "critical", title: "Map count", evidence: "vm.max_map_count=65530", nodes: ["leaf-1"] },
        ],
      },
    });

    for (const id of ["vmSwappiness", "maxMapCount"]) {
      const block = screen.getByTestId(`finding-${id}`);
      const occurrences = (block.textContent || "").split(NO_ROOT_CAUSE).length - 1;
      expect(occurrences).toBe(1);
      expect(within(block).queryByText("Cause")).not.toBeInTheDocument();
    }
  });

  it("does not present navigation-only related_findings as correlation", () => {
    renderAnalysis({
      overview: readyOverview(),
      recommendations: {
        ...coverage("high"),
        recommendations: [
          {
            id: 1,
            checker_id: "dmesgOOMKill",
            severity: "critical",
            title: "OOM-killer evidence in dmesg on NODE_1",
            evidence: "hostname=NODE_1 oom_in_dmesg=true",
            related_findings: [4, 5, 6],
            triage: { impact: "stability-risk", priority: 1 },
            log_search: { keyword: "starting up, version", node: "NODE_1" },
            related_views: ["dmesg", "free"],
            grounding: { basis: "documented", criterion: "OOM line present", source: "https://docs.singlestore.com/example" },
          },
        ],
      },
    });

    const block = screen.getByTestId("finding-dmesgOOMKill");
    expect(block).toHaveTextContent(`Correlation: ${NO_CORRELATION}`);
    expect(block).not.toHaveTextContent("4, 5, 6");
    expect(block).toHaveTextContent(`Possible impact: ${IMPACT_NOT_ESTABLISHED}`);
    expect(block).toHaveTextContent("Source location: Report sections recorded on the finding: dmesg, free.");
    expect(block).not.toHaveTextContent("starting up, version");
  });

  it("keeps key findings brief by grouping repeated checkers and capping the list", () => {
    const perNode = (checker: string, severity: string, count: number) =>
      Array.from({ length: count }, (_, index) => ({
        id: `${checker}-${index}`,
        checker_id: checker,
        severity,
        title: `${checker} on NODE_${index + 1}`,
        evidence: `hostname=NODE_${index + 1} ${checker}=true`,
        nodes: [`NODE_${index + 1}`],
      }));
    renderAnalysis({
      overview: readyOverview(),
      recommendations: {
        ...coverage("high"),
        recommendations: [
          ...perNode("checkA", "critical", 3),
          ...perNode("checkB", "critical", 2),
          ...perNode("checkC", "warning", 1),
          ...perNode("checkD", "warning", 1),
          ...perNode("checkE", "warning", 1),
          ...perNode("checkF", "info", 2),
          ...perNode("checkG", "info", 1),
        ],
      },
    });

    expect(screen.getByTestId("key-finding-0")).toHaveTextContent("checkA on NODE_1 (and 2 more checkA findings)");
    expect(screen.getByTestId("key-finding-0")).toHaveTextContent("NODE_1, NODE_2, NODE_3");
    expect(screen.getByTestId("key-finding-1")).toHaveTextContent("(and 1 more checkB finding)");
    expect(screen.getByTestId("key-finding-4")).toBeInTheDocument();
    expect(screen.queryByTestId("key-finding-5")).not.toBeInTheDocument();
    expect(screen.getByTestId("key-findings-more")).toHaveTextContent(
      "3 further report-backed findings from 2 other checkers are listed under Findings.",
    );
    expect(screen.getAllByTestId(/^finding-check/).filter((el) => el.tagName === "DETAILS")).toHaveLength(11);
  });

  it("collapses finding detail except the strongest finding", () => {
    renderAnalysis({
      overview: readyOverview(),
      recommendations: {
        ...coverage("high"),
        recommendations: [
          { id: 1, checker_id: "first", severity: "critical", title: "First", evidence: "a=1" },
          { id: 2, checker_id: "second", severity: "warning", title: "Second", evidence: "b=2" },
        ],
      },
    });

    expect(screen.getByTestId("finding-first")).toHaveAttribute("open");
    expect(screen.getByTestId("finding-second")).not.toHaveAttribute("open");
  });

  it("lists only non-routine tracelog rows in a collapsed timeline and notes what was left out", () => {
    renderAnalysis({
      overview: readyOverview({
        node_events: [{ event_time: "2026-01-01 00:01:00", node_id: "2", event_type: "NODE_OFFLINE", description: "" }],
      }),
      recommendations: coverage("high"),
      logs: {
        total: 250,
        logs: [
          { timestamp: "2026-01-01 00:00:01.000", hostname: "NODE_1", role: "LEAF", severity: "INFO", message: "synthetic line 1", source: "a.log" },
          { timestamp: "2026-01-01 00:01:05.000", hostname: "NODE_1", role: "LEAF", severity: "WARN", message: "ETIMEDOUT connecting to peer", source: "a.log" },
        ],
      },
    });

    const timeline = screen.getByTestId("section-timeline");
    expect(timeline).not.toHaveAttribute("open");
    expect(timeline).toHaveTextContent("Event timeline (2 events)");
    expect(timeline).toHaveTextContent("ETIMEDOUT connecting to peer");
    expect(timeline).toHaveTextContent("node_id 2");
    expect(timeline).not.toHaveTextContent("synthetic line 1");
    expect(screen.getByTestId("timeline-note")).toHaveTextContent("(2 of 250 indexed rows)");
    expect(screen.getByTestId("timeline-note")).toHaveTextContent("1 INFO, DEBUG, or TRACE tracelog rows are not listed.");
  });

  it("treats sparse input as incomplete and flags absence-based findings", () => {
    renderAnalysis({
      overview: readyOverview({ detected_format: "sparse" }),
      recommendations: {
        ...coverage("high"),
        recommendations: [
          {
            id: 1,
            checker_id: "backupHistory",
            severity: "warning",
            title: "No backup history found",
            evidence: "backup_history is empty",
            related_views: ["MV_BACKUP_HISTORY"],
          },
        ],
      },
    });

    expect(screen.getByTestId("analysis-overall-status")).toHaveTextContent("Incomplete analysis");
    expect(screen.getByTestId("finding-backupHistory")).toHaveTextContent(
      "The input was recorded as sparse, so the report sections this finding reads (MV_BACKUP_HISTORY) may not have been supplied.",
    );
  });

  it("does not treat the upload time as the report capture time", () => {
    renderAnalysis({
      overview: readyOverview({
        report_name: "Anonymized Report",
        node_events: [{ event_time: "2026-07-14T01:00:00Z", node_id: "1", event_type: "LEAF_OFFLINE" }],
      }),
      recommendations: coverage("high"),
    });

    const coverageSection = screen.getByTestId("section-coverage");
    expect(coverageSection).not.toHaveTextContent("Report timestamp: 2026-07-14T12:00:00Z");
    expect(coverageSection).toHaveTextContent("The report capture time was not present");
  });

  it("does not invent a confidence level when none was saved", () => {
    renderAnalysis({
      overview: readyOverview(),
      recommendations: {
        ...coverage("high"),
        recommendations: [{ id: 1, checker_id: "noConf", severity: "warning", title: "No confidence", evidence: "x=1" }],
      },
    });

    const block = screen.getByTestId("finding-noConf");
    expect(block).toHaveTextContent("Confidence: Not present in report: the saved finding has no confidence value.");
    expect(block).not.toHaveTextContent(/Confidence: Low/);
  });

  it("merges repeated configuration evidence into one context row per checker", () => {
    const { container } = renderAnalysis({
      overview: readyOverview(),
      recommendations: {
        ...coverage("high"),
        recommendations: ["NODE_1", "NODE_2", "NODE_3"].map((node, index) => ({
          id: index + 1,
          checker_id: "vmOvercommit",
          severity: "warning",
          title: `vm.overcommit_memory non-recommended on ${node}`,
          evidence: "vm.overcommit_memory=1 vm.overcommit_ratio=0.0",
          nodes: [node],
          related_views: ["sysctl"],
        })),
      },
    });

    const rows = container.querySelectorAll("[data-testid='context-configuration-vmovercommit-']");
    expect(rows).toHaveLength(1);
    expect(rows[0]?.textContent).toBe("vm.overcommit_memory=1 vm.overcommit_ratio=0.0");
  });
});
