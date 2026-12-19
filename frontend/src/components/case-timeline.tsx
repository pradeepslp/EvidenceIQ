"use client";

import * as React from "react";
import { StickyNote, Activity, Loader2, Send, FileText, RefreshCw, AlertTriangle } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import type { CaseItem, EvidenceDocument, InvestigatorNote, TimelineEntry } from "@/lib/types";
import { formatDate } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Input, Select, Textarea } from "@/components/ui/input";

interface CaseTimelineProps {
  cases: CaseItem[];
  selectedCaseId: string | null;
  onSelectCase: (caseId: string) => void;
}

const NOTE_ROLES = new Set(["owner", "admin", "lead_investigator", "reviewer", "analyst"]);

export function CaseTimeline({ cases, selectedCaseId, onSelectCase }: CaseTimelineProps) {
  const activeCase = cases.find((c) => c.id === selectedCaseId) ?? cases[0] ?? null;
  const canAddNote = activeCase ? NOTE_ROLES.has(activeCase.effective_role) : false;

  const [notes, setNotes] = React.useState<InvestigatorNote[]>([]);
  const [timeline, setTimeline] = React.useState<TimelineEntry[]>([]);
  const [docs, setDocs] = React.useState<EvidenceDocument[]>([]);
  const [loading, setLoading] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  const [noteText, setNoteText] = React.useState("");
  const [linkedDocId, setLinkedDocId] = React.useState("");
  const [pageNum, setPageNum] = React.useState("");
  const [saving, setSaving] = React.useState(false);

  const loadAll = React.useCallback(async (caseId: string) => {
    setLoading(true);
    setError(null);
    try {
      const [n, t, d] = await Promise.all([
        api.listNotes(caseId),
        api.getCaseTimeline(caseId),
        api.listDocuments(caseId),
      ]);
      setNotes(n);
      setTimeline(t);
      setDocs(d);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load timeline.");
    } finally {
      setLoading(false);
    }
  }, []);

  React.useEffect(() => {
    if (!activeCase) return;
    void loadAll(activeCase.id);
  }, [activeCase?.id, loadAll]);

  async function handleSubmitNote(e: React.FormEvent) {
    e.preventDefault();
    if (!activeCase || !noteText.trim()) return;
    setSaving(true);
    setError(null);
    try {
      const parsedPage = pageNum ? Number.parseInt(pageNum, 10) : undefined;
      await api.addNote(activeCase.id, {
        content: noteText.trim(),
        linked_document_id: linkedDocId || undefined,
        page_number: parsedPage && parsedPage >= 1 ? parsedPage : undefined,
      });
      setNoteText("");
      setLinkedDocId("");
      setPageNum("");
      await loadAll(activeCase.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save note.");
    } finally {
      setSaving(false);
    }
  }

  if (cases.length === 0) {
    return (
      <Card className="border-dashed">
        <CardHeader>
          <CardTitle>No Investigation Cases Available</CardTitle>
          <CardDescription>Create a case to record investigator notes and activity.</CardDescription>
        </CardHeader>
      </Card>
    );
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold">Investigator Notes &amp; Case Activity Timeline</h2>
          <p className="text-xs text-muted-foreground">
            Append-only forensic notes anchored to source documents and a unified chronological audit
            timeline of uploads, extractions, analyses, reviews, and AI queries.
          </p>
        </div>
        <div className="flex items-center gap-2">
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
          <Button
            variant="outline"
            size="sm"
            onClick={() => activeCase && void loadAll(activeCase.id)}
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          </Button>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-md border border-rose-200 bg-rose-50 px-4 py-2 text-xs text-rose-700">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      <div className="grid lg:grid-cols-12 gap-5 items-start">
        {/* Investigator Notes Column */}
        <div className="lg:col-span-5 space-y-4">
          {canAddNote && (
            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="flex items-center gap-2">
                  <StickyNote className="h-4 w-4 text-primary" />
                  Add Investigator Note
                </CardTitle>
                <CardDescription>
                  Notes are immutable and attributed to your account in the audit trail.
                </CardDescription>
              </CardHeader>
              <CardContent>
                <form onSubmit={handleSubmitNote} className="space-y-3">
                  <Textarea
                    required
                    minLength={3}
                    rows={3}
                    placeholder="Record interview follow-ups, corroboration observations, or next investigative steps..."
                    value={noteText}
                    onChange={(e) => setNoteText(e.target.value)}
                    className="text-xs"
                  />
                  <div className="grid grid-cols-3 gap-2">
                    <Select
                      value={linkedDocId}
                      onChange={(e) => setLinkedDocId(e.target.value)}
                      className="col-span-2 h-8 text-xs"
                    >
                      <option value="">Link document (optional)</option>
                      {docs.map((d) => (
                        <option key={d.id} value={d.id}>
                          {d.original_filename}
                        </option>
                      ))}
                    </Select>
                    <Input
                      type="number"
                      min={1}
                      placeholder="Page #"
                      value={pageNum}
                      onChange={(e) => setPageNum(e.target.value)}
                      className="h-8 text-xs"
                      disabled={!linkedDocId}
                    />
                  </div>
                  <Button type="submit" size="sm" disabled={saving || !noteText.trim()}>
                    {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Send className="h-3.5 w-3.5" />}
                    Save Immutable Note
                  </Button>
                </form>
              </CardContent>
            </Card>
          )}

          <Card>
            <CardHeader className="pb-2">
              <CardTitle>Case Notes ({notes.length})</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              {notes.length === 0 ? (
                <p className="text-xs text-muted-foreground">No investigator notes recorded yet.</p>
              ) : (
                notes.map((n) => (
                  <div key={n.id} className="rounded-md border border-border bg-slate-50 p-3 text-xs space-y-1.5">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-foreground">{n.author_name}</span>
                      <span className="text-[10px] text-muted-foreground">
                        {formatDate(n.created_at)}
                      </span>
                    </div>
                    <p className="text-slate-800 whitespace-pre-wrap leading-relaxed">{n.content}</p>
                    {n.linked_document_filename && (
                      <Badge variant="info">
                        <FileText className="h-3 w-3" />
                        {n.linked_document_filename}
                        {n.page_number ? ` · p.${n.page_number}` : ""}
                      </Badge>
                    )}
                  </div>
                ))
              )}
            </CardContent>
          </Card>
        </div>

        {/* Unified Timeline Column */}
        <Card className="lg:col-span-7">
          <CardHeader className="pb-2">
            <CardTitle className="flex items-center gap-2">
              <Activity className="h-4 w-4 text-primary" />
              Unified Case Activity Timeline ({timeline.length})
            </CardTitle>
            <CardDescription>
              Chronological record of all custody, extraction, AI analysis, review, and note events.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 max-h-[600px] overflow-y-auto">
            {loading ? (
              <div className="py-8 flex items-center justify-center text-xs text-muted-foreground gap-2">
                <Loader2 className="h-4 w-4 animate-spin" /> Loading timeline...
              </div>
            ) : timeline.length === 0 ? (
              <p className="text-xs text-muted-foreground">No activity recorded yet.</p>
            ) : (
              <div className="relative pl-4 border-l border-border space-y-4">
                {timeline.map((ev) => (
                  <div key={ev.id} className="relative text-xs">
                    <span
                      className={`absolute -left-[21px] top-1 h-2.5 w-2.5 rounded-full border-2 border-white ${
                        ev.outcome === "success"
                          ? "bg-emerald-500"
                          : ev.outcome === "denied"
                            ? "bg-amber-500"
                            : "bg-rose-500"
                      }`}
                    />
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-semibold text-foreground">{ev.title}</span>
                      <span className="text-[10px] text-muted-foreground">
                        {formatDate(ev.created_at)}
                      </span>
                    </div>
                    {ev.detail && (
                      <p className="text-slate-700 mt-0.5 leading-relaxed">{ev.detail}</p>
                    )}
                    <div className="text-[10px] text-muted-foreground mt-0.5">
                      by {ev.actor_name ?? "System"} · <code className="text-[10px]">{ev.entry_type}</code>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
