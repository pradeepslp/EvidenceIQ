"use client";

import * as React from "react";
import {
  Scale,
  AlertTriangle,
  ShieldCheck,
  Loader2,
  RefreshCw,
  Info,
  History,
  CheckCircle2,
} from "lucide-react";
import { api, ApiError } from "@/lib/api";
import type {
  CaseItem,
  FindingClassification,
  FindingItem,
  ReviewDecision,
  ReviewItem,
} from "@/lib/types";
import { formatDate, formatRoleLabel } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Select, Textarea } from "@/components/ui/input";

const REVIEW_ROLES = new Set(["owner", "admin", "lead_investigator", "reviewer", "analyst"]);
const REVIEW_DECISIONS: Array<{ value: ReviewDecision; label: string }> = [
  { value: "confirmed", label: "Confirm Finding" },
  { value: "needs_more_info", label: "Needs More Info" },
  { value: "escalated", label: "Escalate" },
  { value: "resolved", label: "Mark Resolved" },
  { value: "dismissed", label: "Dismiss" },
];

interface ContradictionReviewProps {
  cases: CaseItem[];
  selectedCaseId: string | null;
  onSelectCase: (caseId: string) => void;
}

const CLASSIFICATION_META: Record<
  FindingClassification,
  { label: string; variant: "danger" | "warning" | "success" | "info" | "neutral" }
> = {
  genuine_contradiction: { label: "Direct Contradiction", variant: "danger" },
  potential_contradiction: { label: "Potential Contradiction", variant: "warning" },
  minor_timing_variation: { label: "Minor Timing Variation", variant: "success" },
  uncertainty_or_hedging: { label: "Uncertainty / Hedging", variant: "warning" },
  unverified_observation: { label: "Unverified Observation", variant: "warning" },
  missing_evidence: { label: "Missing Evidence", variant: "warning" },
  insufficient_evidence: { label: "Insufficient Evidence", variant: "warning" },
  different_event: { label: "Different Event (Not Contradiction)", variant: "info" },
  different_person: { label: "Different Person", variant: "info" },
  different_time: { label: "Different Time", variant: "info" },
  different_location: { label: "Different Location", variant: "info" },
  contextual_difference: { label: "Contextual Difference", variant: "neutral" },
  corroborating: { label: "Corroborated Fact", variant: "success" },
};

export function ContradictionReview({
  cases,
  selectedCaseId,
  onSelectCase,
}: ContradictionReviewProps) {
  const activeCase = cases.find((c) => c.id === selectedCaseId) ?? cases[0] ?? null;
  const canReview = activeCase ? REVIEW_ROLES.has(activeCase.effective_role) : false;
  const [findings, setFindings] = React.useState<FindingItem[]>([]);
  const [filterClass, setFilterClass] = React.useState<string>("");
  const [loading, setLoading] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [notice, setNotice] = React.useState<string | null>(null);

  // Per-finding review state
  const [openReviewFindingId, setOpenReviewFindingId] = React.useState<string | null>(null);
  const [reviewHistory, setReviewHistory] = React.useState<Record<string, ReviewItem[]>>({});
  const [decision, setDecision] = React.useState<ReviewDecision>("confirmed");
  const [rationale, setRationale] = React.useState("");
  const [submittingReview, setSubmittingReview] = React.useState(false);

  async function toggleReviewPanel(findingId: string) {
    if (!activeCase) return;
    if (openReviewFindingId === findingId) {
      setOpenReviewFindingId(null);
      return;
    }
    setOpenReviewFindingId(findingId);
    setDecision("confirmed");
    setRationale("");
    try {
      const hist = await api.listFindingReviews(activeCase.id, findingId);
      setReviewHistory((prev) => ({ ...prev, [findingId]: hist }));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load review history.");
    }
  }

  async function handleSubmitReview(e: React.FormEvent, findingId: string) {
    e.preventDefault();
    if (!activeCase || rationale.trim().length < 5) return;
    setSubmittingReview(true);
    setError(null);
    setNotice(null);
    try {
      const saved = await api.submitFindingReview(activeCase.id, findingId, {
        decision,
        rationale: rationale.trim(),
      });
      setFindings((prev) =>
        prev.map((f) => (f.id === findingId ? { ...f, status: saved.new_status } : f))
      );
      setReviewHistory((prev) => ({
        ...prev,
        [findingId]: [saved, ...(prev[findingId] ?? [])],
      }));
      setRationale("");
      setNotice(`Review recorded (${formatRoleLabel(saved.decision)}). History preserved.`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Review submission failed.");
    } finally {
      setSubmittingReview(false);
    }
  }

  const loadFindings = React.useCallback(async (caseId: string, cls: string) => {
    setLoading(true);
    setError(null);
    try {
      const list = await api.listFindings(caseId, cls || undefined);
      setFindings(list);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load findings.");
    } finally {
      setLoading(false);
    }
  }, []);

  React.useEffect(() => {
    if (!activeCase) return;
    void loadFindings(activeCase.id, filterClass);
  }, [activeCase?.id, filterClass, loadFindings]);

  if (cases.length === 0) {
    return (
      <Card className="border-dashed">
        <CardHeader>
          <CardTitle>No Investigation Cases Available</CardTitle>
          <CardDescription>Create a case and run hybrid analysis to inspect findings.</CardDescription>
        </CardHeader>
      </Card>
    );
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div>
          <h2 className="text-base font-semibold">Cross-Document Contradiction Review</h2>
          <p className="text-xs text-muted-foreground">
            Separates genuine contradictions from different events, people, dates, locations, and
            hedged statements. Every item is a <strong>potential finding</strong> — never a proven fact.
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
          <Select
            value={filterClass}
            onChange={(e) => setFilterClass(e.target.value)}
            className="w-56 text-xs"
          >
            <option value="">All Classifications</option>
            {(Object.keys(CLASSIFICATION_META) as FindingClassification[]).map((k) => (
              <option key={k} value={k}>
                {CLASSIFICATION_META[k].label}
              </option>
            ))}
          </Select>
          <Button
            variant="outline"
            size="sm"
            onClick={() => activeCase && void loadFindings(activeCase.id, filterClass)}
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          </Button>
        </div>
      </div>

      {/* Prominent Forensic Disclaimer Banner */}
      <div className="flex items-start gap-2.5 rounded-md border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-900">
        <Info className="h-4 w-4 shrink-0 mt-0.5 text-amber-700" />
        <div>
          <strong>Potential Findings Only — Not Proven Facts.</strong> Automated rules and AI
          contextual checks assist investigators by highlighting cited comparisons. All findings
          require independent human verification against the immutable original evidence files.
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-md border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-700">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {notice && (
        <div className="flex items-center gap-2 rounded-md border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs text-emerald-700">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{notice}</span>
        </div>
      )}

      {loading ? (
        <div className="py-10 flex items-center justify-center text-xs text-muted-foreground gap-2">
          <Loader2 className="h-4 w-4 animate-spin" />
          Loading findings...
        </div>
      ) : findings.length === 0 ? (
        <Card className="border-dashed">
          <CardContent className="p-10 text-center text-xs text-muted-foreground">
            <Scale className="h-6 w-6 mx-auto mb-2 text-muted-foreground" />
            No cross-document findings match this filter. Run Hybrid Analysis in Fact Explorer first.
          </CardContent>
        </Card>
      ) : (
        <div className="space-y-4">
          {findings.map((fn) => {
            const meta = CLASSIFICATION_META[fn.classification] ?? {
              label: fn.classification,
              variant: "neutral" as const,
            };
            return (
              <Card
                key={fn.id}
                className={
                  fn.classification === "genuine_contradiction"
                    ? "border-rose-200"
                    : fn.classification === "corroborating"
                      ? "border-emerald-200"
                      : "border-border"
                }
              >
                <CardHeader className="pb-3">
                  <div className="flex flex-wrap items-center justify-between gap-2 mb-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Badge variant={meta.variant}>{meta.label}</Badge>
                      <Badge variant="neutral">Potential Finding</Badge>
                      <Badge variant="neutral">Status: {formatRoleLabel(fn.status)}</Badge>
                      {fn.confidence !== null && (
                        <Badge variant="neutral">
                          Conf: {Math.round(fn.confidence * 100)}%
                        </Badge>
                      )}
                      {fn.supersedes_finding_id && (
                        <Badge variant="info">Re-analysis Version</Badge>
                      )}
                    </div>
                    <span className="text-[11px] text-muted-foreground">
                      {formatDate(fn.created_at)}
                    </span>
                  </div>
                  <CardTitle className="text-sm">{fn.title}</CardTitle>
                  <CardDescription>{fn.summary}</CardDescription>
                </CardHeader>

                <CardContent className="space-y-4">
                  {/* Side-by-side Cited Excerpts */}
                  <div className="grid md:grid-cols-2 gap-3">
                    {[{ ex: fn.excerpt_a, fact: fn.fact_a, label: "Source A" }, { ex: fn.excerpt_b, fact: fn.fact_b, label: "Source B" }].map(
                      ({ ex, fact, label }) =>
                        ex ? (
                          <div
                            key={`${fn.id}-${label}`}
                            className="rounded-md border border-border bg-slate-50 p-3 space-y-1.5 text-xs"
                          >
                            <div className="flex items-center justify-between gap-2">
                              <span className="font-semibold text-foreground">{label}</span>
                              <Badge variant={ex.verified_in_source ? "success" : "danger"}>
                                <ShieldCheck className="h-3 w-3" />
                                {ex.document_filename} · p.{ex.page_number}
                              </Badge>
                            </div>
                            <blockquote className="font-mono text-[11px] text-slate-800 leading-relaxed border-l-2 border-primary/40 pl-2.5">
                              &ldquo;{ex.quoted_text}&rdquo;
                            </blockquote>
                            {fact && (
                              <div className="text-[11px] text-muted-foreground pt-1">
                                Predicate: <code>{fact.predicate}</code> · Subject:{" "}
                                <strong>{fact.subject}</strong>
                                {fact.event_time_text ? ` · Date: ${fact.event_time_text}` : ""}
                              </div>
                            )}
                            <div className="text-[10px] font-mono text-muted-foreground truncate">
                              doc_id: {ex.document_id}
                            </div>
                          </div>
                        ) : null
                    )}
                  </div>

                  {/* Explanation & Distinction Notes */}
                  <div className="text-xs space-y-1.5">
                    <div className="font-semibold text-foreground">Explanation</div>
                    <p className="text-slate-700 leading-relaxed">{fn.rationale}</p>
                    {fn.distinction_notes && (
                      <p className="text-[11px] text-primary font-medium">
                        Distinction: {fn.distinction_notes}
                      </p>
                    )}
                  </div>

                  {/* Uncertainty & Limitations */}
                  <div className="rounded-md bg-slate-100/80 border border-slate-200 px-3 py-2 text-[11px] text-slate-700">
                    <strong>Uncertainty &amp; Limitations:</strong>{" "}
                    {fn.uncertainty_and_limitations}
                  </div>

                  {/* Review & Annotations Toggle + Append-Only History */}
                  <div className="pt-1 border-t border-border flex items-center justify-between gap-2">
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => void toggleReviewPanel(fn.id)}
                    >
                      <History className="h-3.5 w-3.5" />
                      {openReviewFindingId === fn.id
                        ? "Hide Review & History"
                        : canReview
                          ? "Review & Annotate Finding"
                          : "View Review History"}
                    </Button>
                  </div>

                  {openReviewFindingId === fn.id && (
                    <div className="rounded-md border border-border bg-slate-50/70 p-3.5 space-y-3">
                      {canReview && (
                        <form
                          onSubmit={(e) => void handleSubmitReview(e, fn.id)}
                          className="space-y-2.5"
                        >
                          <div className="grid sm:grid-cols-3 gap-2">
                            <Select
                              value={decision}
                              onChange={(e) => setDecision(e.target.value as ReviewDecision)}
                              className="h-8 text-xs"
                            >
                              {REVIEW_DECISIONS.map((d) => (
                                <option key={d.value} value={d.value}>
                                  {d.label}
                                </option>
                              ))}
                            </Select>
                            <div className="sm:col-span-2 text-[11px] text-muted-foreground flex items-center">
                              Every review decision is appended immutably; prior reviews are never overwritten.
                            </div>
                          </div>
                          <Textarea
                            required
                            minLength={5}
                            rows={2}
                            placeholder="Enter reviewer rationale, supporting context, or follow-up instructions..."
                            value={rationale}
                            onChange={(e) => setRationale(e.target.value)}
                            className="text-xs bg-white"
                          />
                          <Button
                            type="submit"
                            size="sm"
                            disabled={submittingReview || rationale.trim().length < 5}
                          >
                            {submittingReview && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                            Record Review Decision
                          </Button>
                        </form>
                      )}

                      <div className="space-y-2 pt-1">
                        <div className="text-[11px] font-semibold text-foreground">
                          Append-Only Review History ({(reviewHistory[fn.id] ?? []).length})
                        </div>
                        {(reviewHistory[fn.id] ?? []).length === 0 ? (
                          <p className="text-[11px] text-muted-foreground">
                            No human review decisions recorded yet.
                          </p>
                        ) : (
                          (reviewHistory[fn.id] ?? []).map((rev) => (
                            <div
                              key={rev.id}
                              className="rounded border border-border bg-white p-2.5 text-[11px] space-y-1"
                            >
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <span className="font-semibold text-foreground">
                                  {rev.reviewer_name} ·{" "}
                                  <Badge variant="info">{formatRoleLabel(rev.decision)}</Badge>
                                </span>
                                <span className="text-[10px] text-muted-foreground">
                                  {formatDate(rev.created_at)}
                                </span>
                              </div>
                              <p className="text-slate-700">{rev.rationale}</p>
                              <div className="text-[10px] text-muted-foreground">
                                {formatRoleLabel(rev.previous_status)} →{" "}
                                {formatRoleLabel(rev.new_status)}
                              </div>
                            </div>
                          ))
                        )}
                      </div>
                    </div>
                  )}
                </CardContent>
              </Card>
            );
          })}
        </div>
      )}
    </div>
  );
}
