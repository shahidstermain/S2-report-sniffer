import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { ChevronRight, Download, FileText, Menu, Search, ShieldCheck } from "lucide-react";
import { Button } from "@/components/ui/button";
import HelpMenu from "@/guided-mode/HelpMenu";
import ThemeToggle from "@/components/dashboard/ThemeToggle";
import { cn } from "@/lib/utils";

export interface ContextChip {
  id: string;
  label: ReactNode;
  title?: string;
  tone?: "neutral" | "privacy" | "partial";
}

export interface DashboardContextBarProps {
  reportName: string;
  sectionLabel: string;
  chips: ContextChip[];
  exporting: "markdown" | "html" | null;
  onExport: (format: "markdown" | "html") => void;
  onOpenPalette: () => void;
  onToggleSidebar: () => void;
}

const CHIP_TONE: Record<NonNullable<ContextChip["tone"]>, string> = {
  neutral: "border-border text-muted-foreground",
  privacy: "border-emerald-500/30 text-emerald-700 dark:text-emerald-300",
  partial: "border-amber-500/40 text-amber-700 dark:text-amber-300",
};

/**
 * Sticky top bar for the report dashboard: breadcrumb, persistent report context
 * (version, nodes, package, privacy), palette trigger, exports, help, and theme.
 */
export default function DashboardContextBar({
  reportName,
  sectionLabel,
  chips,
  exporting,
  onExport,
  onOpenPalette,
  onToggleSidebar,
}: DashboardContextBarProps) {
  return (
    <header
      className="sticky top-0 z-30 border-b bg-background/90 backdrop-blur supports-[backdrop-filter]:bg-background/75"
      data-testid="dashboard-context-bar"
    >
      <div className="flex min-h-14 flex-wrap items-center gap-x-3 gap-y-2 px-3 py-2 sm:px-4 lg:px-6">
        <Button
          variant="outline"
          size="icon"
          className="lg:hidden"
          onClick={onToggleSidebar}
          aria-label="Toggle navigation"
        >
          <Menu />
        </Button>
        <nav aria-label="Breadcrumb" className="min-w-0 flex-1">
          <ol className="flex min-w-0 items-center gap-1.5 text-[13px]">
            <li className="hidden sm:block">
              <Link to="/" className="rounded-sm text-muted-foreground hover:text-foreground focus-visible:outline-2">
                Cluster Reports
              </Link>
            </li>
            <li aria-hidden="true" className="hidden text-muted-foreground sm:block">
              <ChevronRight className="size-3.5" />
            </li>
            <li className="min-w-0 truncate font-medium text-foreground" title={reportName}>
              {reportName}
            </li>
            <li aria-hidden="true" className="text-muted-foreground">
              <ChevronRight className="size-3.5" />
            </li>
            <li aria-current="page" className="shrink-0 text-[var(--ss-purple)]">
              {sectionLabel}
            </li>
          </ol>
          {chips.length > 0 && (
            <ul className="mt-1 flex flex-wrap items-center gap-1.5" aria-label="Report context">
              {chips.map((chip) => (
                <li
                  key={chip.id}
                  title={chip.title}
                  className={cn(
                    "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 font-mono text-[10px]",
                    CHIP_TONE[chip.tone ?? "neutral"],
                  )}
                >
                  {chip.tone === "privacy" && <ShieldCheck aria-hidden="true" className="size-3" />}
                  {chip.label}
                </li>
              ))}
            </ul>
          )}
        </nav>
        <div className="flex items-center gap-1.5">
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={onOpenPalette}
            className="hidden gap-2 text-muted-foreground md:inline-flex"
            aria-label="Jump to section, Cluster Report, or action"
            aria-keyshortcuts="Meta+K Control+K"
            data-testid="open-command-palette"
          >
            <Search aria-hidden="true" />
            Jump to…
            <kbd className="rounded bg-muted px-1 font-mono text-[10px]">⌘K</kbd>
          </Button>
          <div className="flex items-center gap-1.5" data-guide-id="dashboard.exports">
            <Button
              size="sm"
              variant="outline"
              onClick={() => onExport("markdown")}
              disabled={Boolean(exporting)}
              title="Export a Markdown summary of this Cluster Report"
            >
              <FileText aria-hidden="true" /> {exporting === "markdown" ? "Saving…" : "Markdown"}
            </Button>
            <Button
              size="sm"
              variant="outline"
              onClick={() => onExport("html")}
              disabled={Boolean(exporting)}
              title="Export an HTML report of this Cluster Report"
            >
              <Download aria-hidden="true" /> {exporting === "html" ? "Saving…" : "HTML"}
            </Button>
          </div>
          <HelpMenu compact />
          <ThemeToggle />
        </div>
      </div>
    </header>
  );
}
