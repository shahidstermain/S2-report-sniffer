# Extractable components

## DashboardSidebar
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
