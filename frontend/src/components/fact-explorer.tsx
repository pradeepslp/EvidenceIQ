"use client";

import * as React from "react";
import {
  Sparkles,
  Search,
  Loader2,
  AlertTriangle,
  CheckCircle2,
  ShieldCheck,
  Users,
  FileText,
  Lock,
  Cpu,
} from "lucide-react";
import { api, ApiError } from "@/lib/api";
import type {
  AnalyzeCaseSummary,
  CaseItem,
  FactItem,
  ModelRun,
  ResolvedEntity,
} from "@/lib/types";
import { formatDate, formatRoleLabel } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Input, Select } from "@/components/ui/input";

interface FactExplorerProps {
  cases: CaseItem[];
  selectedCaseId: string | null;
  onSelectCase: (caseId: string) => void;
  orgExternalAiApproved: boolean;
  onAnalysisComplete?: () => void;
}

const ANALYZE_ROLES = new Set(["owner", "admin", "lead_investigator", "analyst"]);

export function FactExplorer({
  cases,
  selectedCaseId,
  onSelectCase,
  orgExternalAiApproved,
  onAnalysisComplete,
}: FactExplorerProps) {
  const activeCase = cases.find((c) => c.id === selectedCaseId) ?? cases[0] ?? null;
  const canAnalyze = activeCase ? ANALYZE_ROLES.has(activeCase.effective_role) : false;

  const [tab, setTab] = React.useState<"facts" | "entities" | "runs">("facts");
  const [facts, setFacts] = React.useState<FactItem[]>([]);
  const [entities, setEntities] = React.useState<ResolvedEntity[]>([]);
  const [modelRuns, setModelRuns] = React.useState<ModelRun[]>([]);
  const [loading, setLoading] = React.useState(false);
  const [analyzing, setAnalyzing] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [summary, setSummary] = React.useState<AnalyzeCaseSummary | null>(null);

  const [query, setQuery] = React.useState("");
  const [uncertaintyFilter, setUncertaintyFilter] = React.useState("");

  const loadData = React.useCallback(async (caseId: string) => {
    setLoading(true);
    setError(null);
    try {
      const [f, e, r] = await Promise.all([
        api.listFacts(caseId),
        api.listEntities(caseId),
        api.listModelRuns(caseId),
      ]);
      setFacts(f);
      setEntities(e);
      setModelRuns(r);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load extracted intelligence.");
    } finally {
      setLoading(false);
    }
  }, []);

  React.useEffect(() => {
    if (!activeCase) return;
    setSummary(null);
    void loadData(activeCase.id);
  }, [activeCase?.id, loadData]);

  async function handleRunAnalysis() {
    if (!activeCase) return;
    setError(null);
    setSummary(null);
    setAnalyzing(true);
    try {
      const result = await api.analyzeCase(activeCase.id);
      setSummary(result);
      await loadData(activeCase.id);
      onAnalysisComplete?.();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Analysis failed.");
    } finally {
      setAnalyzing(false);
    }
  }

  const filteredFacts = React.useMemo(() => {
    const q = query.trim().toLowerCase();
    return facts.filter((f) => {
      if (uncertaintyFilter && f.uncertainty_level !== uncertaintyFilter) return false;
      if (!q) return true;
      return (
        f.statement.toLowerCase().includes(q) ||
        f.subject.toLowerCase().includes(q) ||
        f.object_value.toLowerCase().includes(q) ||
        f.document_filename.toLowerCase().includes(q) ||
        f.actor_names.some((a) => a.toLowerCase().includes(q))
      );
    });
  }, [facts, query, uncertaintyFilter]);

  if (cases.length === 0) {
    return (
      <Card className="border-dashed">
        <CardHeader>
          <CardTitle>No Investigation Cases Available</CardTitle>
          <CardDescription>Create a case and extract evidence before running analysis.</CardDescription>
        </CardHeader>
      </Card>
    );
  }

  const ambiguousCount = entities.filter((e) => e.ambiguous).length;

  return (
    <div className="space-y-5">
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div>
          <h2 className="text-base font-semibold">Fact Explorer &amp; Entity Resolution</h2>
          <p className="text-xs text-muted-foreground">
            Every extracted claim is linked to a verbatim source excerpt verified against the exact
            extracted document page. All items are potential findings pending human review.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 shrink-0">
          <Select
            value={activeCase?.id ?? ""}
            onChange={(e) => onSelectCase(e.target.value)}
            className="w-64 text-xs"
          >
            {cases.map((c) => (
              <option key={c.id} value={c.id}>
                {c.case_number} — {c.title}
              </option>
            ))}
          </Select>
          {canAnalyze && (
            <Button size="sm" disabled={analyzing} onClick={() => void handleRunAnalysis()}>
              {analyzing ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Sparkles className="h-3.5 w-3.5" />
              )}
              {analyzing ? "Analyzing..." : "Run Hybrid Analysis"}
            </Button>
          )}
        </div>
      </div>

      {/* AI Governance Notice */}
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <Badge
          variant={
            orgExternalAiApproved && activeCase?.allow_external_ai ? "warning" : "success"
          }
        >
          <Lock className="h-3 w-3" />
          {orgExternalAiApproved && activeCase?.allow_external_ai
            ? "Hybrid Mode: Deterministic + Gated Gemini API (if server enabled)"
            : "Local Deterministic Mode (zero external data egress)"}
        </Badge>
        {ambiguousCount > 0 && (
          <Badge variant="warning">
            <AlertTriangle className="h-3 w-3" />
            {ambiguousCount} ambiguous entit{ambiguousCount > 1 ? "ies" : "y"} flagged
          </Badge>
        )}
      </div>

      {error && (
        <div className="flex items-start gap-2 rounded-md border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-700">
          <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" />
          <span>{error}</span>
        </div>
      )}

      {summary && (
        <Card className="border-emerald-300 bg-emerald-50/40">
          <CardContent className="p-4 flex flex-wrap items-center gap-4 text-xs">
            <CheckCircle2 className="h-5 w-5 text-emerald-600 shrink-0" />
            <div className="space-y-0.5">
              <div className="font-semibold text-foreground">
                Analysis complete ({summary.latency_ms} ms · {summary.provider})
              </div>
              <div className="text-muted-foreground">
                {summary.documents_analyzed} docs · {summary.facts_extracted} cited facts ·{" "}
                {summary.findings_created} cross-document findings · {summary.entities_resolved}{" "}
                entities resolved
                {summary.ambiguous_entities.length > 0 &&
                  ` · ambiguous: ${summary.ambiguous_entities.join(", ")}`}
              </div>
            </div>
          </CardContent>
        </Card>
      )}

      {/* Sub-navigation Tabs */}
      <div className="flex items-center gap-2 border-b border-border pb-2">
        <Button
          size="sm"
          variant={tab === "facts" ? "default" : "ghost"}
          onClick={() => setTab("facts")}
        >
          <FileText className="h-3.5 w-3.5" />
          Extracted Facts ({facts.length})
        </Button>
        <Button
          size="sm"
          variant={tab === "entities" ? "default" : "ghost"}
          onClick={() => setTab("entities")}
        >
          <Users className="h-3.5 w-3.5" />
          Resolved Entities ({entities.length})
        </Button>
        <Button
          size="sm"
          variant={tab === "runs" ? "default" : "ghost"}
          onClick={() => setTab("runs")}
        >
          <Cpu className="h-3.5 w-3.5" />
          Model Runs ({modelRuns.length})
        </Button>
      </div>

      {/* FACTS TAB */}
      {tab === "facts" && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-3">
            <div className="relative flex-1 min-w-[220px]">
              <Search className="h-3.5 w-3.5 text-muted-foreground absolute left-3 top-2.5" />
              <Input
                placeholder="Search statements, actors, amounts, or documents..."
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                className="pl-8 text-xs"
              />
            </div>
            <Select
              value={uncertaintyFilter}
              onChange={(e) => setUncertaintyFilter(e.target.value)}
              className="w-44 text-xs"
            >
              <option value="">All Certainty Levels</option>
              <option value="stated">Stated</option>
              <option value="hedged">Hedged / Uncertain</option>
            </Select>
          </div>

          {loading ? (
            <div className="py-10 flex items-center justify-center text-xs text-muted-foreground gap-2">
              <Loader2 className="h-4 w-4 animate-spin" />
              Loading facts...
            </div>
          ) : filteredFacts.length === 0 ? (
            <Card className="border-dashed">
              <CardContent className="p-10 text-center text-xs text-muted-foreground">
                No extracted facts yet. Click <strong>Run Hybrid Analysis</strong> after uploading and
                extracting evidence files.
              </CardContent>
            </Card>
          ) : (
            <div className="space-y-3">
              {filteredFacts.map((fact) => (
                <Card key={fact.id}>
                  <CardContent className="p-4 space-y-2.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Badge variant="info">{fact.predicate}</Badge>
                        <Badge variant="neutral">{fact.subject}</Badge>
                        {fact.event_time_text && (
                          <Badge variant="neutral">Date: {fact.event_time_text}</Badge>
                        )}
                        {fact.location_text && (
                          <Badge variant="neutral">Loc: {fact.location_text}</Badge>
                        )}
                        <Badge
                          variant={fact.uncertainty_level === "hedged" ? "warning" : "neutral"}
                        >
                          {fact.uncertainty_level === "hedged" ? "Hedged / Uncertain" : "Stated"}
                        </Badge>
                      </div>
                      {fact.source_excerpt && (
                        <Badge
                          variant={fact.source_excerpt.verified_in_source ? "success" : "danger"}
                        >
                          <ShieldCheck className="h-3 w-3" />
                          {fact.document_filename} · p.{fact.source_excerpt.page_number}
                        </Badge>
                      )}
                    </div>

                    <p className="text-xs text-foreground leading-relaxed">{fact.statement}</p>

                    {fact.actor_names.length > 0 && (
                      <div className="text-[11px] text-muted-foreground">
                        Entities: <span className="font-medium text-foreground">{fact.actor_names.join(", ")}</span>
                      </div>
                    )}

                    {fact.source_excerpt && (
                      <blockquote className="rounded border-l-2 border-primary/50 bg-slate-50 px-3 py-2 text-[11px] font-mono text-slate-700">
                        &ldquo;{fact.source_excerpt.quoted_text}&rdquo;
                      </blockquote>
                    )}
                  </CardContent>
                </Card>
              ))}
            </div>
          )}
        </div>
      )}

      {/* ENTITIES TAB */}
      {tab === "entities" && (
        <Card>
          <CardContent className="p-0">
            {entities.length === 0 ? (
              <div className="p-10 text-center text-xs text-muted-foreground">
                No entities extracted yet.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="bg-muted/60 text-muted-foreground border-b border-border">
                    <tr>
                      <th className="px-4 py-2.5 font-medium">Canonical Entity</th>
                      <th className="px-4 py-2.5 font-medium">Type</th>
                      <th className="px-4 py-2.5 font-medium">Aliases</th>
                      <th className="px-4 py-2.5 font-medium">Mentions / Docs</th>
                      <th className="px-4 py-2.5 font-medium">Resolution Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {entities.map((ent, idx) => (
                      <tr key={`${ent.entity_type}-${ent.canonical_name}-${idx}`}>
                        <td className="px-4 py-3 font-medium">{ent.canonical_name}</td>
                        <td className="px-4 py-3">
                          <Badge variant="neutral">{ent.entity_type}</Badge>
                        </td>
                        <td className="px-4 py-3 text-muted-foreground">
                          {ent.aliases.join(", ")}
                        </td>
                        <td className="px-4 py-3 text-muted-foreground">
                          {ent.mention_count} across {ent.document_ids.length} doc
                          {ent.document_ids.length !== 1 ? "s" : ""}
                        </td>
                        <td className="px-4 py-3">
                          {ent.ambiguous ? (
                            <div className="space-y-1">
                              <Badge variant="warning">Ambiguous</Badge>
                              {ent.ambiguity_note && (
                                <p className="text-[11px] text-amber-800 max-w-md">
                                  {ent.ambiguity_note}
                                </p>
                              )}
                            </div>
                          ) : (
                            <Badge variant="success">Resolved</Badge>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </CardContent>
        </Card>
      )}

      {/* MODEL RUNS TAB */}
      {tab === "runs" && (
        <Card>
          <CardContent className="p-0">
            {modelRuns.length === 0 ? (
              <div className="p-10 text-center text-xs text-muted-foreground">
                No analysis runs recorded for this case yet.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="bg-muted/60 text-muted-foreground border-b border-border">
                    <tr>
                      <th className="px-4 py-2.5 font-medium">Provider / Model</th>
                      <th className="px-4 py-2.5 font-medium">Purpose</th>
                      <th className="px-4 py-2.5 font-medium">DPA Approved</th>
                      <th className="px-4 py-2.5 font-medium">Schema Valid</th>
                      <th className="px-4 py-2.5 font-medium">Latency</th>
                      <th className="px-4 py-2.5 font-medium">Run Time</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {modelRuns.map((run) => (
                      <tr key={run.id}>
                        <td className="px-4 py-3">
                          <div className="font-medium">{run.provider}</div>
                          <div className="font-mono text-[11px] text-muted-foreground">
                            {run.model_name} ({run.prompt_version})
                          </div>
                        </td>
                        <td className="px-4 py-3 text-muted-foreground">
                          {formatRoleLabel(run.purpose)}
                        </td>
                        <td className="px-4 py-3">
                          <Badge variant={run.data_processing_approved ? "warning" : "success"}>
                            {run.data_processing_approved ? "Yes (DPA)" : "Local Only"}
                          </Badge>
                        </td>
                        <td className="px-4 py-3">
                          <Badge variant={run.output_schema_valid ? "success" : "danger"}>
                            {run.output_schema_valid ? "Valid" : "Invalid"}
                          </Badge>
                        </td>
                        <td className="px-4 py-3 text-muted-foreground">
                          {run.latency_ms !== null ? `${run.latency_ms} ms` : "—"}
                        </td>
                        <td className="px-4 py-3 text-muted-foreground whitespace-nowrap">
                          {formatDate(run.created_at)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </CardContent>
        </Card>
      )}
    </div>
  );
}
