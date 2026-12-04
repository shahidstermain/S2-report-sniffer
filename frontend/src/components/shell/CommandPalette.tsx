import { useEffect, useState } from "react";
import { ArrowLeft, FileArchive, type LucideIcon } from "lucide-react";
import { listReports } from "@/lib/api";
import { tabState, type Capabilities } from "@/lib/product-ui";
import { DASHBOARD_SECTIONS } from "@/components/shell/dashboardSections";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
  CommandSeparator,
  CommandShortcut,
} from "@/components/ui/command";

export interface PaletteAction {
  id: string;
  label: string;
  icon: LucideIcon;
  onRun: () => void;
  disabled?: boolean;
}

interface ReportOption {
  id: string;
  report_name?: string;
  status?: string;
  version?: string;
  node_count?: number | null;
}

export interface CommandPaletteProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  activeTab: string;
  capabilities: Capabilities;
  currentReportId: string;
  onSelectSection: (tabId: string) => void;
  onSelectReport: (reportId: string) => void;
  onBackToReports: () => void;
  actions?: PaletteAction[];
}

/**
 * ⌘K palette: jump to a dashboard section, switch to another ready Cluster Report,
 * or run a report action (exports, theme). Report options load when opened.
 */
export default function CommandPalette({
  open,
  onOpenChange,
  activeTab,
  capabilities,
  currentReportId,
  onSelectSection,
  onSelectReport,
  onBackToReports,
  actions = [],
}: CommandPaletteProps) {
  const [reports, setReports] = useState<ReportOption[] | null>(null);

  useEffect(() => {
    if (!open) return undefined;
    let cancelled = false;
    listReports()
      .then((res) => {
        if (cancelled) return;
        const rows: ReportOption[] = Array.isArray(res.data) ? res.data : [];
        setReports(rows.filter((r) => r.status === "ready" && r.id !== currentReportId));
      })
      .catch(() => {
        if (!cancelled) setReports([]);
      });
    return () => {
      cancelled = true;
    };
  }, [open, currentReportId]);

  const run = (fn: () => void) => {
    onOpenChange(false);
    fn();
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="overflow-hidden p-0 sm:max-w-xl" data-testid="command-palette">
        <DialogTitle className="sr-only">Jump to</DialogTitle>
        <DialogDescription className="sr-only">
          Search dashboard sections, other Cluster Reports, and report actions.
        </DialogDescription>
        <Command className="[&_[cmdk-group-heading]]:text-[10px] [&_[cmdk-group-heading]]:uppercase [&_[cmdk-group-heading]]:tracking-[0.12em]">
          <CommandInput placeholder="Jump to a section, Cluster Report, or action…" />
          <CommandList className="max-h-[420px]">
            <CommandEmpty>No matches.</CommandEmpty>
            <CommandGroup heading="Sections">
              {DASHBOARD_SECTIONS.map((section) => {
                const Icon = section.icon;
                const capability = tabState(section.id, capabilities);
                return (
                  <CommandItem
                    key={section.id}
                    value={`section ${section.label} ${section.description}`}
                    disabled={!capability.available}
                    onSelect={() => run(() => onSelectSection(section.id))}
                    data-testid={`palette-section-${section.id}`}
                  >
                    <Icon aria-hidden="true" />
                    <span>{section.label}</span>
                    <span className="truncate text-xs text-muted-foreground">
                      {capability.available ? section.description : capability.reason}
                    </span>
                    {activeTab === section.id ? (
                      <CommandShortcut>current</CommandShortcut>
                    ) : (
                      <CommandShortcut>g {section.shortcut}</CommandShortcut>
                    )}
                  </CommandItem>
                );
              })}
            </CommandGroup>
            <CommandSeparator />
            <CommandGroup heading="Actions">
              <CommandItem value="action all cluster reports back" onSelect={() => run(onBackToReports)}>
                <ArrowLeft aria-hidden="true" />
                <span>All Cluster Reports</span>
              </CommandItem>
              {actions.map((action) => {
                const Icon = action.icon;
                return (
                  <CommandItem
                    key={action.id}
                    value={`action ${action.label}`}
                    disabled={action.disabled}
                    onSelect={() => run(action.onRun)}
                  >
                    <Icon aria-hidden="true" />
                    <span>{action.label}</span>
                  </CommandItem>
                );
              })}
            </CommandGroup>
            <CommandSeparator />
            <CommandGroup heading="Switch Cluster Report">
              {reports == null ? (
                <CommandItem value="loading reports" disabled>
                  <span className="text-xs text-muted-foreground">Loading Cluster Reports…</span>
                </CommandItem>
              ) : reports.length === 0 ? (
                <CommandItem value="no other reports" disabled>
                  <span className="text-xs text-muted-foreground">No other ready Cluster Reports</span>
                </CommandItem>
              ) : (
                reports.map((report) => (
                  <CommandItem
                    key={report.id}
                    value={`report ${report.report_name || ""} ${report.id} ${report.version || ""}`}
                    onSelect={() => run(() => onSelectReport(report.id))}
                  >
                    <FileArchive aria-hidden="true" />
                    <span className="truncate">{report.report_name || "Cluster Report"}</span>
                    <span className="font-mono text-[10px] text-muted-foreground">{report.id.slice(0, 8)}</span>
                    <CommandShortcut>
                      {report.version ? `v${report.version}` : "—"} · {report.node_count ?? "—"} nodes
                    </CommandShortcut>
                  </CommandItem>
                ))
              )}
            </CommandGroup>
          </CommandList>
        </Command>
      </DialogContent>
    </Dialog>
  );
}
