# Pages (dependency trees)

Framework: React 18 + Vite 7 + React Router v7, Tailwind CSS 3 + shadcn/ui (Radix), lucide-react icons, sonner toasts.

## / (Report list)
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
