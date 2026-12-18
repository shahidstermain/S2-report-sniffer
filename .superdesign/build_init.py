"""Generate .superdesign/init/*.md context files from the frontend source."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FE = ROOT / "frontend"
OUT = ROOT / ".superdesign" / "init"
OUT.mkdir(parents=True, exist_ok=True)


def block(rel: str, lang: str = "jsx") -> str:
    src = (FE / rel).read_text()
    return f"### `frontend/{rel}`\n\n```{lang}\n{src}\n```\n\n"


header = "# {}\n\nFramework: React 18 + Vite 7 + React Router v7, Tailwind CSS 3 + shadcn/ui (Radix), lucide-react icons, sonner toasts.\n\n"

components = header.format("Components (shared UI primitives)")
for name in ["button", "card", "badge", "input", "table", "tabs", "toggle-group", "progress", "skeleton", "alert", "separator", "scroll-area"]:
    components += f"## {name}\n\n" + block(f"src/components/ui/{name}.jsx")
components += "## utils (cn)\n\n" + block("src/lib/utils.ts", "ts")
(OUT / "components.md").write_text(components)

layouts = header.format("Layouts")
layouts += (
    "No dedicated layout component exists; each page owns its shell.\n\n"
    "- `ReportList.jsx` renders a sticky top header (logo, title, last-updated, refresh, help, theme toggle) + centered `max-w-7xl` main.\n"
    "- `ReportDashboard.jsx` renders a fixed dark sidebar (`.sidebar`, 220px) with logo, help, back link, report summary, export buttons, and the tab nav; main content on the right. Mobile: top bar + slide-in sidebar.\n\n"
)
layouts += block("src/App.jsx")
layouts += block("src/pages/ReportDashboard.jsx")
layouts += block("src/components/dashboard/ThemeToggle.jsx")
(OUT / "layouts.md").write_text(layouts)

routes = header.format("Routes")
routes += (
    "| Path | Component | Notes |\n|---|---|---|\n"
    "| `/` | `src/pages/ReportList.jsx` | Landing: KPIs, upload dropzone, import-from-path, privacy toggles, reports table with search/sort/filter, compare two reports |\n"
    "| `/report/:reportId/*` | `src/pages/ReportDashboard.jsx` | Dashboard; sub-path selects tab: overview, recommendations (Issues), diagnostics, nodes, storage, queries, logs, log-search, config, disk-intelligence, queries/trace/:id |\n\n"
    "Router basename is `/ui` when served by FastAPI.\n\n"
)
routes += block("src/App.jsx")
(OUT / "routes.md").write_text(routes)

theme = "# Theme\n\n## Part 1 — Token summary\n\n"
theme += (
    "Brand: SingleStore Purple 700 `#820DDF` (light primary, fills behind white text), Purple 500 `#D199FF` (dark-mode text/icons accent), Purple 900 `#360061`.\n"
    "Healthy/success chart color: `#00d992`. Semantic: critical `#F44336`, warning `#FF9800`, info `#2979FF`.\n\n"
    "shadcn HSL tokens (light `:root`): background 244 28% 97%, foreground 240 27% 8%, card 0 0% 100%, primary 273 89% 46%, muted 244 18% 94%, muted-foreground 240 8% 43%, accent 273 100% 97%, border 244 16% 87%, radius 0.75rem.\n"
    "Dark `.dark`: background 240 25% 5% (~#0B0B12), card 240 18% 8%, foreground 240 20% 96%, primary 273 89% 60%, muted 240 14% 13%, muted-foreground 220 9% 62%, border 240 13% 18%.\n"
    "Custom vars (App.css): --surface-bg, --surface-card, --text-primary/secondary/muted, --border-default/strong; dark: surface-bg #0B0B12, surface-card #14141C, text-secondary #B8B3B0 (warm parchment), text-muted #8B949E, border-strong #3D3A39 (warm charcoal).\n"
    "Fonts: Inter (UI/body), system-ui headings, SFMono/JetBrains Mono for code. Spacing base 8px. Card radius 8–12px; pills for badges.\n"
    "Sidebar: --ss-charcoal #1A1A2E (light) / #050507 (dark), active item has 3px purple left border.\n\n"
    "## Part 2 — Raw sources\n\n"
)
theme += block("tailwind.config.cjs", "js")
theme += block("src/index.css", "css")
theme += block("src/App.css", "css")
theme += block("src/hooks/useTheme.ts", "ts")
(OUT / "theme.md").write_text(theme)

pages = header.format("Pages (dependency trees)")
pages += """## / (Report list)
Entry: frontend/src/pages/ReportList.jsx
Dependencies:
- frontend/src/components/dashboard/KpiStrip.jsx
  - frontend/src/components/ui/card.jsx
- frontend/src/components/dashboard/ThemeToggle.jsx
  - frontend/src/hooks/useTheme.ts
- frontend/src/guided-mode/HelpMenu.jsx
- frontend/src/guided-mode/ExplainPagePanel.jsx
- frontend/src/lib/dashboard-utils.ts
- frontend/src/lib/utils-sdb.ts
- frontend/src/components/ui/{badge,button,card,input,progress,separator,skeleton,table,toggle-group,alert-dialog}.jsx

## /report/:reportId/* (Report dashboard)
Entry: frontend/src/pages/ReportDashboard.jsx
Dependencies:
- frontend/src/guided-mode/HelpMenu.jsx
- frontend/src/guided-mode/ExplainPagePanel.jsx
- frontend/src/lib/product-ui.ts
- frontend/src/lib/utils-sdb.ts
- frontend/src/components/ui/{card,button,badge,progress,separator,scroll-area,alert,skeleton}.jsx
- lazy panels (data internals, out of redesign scope):
  - frontend/src/components/ClusterOverview.tsx
  - frontend/src/components/InsightsPanel.jsx
  - frontend/src/components/Recommendations.jsx
  - frontend/src/components/DiagnosticsDashboard.jsx
  - frontend/src/components/NodeHealth.jsx
  - frontend/src/components/StorageDistribution.jsx
  - frontend/src/components/WorkloadQueries.jsx
  - frontend/src/components/LogExplorer.jsx / LogSearch.jsx
  - frontend/src/components/ConfigHealth.jsx
"""
(OUT / "pages.md").write_text(pages)

extract = "# Extractable components\n\n"
extract += """## DashboardSidebar
- Source: `frontend/src/pages/ReportDashboard.jsx` (aside.sidebar)
- Category: layout
- Description: Dark left rail with SingleStore logo, back link, report summary, exports, section nav
- Extractable props: activeItem (string, default: "overview"), issueCount (number, default: 0)
- Hardcoded: logo, nav labels/icons (Overview, Issues, Diagnostics, Nodes, Storage, Queries, Logs, Config)

## AppHeader
- Source: `frontend/src/pages/ReportList.jsx` (header.sticky)
- Category: layout
- Description: Sticky top bar with logo, "Report Sniffer" title, last-updated, refresh, help, theme toggle
- Extractable props: none
- Hardcoded: logo, title, icons

## KpiStrip
- Source: `frontend/src/components/dashboard/KpiStrip.jsx`
- Category: basic
- Description: 6 clickable KPI cards that filter the report table
- Extractable props: activeFilter (string, default: "all")
"""
(OUT / "extractable-components.md").write_text(extract)

for f in sorted(OUT.iterdir()):
    print(f.name, f.stat().st_size)
