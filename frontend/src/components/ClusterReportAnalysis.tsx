import { useEffect, useMemo, useState, type ReactNode } from "react";
import { ChevronRight } from "lucide-react";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import {
  getReportLogs,
  getReportNodes,
  getReportOverview,
  getReportRecommendations,
  getReportTriage,
} from "@/lib/api";
import {
  NOT_PRESENT,
  type AnalysisSource,
  type ClusterReportAnalysisModel,
  type OverallStatus,
  buildClusterReportAnalysis,
} from "@/lib/clusterReportAnalysis";
import HistoricalAdviceNote from "./HistoricalAdviceNote";

interface ClusterReportAnalysisProps {
  reportId?: string;
  overview?: unknown;
  source?: AnalysisSource;
}

async function loadPayload(request: Promise<{ data: unknown }>): Promise<unknown | null> {
  try {
    const response = await request;
    return response.data;
  } catch {
    return null;
  }
}

function statusVariant(status: OverallStatus): "healthy" | "warning" | "outline" {
  switch (status) {
    case "Healthy":
      return "healthy";
    case "Findings identified":
      return "warning";
    case "Incomplete analysis":
      return "outline";
    default: {
      const unreachable: never = status;
      return unreachable;
    }
  }
}

function severityVariant(severity: string): "critical" | "warning" | "info" | "outline" {
  const value = severity.toLowerCase();
  if (value === "critical" || value === "warning" || value === "info") return value;
  return "outline";
}

const WRAP_ANYWHERE = "whitespace-pre-wrap [overflow-wrap:anywhere]";

function Section({
  title,
  testId,
  children,
  open = false,
}: {
  title: string;
  testId: string;
  children: ReactNode;
  open?: boolean;
}) {
  return (
    <details
      open={open}
      className="group rounded-xl border bg-card text-card-foreground shadow"
      style={{ borderColor: "var(--ss-divider)" }}
      data-testid={testId}
    >
      <summary className="flex cursor-pointer list-none items-center gap-2 px-6 py-4 text-sm font-semibold tracking-tight [&::-webkit-details-marker]:hidden">
        <ChevronRight aria-hidden="true" className="h-4 w-4 shrink-0 text-muted-foreground transition-transform group-open:rotate-90" />
        <span style={{ fontFamily: "Chivo, sans-serif" }}>{title}</span>
      </summary>
      <div className="px-6 pb-5 text-sm">{children}</div>
    </details>
  );
}

function FieldList({ model }: { model: ClusterReportAnalysisModel }) {
  return (
    <dl className="grid gap-3 sm:grid-cols-2">
      {model.overviewFields.map((field) => (
        <div key={field.id} className="min-w-0" data-testid={`overview-${field.id}`}>
          <dt className="text-[10px] font-bold uppercase tracking-widest text-muted-foreground">{field.label}</dt>
          <dd className="mt-1 break-words text-sm">{field.value}</dd>
        </div>
      ))}
    </dl>
  );
}

function AnalysisBody({ model }: { model: ClusterReportAnalysisModel }) {
  return (
    <div className="flex flex-col gap-4" data-testid="cluster-report-analysis">
      <Card className="overflow-hidden shadow-sm" style={{ borderColor: "var(--ss-divider)" }}>
        <CardHeader className="pb-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <CardTitle className="text-base" style={{ fontFamily: "Chivo, sans-serif" }}>
              Report overview
            </CardTitle>
            <Badge variant={statusVariant(model.overallStatus)} data-testid="analysis-overall-status">
              {model.overallStatus}
            </Badge>
          </div>
          <CardDescription>
            Values below come from the saved Cluster Report payloads.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <FieldList model={model} />
        </CardContent>
      </Card>

      <Card className="shadow-sm" style={{ borderColor: "var(--ss-divider)" }}>
        <CardHeader className="pb-3">
          <CardTitle className="text-base" style={{ fontFamily: "Chivo, sans-serif" }}>
            Key findings
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          {model.lead ? (
            <p data-testid="key-findings-lead" className="text-sm leading-6">
              {model.lead}
            </p>
          ) : null}
          {model.noFindingsSentence ? (
            <p data-testid="no-findings-sentence">{model.noFindingsSentence}</p>
          ) : null}
          {model.findingsUnavailable ? (
            <p data-testid="findings-unavailable">
              The recommendations payload was not returned, so this view cannot say whether the report contains findings.
            </p>
          ) : null}
          {model.bullets.length > 0 ? (
            <ul className="space-y-2">
              {model.bullets.map((bullet, index) => (
                <li key={`${bullet.statement}-${index}`} data-testid={`key-finding-${index}`} className="text-sm [overflow-wrap:anywhere]">
                  <span>{bullet.statement}</span>
                  <span className="text-muted-foreground"> · Severity: {bullet.severity}</span>
                  <span className="text-muted-foreground"> · Component or time: {bullet.timeOrComponent}</span>
                </li>
              ))}
            </ul>
          ) : null}
          {model.moreFindingsNote ? (
            <p data-testid="key-findings-more" className="text-sm text-muted-foreground">
              {model.moreFindingsNote}
            </p>
          ) : null}
        </CardContent>
      </Card>

      <Section title="Scope and data coverage" testId="section-coverage">
        <h3 className="mb-1 text-xs font-semibold uppercase tracking-widest text-muted-foreground">Files and sections analyzed</h3>
        {model.sectionsAnalyzed.length > 0 ? (
          <ul className="mb-3 list-disc pl-5">
            {model.sectionsAnalyzed.map((section) => (
              <li key={section}>{section}</li>
            ))}
          </ul>
        ) : (
          <p className="mb-3">{NOT_PRESENT}</p>
        )}
        <p className="mb-2"><span className="font-medium">Time range: </span>{model.timeRange}</p>
        <p className="mb-2"><span className="font-medium">Components: </span>{model.componentsRepresented}</p>
        <h3 className="mb-1 mt-3 text-xs font-semibold uppercase tracking-widest text-muted-foreground">Missing, unreadable, or partial data</h3>
        <ul className="mb-3 list-disc pl-5">
          {model.missingData.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
        <p><span className="font-medium">Data freshness: </span>{model.freshness}</p>
      </Section>

      <Section title="Cluster context" testId="section-context">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[560px] table-fixed text-left text-sm">
            <thead>
              <tr className="border-b text-[10px] uppercase tracking-widest text-muted-foreground" style={{ borderColor: "var(--ss-divider)" }}>
                <th className="w-52 py-2 pr-3 font-semibold">Attribute</th>
                <th className="py-2 pr-3 font-semibold">Observed value</th>
                <th className="w-64 py-2 font-semibold">Source / location</th>
              </tr>
            </thead>
            <tbody>
              {model.contextRows.map((row) => (
                <tr key={row.attribute} className="border-b align-top" style={{ borderColor: "var(--ss-divider)" }}>
                  <th className="py-2 pr-3 font-medium break-words">{row.attribute}</th>
                  <td
                    className="py-2 pr-3 whitespace-pre-wrap break-words"
                    data-testid={`context-${row.attribute.toLowerCase().replace(/[^a-z0-9]+/g, "-")}`}
                  >{row.value}</td>
                  <td className="py-2 break-words text-muted-foreground">{row.source}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Section>

      {model.timeline ? (
        <Section
          title={`Event timeline (${model.timeline.length} ${model.timeline.length === 1 ? "event" : "events"})`}
          testId="section-timeline"
        >
          {model.timelineNote ? (
            <p className="mb-2 text-muted-foreground" data-testid="timeline-note">{model.timelineNote}</p>
          ) : null}
          <div className="overflow-x-auto">
            <table className="w-full min-w-[640px] table-fixed text-left text-sm">
              <thead>
                <tr className="border-b text-[10px] uppercase tracking-widest text-muted-foreground" style={{ borderColor: "var(--ss-divider)" }}>
                  <th className="w-48 py-2 pr-3 font-semibold">Time (with timezone)</th>
                  <th className="w-32 py-2 pr-3 font-semibold">Component</th>
                  <th className="py-2 pr-3 font-semibold">Observed event</th>
                  <th className="w-44 py-2 font-semibold">Evidence source</th>
                </tr>
              </thead>
              <tbody>
                {model.timeline.map((row, index) => (
                  <tr key={`${row.time}-${row.source}-${index}`} className="border-b align-top" style={{ borderColor: "var(--ss-divider)" }}>
                    <td className="py-2 pr-3 font-mono text-xs break-words">{row.time}</td>
                    <td className="py-2 pr-3 break-words">{row.component}</td>
                    <td className="py-2 pr-3 whitespace-pre-wrap break-words">{row.event}</td>
                    <td className="py-2 break-words text-muted-foreground">{row.source}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Section>
      ) : null}

      <Card className="shadow-sm" style={{ borderColor: "var(--ss-divider)" }}>
        <CardHeader className="pb-3">
          <CardTitle className="text-base" style={{ fontFamily: "Chivo, sans-serif" }}>
            Findings{model.findings.length > 0 ? ` (${model.findings.length})` : ""}
          </CardTitle>
          {model.findings.length > 1 ? (
            <CardDescription>Strongest first. Expand a finding for evidence, interpretation, and limitations.</CardDescription>
          ) : null}
        </CardHeader>
        <CardContent className="space-y-2">
          {model.findings.length === 0 ? (
            <p>{model.findingsUnavailable ? "Findings were not loaded." : model.noFindingsSentence}</p>
          ) : (
            model.findings.map((finding, index) => (
              <details
                key={`${finding.id}-${index}`}
                open={index === 0}
                data-testid={`finding-${finding.id}`}
                className="group rounded-md border"
                style={{ borderColor: "var(--ss-divider)" }}
              >
                <summary className="flex cursor-pointer list-none flex-wrap items-center gap-2 px-3 py-2 text-sm [&::-webkit-details-marker]:hidden">
                  <ChevronRight aria-hidden="true" className="h-4 w-4 shrink-0 text-muted-foreground transition-transform group-open:rotate-90" />
                  <Badge variant={severityVariant(finding.severity)}>{finding.severity}</Badge>
                  <span className="text-xs text-muted-foreground">{finding.status}</span>
                  <span className="min-w-0 flex-1 font-semibold [overflow-wrap:anywhere]">
                    {finding.id} - {finding.title}
                  </span>
                </summary>
                {finding.historicalNote !== null ? (
                  <div className="border-t px-3 pt-3" style={{ borderColor: "var(--ss-divider)" }}>
                    <HistoricalAdviceNote
                      finding={{ historical_advice: true, historical_note: finding.historicalNote }}
                      testId={`finding-historical-note-${finding.id}`}
                    />
                  </div>
                ) : null}
                <dl className="space-y-1 border-t px-3 py-3 text-sm [overflow-wrap:anywhere]" style={{ borderColor: "var(--ss-divider)" }}>
                  <div><dt className="inline font-medium">Severity: </dt><dd className="inline">{finding.severity}</dd></div>
                  <div><dt className="inline font-medium">Status: </dt><dd className="inline">{finding.status}</dd></div>
                  <div><dt className="inline font-medium">Component and time: </dt><dd className="inline">{finding.componentAndTime}</dd></div>
                  <div>
                    <dt className="font-medium">Evidence (verbatim)</dt>
                    <dd>
                      <pre
                        data-testid={`finding-evidence-${finding.id}`}
                        className={`mt-1 max-h-40 overflow-auto rounded-md bg-muted/40 p-3 font-mono text-xs ${WRAP_ANYWHERE}`}
                      >{finding.evidence}</pre>
                    </dd>
                  </div>
                  <div><dt className="inline font-medium">Source location: </dt><dd className="inline">{finding.sourceLocation}</dd></div>
                  <div>
                    <dt className="inline font-medium">Interpretation: </dt>
                    <dd className="inline">
                      {finding.interpretation}
                      <span className="block text-muted-foreground" data-testid={`finding-root-cause-${finding.id}`}>{finding.rootCause}</span>
                    </dd>
                  </div>
                  <div><dt className="inline font-medium">Possible impact: </dt><dd className="inline">{finding.impact}</dd></div>
                  <div><dt className="inline font-medium">Confidence: </dt><dd className="inline">{finding.confidence}</dd></div>
                  <div><dt className="inline font-medium">Correlation: </dt><dd className="inline">{finding.correlation}</dd></div>
                  <div><dt className="inline font-medium">Data limitations: </dt><dd className="inline">{finding.limitations}</dd></div>
                </dl>
              </details>
            ))
          )}
        </CardContent>
      </Card>

      <Section title="Evidence details" testId="section-evidence" open={model.evidenceDetails.length > 0}>
        {model.evidenceDetails.length === 0 ? (
          <p>No excerpt exceeded the finding block.</p>
        ) : (
          model.evidenceDetails.map((detail, index) => (
            <div key={`${detail.id}-${index}`} className="mb-4">
              <h3 className="mb-1 text-sm font-semibold [overflow-wrap:anywhere]">{detail.id} - {detail.title}</h3>
              <pre
                data-testid={`evidence-detail-${detail.id}`}
                className={`rounded-md bg-muted/40 p-3 font-mono text-xs ${WRAP_ANYWHERE}`}
              >{detail.text}</pre>
            </div>
          ))
        )}
      </Section>

      <Section title="Not established from the available report" testId="section-gaps">
        <ul className="space-y-2">
          {model.gaps.map((gap) => (
            <li key={`${gap.gap}-${gap.prevents}`}>
              <span className="font-medium">{gap.gap}</span> This prevents {gap.prevents}.
            </li>
          ))}
        </ul>
      </Section>

      <Section title="Analysis notes" testId="section-notes">
        <p className="mb-2"><span className="font-medium">Method: </span>{model.method}</p>
        <p className="mb-2"><span className="font-medium">Automated interpretations reviewed: </span>{model.review}</p>
        <p className="mb-2"><span className="font-medium">Parsing and extraction: </span>{model.parsing}</p>
        <p className="mb-1 font-medium">Comparisons or thresholds:</p>
        <ul className="mb-2 list-disc pl-5 [overflow-wrap:anywhere]" data-testid="analysis-thresholds">
          {model.thresholds.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
        {model.confidenceScale ? <p>{model.confidenceScale}</p> : null}
      </Section>

      <Section title="Appendix" testId="section-appendix">
        <h3 className="mb-1 text-xs font-semibold uppercase tracking-widest text-muted-foreground">Additional excerpts</h3>
        {model.appendixExcerpts.length === 0 ? (
          <p className="mb-3">No additional excerpt was present beyond the finding evidence.</p>
        ) : (
          model.appendixExcerpts.map((excerpt) => (
            <div key={excerpt.id} className="mb-3" data-testid={`appendix-excerpt-${excerpt.id}`}>
              <p className="mb-1 text-xs text-muted-foreground [overflow-wrap:anywhere]">{excerpt.title}</p>
              <pre className={`rounded-md bg-muted/40 p-3 font-mono text-xs ${WRAP_ANYWHERE}`}>{excerpt.text}</pre>
            </div>
          ))
        )}
        <h3 className="mb-1 text-xs font-semibold uppercase tracking-widest text-muted-foreground">Files not analyzed</h3>
        {model.filesNotAnalyzed.length === 0 ? (
          <p className="mb-3">No skipped file was named in the saved report.</p>
        ) : (
          <ul className="mb-3 list-disc pl-5">
            {model.filesNotAnalyzed.map((file) => (
              <li key={file.file}>{file.file}: {file.reason}</li>
            ))}
          </ul>
        )}
        {model.terms.length > 0 ? (
          <>
            <h3 className="mb-1 text-xs font-semibold uppercase tracking-widest text-muted-foreground">Terms</h3>
            <ul className="list-disc pl-5">
              {model.terms.map((term) => (
                <li key={term.term}><span className="font-medium">{term.term}: </span>{term.meaning}</li>
              ))}
            </ul>
          </>
        ) : null}
      </Section>
    </div>
  );
}

export default function ClusterReportAnalysis({ reportId, overview, source }: ClusterReportAnalysisProps) {
  const [fetched, setFetched] = useState<AnalysisSource | null>(null);
  const [phase, setPhase] = useState<"loading" | "ready">(source ? "ready" : "loading");

  useEffect(() => {
    if (source) return undefined;
    if (!reportId) {
      setFetched({ loadNotes: ["Report id was not present."] });
      setPhase("ready");
      return undefined;
    }
    let cancelled = false;
    setPhase("loading");
    const overviewRequest =
      overview !== undefined && overview !== null
        ? Promise.resolve(overview)
        : loadPayload(getReportOverview(reportId));
    Promise.all([
      overviewRequest,
      loadPayload(getReportRecommendations(reportId)),
      loadPayload(getReportTriage(reportId)),
      loadPayload(getReportNodes(reportId)),
      loadPayload(getReportLogs(reportId, { page: 1, page_size: 100 })),
    ]).then(([overviewPayload, recommendations, triage, nodes, logs]) => {
      if (cancelled) return;
      const loadNotes: string[] = [];
      if (recommendations == null) loadNotes.push("The recommendations request did not return a payload.");
      if (triage == null) loadNotes.push("The triage request did not return a payload.");
      if (nodes == null) loadNotes.push("The nodes request did not return a payload.");
      if (logs == null) loadNotes.push("The logs request did not return a payload.");
      setFetched({
        overview: overviewPayload,
        recommendations,
        triage,
        nodes,
        logs,
        loadNotes,
      });
      setPhase("ready");
    });
    return () => {
      cancelled = true;
    };
  }, [overview, reportId, source]);

  const model = useMemo(
    () => buildClusterReportAnalysis(source ?? fetched ?? {}),
    [fetched, source],
  );

  if (!source && phase !== "ready") {
    return (
      <div className="py-6 text-sm text-muted-foreground" data-testid="cluster-report-analysis-loading">
        Loading saved report analysis…
      </div>
    );
  }

  return <AnalysisBody model={model} />;
}
