import { cn } from "@/lib/utils";
import { tabState, type Capabilities } from "@/lib/product-ui";
import { groupSections } from "@/components/shell/dashboardSections";

export interface DashboardNavProps {
  activeTab: string;
  capabilities: Capabilities;
  /** Number of findings; rendered as a count badge on Issues. `null` hides it. */
  issueCount: number | null;
  onSelect: (tabId: string) => void;
}

/**
 * Grouped dashboard section navigation (Triage / Cluster / Workload / Tools).
 * Keeps the `dashboard-tabs` / `tab-<id>` test ids and guided-tour attributes.
 */
export default function DashboardNav({ activeTab, capabilities, issueCount, onSelect }: DashboardNavProps) {
  return (
    <nav
      aria-label="Dashboard sections"
      className="flex flex-col gap-4 px-2 py-3"
      data-testid="dashboard-tabs"
      data-guide-id="dashboard.tabs"
    >
      {groupSections().map(({ group, label, sections }) => (
        <div key={group} role="group" aria-labelledby={`nav-group-${group}`}>
          <p
            id={`nav-group-${group}`}
            className="px-3 pb-1 text-[10px] font-semibold uppercase tracking-[0.14em] text-white/40"
          >
            {label}
          </p>
          <ul className="flex flex-col gap-0.5">
            {sections.map((section) => {
              const Icon = section.icon;
              const isActive = activeTab === section.id;
              const capability = tabState(section.id, capabilities);
              const showCount = section.id === "recommendations" && issueCount != null && issueCount > 0;
              return (
                <li key={section.id}>
                  <button
                    type="button"
                    onClick={() => onSelect(section.id)}
                    className={cn("sidebar-item group w-full rounded-r-md text-left", isActive && "active")}
                    aria-current={isActive ? "page" : undefined}
                    title={capability.available ? section.description : capability.reason}
                    data-testid={`tab-${section.id}`}
                    data-guide-available={capability.available ? "true" : "false"}
                  >
                    <Icon aria-hidden="true" className="size-4 shrink-0" />
                    <span className="truncate">{section.label}</span>
                    <span className="ml-auto flex items-center gap-1.5">
                      {!capability.available && (
                        <span className="text-[9px] uppercase tracking-wide text-white/40">No data</span>
                      )}
                      {showCount && (
                        <span
                          className="rounded-full bg-[#FB565B]/20 px-1.5 text-[10px] font-bold tabular-nums text-[#FB565B]"
                          aria-label={`${issueCount} findings`}
                        >
                          {issueCount}
                        </span>
                      )}
                      <kbd
                        aria-hidden="true"
                        className="hidden font-mono text-[10px] text-white/30 group-hover:inline group-focus-visible:inline"
                      >
                        g {section.shortcut}
                      </kbd>
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </nav>
  );
}
