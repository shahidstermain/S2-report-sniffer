# Routes

Framework: React 18 + Vite 7 + React Router v7, Tailwind CSS 3 + shadcn/ui (Radix), lucide-react icons, sonner toasts.

| Path | Component | Notes |
|---|---|---|
| `/` | `src/pages/ReportList.jsx` | Landing: KPIs, upload dropzone, import-from-path, privacy toggles, reports table with search/sort/filter, compare two reports |
| `/report/:reportId/*` | `src/pages/ReportDashboard.jsx` | Dashboard; sub-path selects tab: overview, recommendations (Issues), diagnostics, nodes, storage, queries, logs, log-search, config, disk-intelligence, queries/trace/:id |

Router basename is `/ui` when served by FastAPI.

### `frontend/src/App.jsx`

```jsx
import "@/App.css";
import { BrowserRouter, Routes, Route } from "react-router-dom";
import ReportList from "@/pages/ReportList";
import ReportDashboard from "@/pages/ReportDashboard";
import { Toaster } from "@/components/ui/sonner";
import ErrorBoundary from "@/components/ErrorBoundary";
import UpdateBanner from "@/components/UpdateBanner";
import TerminologyNormalizer from "@/components/TerminologyNormalizer";
import { GuidedModeProvider } from "@/guided-mode/GuidedModeProvider";
import GuidedTourOverlay from "@/guided-mode/GuidedTourOverlay";

function getRouterBasename() {
  if (typeof window === "undefined") return "/";
  const p = window.location?.pathname || "/";
  if (p === "/ui" || p.startsWith("/ui/")) return "/ui";
  return "/";
}

function App() {
  return (
    <ErrorBoundary>
      <div className="App">
        <TerminologyNormalizer />
        <BrowserRouter basename={getRouterBasename()}>
          <GuidedModeProvider>
            <Routes>
              <Route path="/" element={<ReportList />} />
              <Route path="/report/:reportId/*" element={<ReportDashboard />} />
            </Routes>
            <GuidedTourOverlay />
          </GuidedModeProvider>
        </BrowserRouter>
        <Toaster position="top-right" />
        <UpdateBanner />
      </div>
    </ErrorBoundary>
  );
}

export default App;

```

