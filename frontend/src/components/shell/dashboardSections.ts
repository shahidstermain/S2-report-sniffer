import {
  Activity,
  AlertTriangle,
  HardDrive,
  LayoutDashboard,
  ScrollText,
  Server,
  Settings,
  Stethoscope,
  type LucideIcon,
} from "lucide-react";

export type DashboardSectionGroup = "triage" | "cluster" | "workload" | "tools";

export interface DashboardSection {
  /** Stable tab id; also the URL segment under /report/:reportId/. */
  id: string;
  label: string;
  description: string;
  icon: LucideIcon;
  group: DashboardSectionGroup;
  /** Second key of the `g <key>` navigation chord. */
  shortcut: string;
}

export const SECTION_GROUP_LABELS: Record<DashboardSectionGroup, string> = {
  triage: "Triage",
  cluster: "Cluster",
  workload: "Workload",
  tools: "Tools",
};

export const SECTION_GROUP_ORDER: DashboardSectionGroup[] = ["triage", "cluster", "workload", "tools"];

export const DASHBOARD_SECTIONS: DashboardSection[] = [
  { id: "overview", label: "Overview", description: "Cluster summary, topology, and top findings", icon: LayoutDashboard, group: "triage", shortcut: "o" },
  { id: "recommendations", label: "Issues", description: "Findings ranked by Sniffer heuristics", icon: AlertTriangle, group: "triage", shortcut: "i" },
  { id: "nodes", label: "Nodes", description: "Per-node health, CPU, and memory", icon: Server, group: "cluster", shortcut: "n" },
  { id: "storage", label: "Storage", description: "Database disk usage and table distribution", icon: HardDrive, group: "cluster", shortcut: "s" },
  { id: "config", label: "Config", description: "Engine variables and host configuration", icon: Settings, group: "cluster", shortcut: "c" },
  { id: "queries", label: "Queries", description: "Long-Running Queries, patterns, and query traces", icon: Activity, group: "workload", shortcut: "q" },
  { id: "logs", label: "Logs", description: "Tracelog stream and search across nodes", icon: ScrollText, group: "workload", shortcut: "l" },
  { id: "diagnostics", label: "Diagnostics", description: "MV_EVENTS, CPU, and network diagnostics", icon: Stethoscope, group: "tools", shortcut: "d" },
];

export const DASHBOARD_SECTION_IDS = DASHBOARD_SECTIONS.map((section) => section.id);

export function findSection(id: string | null | undefined): DashboardSection | undefined {
  return DASHBOARD_SECTIONS.find((section) => section.id === id);
}

export function sectionForShortcut(key: string): DashboardSection | undefined {
  const normalized = key.toLowerCase();
  return DASHBOARD_SECTIONS.find((section) => section.shortcut === normalized);
}

export function groupSections(): Array<{ group: DashboardSectionGroup; label: string; sections: DashboardSection[] }> {
  return SECTION_GROUP_ORDER.map((group) => ({
    group,
    label: SECTION_GROUP_LABELS[group],
    sections: DASHBOARD_SECTIONS.filter((section) => section.group === group),
  }));
}
