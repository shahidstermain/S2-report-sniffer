import "@/App.css";
import { lazy, Suspense } from "react";
import { BrowserRouter, Routes, Route } from "react-router-dom";
import { Toaster } from "@/components/ui/sonner";
import ErrorBoundary from "@/components/ErrorBoundary";
import UpdateBanner from "@/components/UpdateBanner";
import TerminologyNormalizer from "@/components/TerminologyNormalizer";
import PageLoader from "@/components/shell/PageLoader";
import { GuidedModeProvider } from "@/guided-mode/GuidedModeProvider";
import GuidedTourOverlay from "@/guided-mode/GuidedTourOverlay";

const ReportList = lazy(() => import("@/pages/ReportList"));
const ReportDashboard = lazy(() => import("@/pages/ReportDashboard"));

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
        <a
          href="#main-content"
          className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-[100] focus:rounded-md focus:bg-card focus:px-3 focus:py-2 focus:text-sm focus:shadow-lg"
        >
          Skip to content
        </a>
        <TerminologyNormalizer />
        <BrowserRouter basename={getRouterBasename()}>
          <GuidedModeProvider>
            <Suspense fallback={<PageLoader />}>
              <Routes>
                <Route path="/" element={<ReportList />} />
                <Route path="/report/:reportId/*" element={<ReportDashboard />} />
              </Routes>
            </Suspense>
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
