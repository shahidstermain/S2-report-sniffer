import StatePanel from "@/components/shell/StatePanel";

/** Route-level Suspense fallback while a lazily loaded page chunk downloads. */
export default function PageLoader({ label = "Loading…" }: { label?: string }) {
  return <StatePanel tone="loading" title={label} fullScreen testId="page-loader" />;
}
