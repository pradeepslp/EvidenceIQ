"use client";

import * as React from "react";
import {
  MessageSquareText,
  Send,
  Plus,
  ShieldCheck,
  AlertTriangle,
  Lock,
  Loader2,
  FileText,
  X,
  HelpCircle,
} from "lucide-react";
import { api, ApiError } from "@/lib/api";
import type {
  CaseItem,
  ChatCitation,
  ChatMessage,
  ChatSession,
  DocumentPage,
} from "@/lib/types";
import { formatDate } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Input, Select } from "@/components/ui/input";

interface AIAssistantProps {
  cases: CaseItem[];
  selectedCaseId: string | null;
  onSelectCase: (caseId: string) => void;
  orgExternalAiApproved: boolean;
}

export function AIAssistant({
  cases,
  selectedCaseId,
  onSelectCase,
  orgExternalAiApproved,
}: AIAssistantProps) {
  const activeCase = cases.find((c) => c.id === selectedCaseId) ?? cases[0] ?? null;

  const [sessions, setSessions] = React.useState<ChatSession[]>([]);
  const [activeSessionId, setActiveSessionId] = React.useState<string | null>(null);
  const [messages, setMessages] = React.useState<ChatMessage[]>([]);
  const [question, setQuestion] = React.useState("");
  const [loadingSessions, setLoadingSessions] = React.useState(false);
  const [sending, setSending] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  // Citation / Evidence Viewer side panel
  const [selectedCitation, setSelectedCitation] = React.useState<ChatCitation | null>(null);
  const [fullPageText, setFullPageText] = React.useState<DocumentPage | null>(null);
  const [loadingFullPage, setLoadingFullPage] = React.useState(false);

  const loadSessions = React.useCallback(async (caseId: string) => {
    setLoadingSessions(true);
    setError(null);
    try {
      const list = await api.listChatSessions(caseId);
      setSessions(list);
      if (list.length > 0) {
        setActiveSessionId(list[0].id);
      } else {
        setActiveSessionId(null);
        setMessages([]);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load chat sessions.");
    } finally {
      setLoadingSessions(false);
    }
  }, []);

  React.useEffect(() => {
    if (!activeCase) return;
    setSelectedCitation(null);
    setFullPageText(null);
    void loadSessions(activeCase.id);
  }, [activeCase?.id, loadSessions]);

  React.useEffect(() => {
    if (!activeCase || !activeSessionId) {
      setMessages([]);
      return;
    }
    let alive = true;
    async function loadMsgs() {
      try {
        const list = await api.listChatMessages(activeCase!.id, activeSessionId!);
        if (alive) setMessages(list);
      } catch (err) {
        if (alive) setError(err instanceof ApiError ? err.message : "Failed to load messages.");
      }
    }
    void loadMsgs();
    return () => {
      alive = false;
    };
  }, [activeCase, activeSessionId]);

  async function handleNewSession(): Promise<string | null> {
    if (!activeCase) return null;
    setError(null);
    try {
      const created = await api.createChatSession(activeCase.id, "New Investigation Session");
      setSessions((prev) => [created, ...prev]);
      setActiveSessionId(created.id);
      setMessages([]);
      setSelectedCitation(null);
      return created.id;
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not create session.");
      return null;
    }
  }

  async function handleAsk(e: React.FormEvent) {
    e.preventDefault();
    if (!activeCase || !question.trim()) return;
    setError(null);
    setSending(true);
    try {
      let sid = activeSessionId;
      if (!sid) {
        sid = await handleNewSession();
      }
      if (!sid) return;

      const userQ = question.trim();
      setQuestion("");
      // Optimistically render user question
      setMessages((prev) => [
        ...prev,
        {
          id: `temp-${Date.now()}`,
          session_id: sid!,
          role: "user",
          content: userQ,
          citations: [],
          abstained: false,
          abstention_reason: null,
          model_run_id: null,
          created_at: new Date().toISOString(),
        },
      ]);

      const assistantMsg = await api.askAssistant(activeCase.id, sid, userQ);
      setMessages((prev) => [...prev, assistantMsg]);
      // Refresh session title list
      const updatedSessions = await api.listChatSessions(activeCase.id);
      setSessions(updatedSessions);
      if (assistantMsg.citations.length > 0) {
        setSelectedCitation(assistantMsg.citations[0]);
        setFullPageText(null);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Question answering failed.");
    } finally {
      setSending(false);
    }
  }

  async function handleInspectFullPage(citation: ChatCitation) {
    if (!activeCase) return;
    setLoadingFullPage(true);
    try {
      const pages = await api.listDocumentPages(activeCase.id, citation.document_id);
      const match = pages.find((p) => p.page_number === citation.page_number) ?? null;
      setFullPageText(match);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load full source page.");
    } finally {
      setLoadingFullPage(false);
    }
  }

  if (cases.length === 0) {
    return (
      <Card className="border-dashed">
        <CardHeader>
          <CardTitle>No Investigation Cases Available</CardTitle>
          <CardDescription>Create a case and extract evidence before querying the assistant.</CardDescription>
        </CardHeader>
      </Card>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold">Cited Evidence AI Assistant</h2>
          <p className="text-xs text-muted-foreground">
            Hybrid lexical + vector retrieval strictly scoped to the selected case. Every answer
            cites verified documents and pages; abstains when evidence is insufficient.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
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
          <Badge
            variant={
              orgExternalAiApproved && activeCase?.allow_external_ai ? "warning" : "success"
            }
          >
            <Lock className="h-3 w-3" />
            {orgExternalAiApproved && activeCase?.allow_external_ai
              ? "Gated Gemini RAG"
              : "Local Grounded RAG"}
          </Badge>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-md border border-rose-200 bg-rose-50 px-4 py-2 text-xs text-rose-700">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      <div className="grid lg:grid-cols-12 gap-4 items-start">
        {/* Session Sidebar */}
        <Card className="lg:col-span-3">
          <CardHeader className="p-3 pb-2 flex flex-row items-center justify-between space-y-0">
            <CardTitle className="text-xs">Sessions</CardTitle>
            <Button size="sm" variant="outline" onClick={() => void handleNewSession()}>
              <Plus className="h-3 w-3" />
              New
            </Button>
          </CardHeader>
          <CardContent className="p-2 space-y-1 max-h-[520px] overflow-y-auto">
            {loadingSessions ? (
              <div className="p-3 text-xs text-muted-foreground flex items-center gap-2">
                <Loader2 className="h-3.5 w-3.5 animate-spin" /> Loading...
              </div>
            ) : sessions.length === 0 ? (
              <p className="p-3 text-[11px] text-muted-foreground">
                Ask a question to start your first case-scoped session.
              </p>
            ) : (
              sessions.map((s) => (
                <button
                  key={s.id}
                  type="button"
                  onClick={() => setActiveSessionId(s.id)}
                  className={`w-full text-left rounded-md px-2.5 py-2 text-xs transition-colors ${
                    s.id === activeSessionId
                      ? "bg-primary/10 text-primary font-medium border border-primary/20"
                      : "hover:bg-muted text-foreground border border-transparent"
                  }`}
                >
                  <div className="truncate">{s.title}</div>
                  <div className="text-[10px] text-muted-foreground mt-0.5">
                    {formatDate(s.updated_at)}
                  </div>
                </button>
              ))
            )}
          </CardContent>
        </Card>

        {/* Chat Thread */}
        <Card className={selectedCitation ? "lg:col-span-5" : "lg:col-span-9"}>
          <CardContent className="p-4 flex flex-col h-[580px]">
            <div className="flex-1 overflow-y-auto space-y-3 pr-1">
              {messages.length === 0 ? (
                <div className="h-full flex flex-col items-center justify-center text-center text-xs text-muted-foreground px-6">
                  <MessageSquareText className="h-7 w-7 mb-2 text-primary/60" />
                  <p className="font-medium text-foreground">
                    Ask a question about {activeCase?.case_number}
                  </p>
                  <p className="mt-1 max-w-sm">
                    Examples: &ldquo;What amount was reported for Invoice INV-7781?&rdquo; or
                    &ldquo;Who approved the wire transfer?&rdquo;
                  </p>
                </div>
              ) : (
                messages.map((m) => (
                  <div
                    key={m.id}
                    className={`rounded-lg p-3 text-xs space-y-2 ${
                      m.role === "user"
                        ? "bg-primary text-primary-foreground ml-10"
                        : m.abstained
                          ? "bg-amber-50 border border-amber-200 text-amber-950 mr-6"
                          : "bg-slate-50 border border-border text-foreground mr-6"
                    }`}
                  >
                    {m.role === "assistant" && m.abstained && (
                      <div className="flex items-center gap-1.5 font-semibold text-amber-800">
                        <HelpCircle className="h-3.5 w-3.5" />
                        Abstained — Insufficient Authorized Evidence
                      </div>
                    )}
                    <div className="whitespace-pre-wrap leading-relaxed">{m.content}</div>
                    {m.citations.length > 0 && (
                      <div className="pt-1 flex flex-wrap gap-1.5">
                        {m.citations.map((cit) => (
                          <button
                            key={`${m.id}-${cit.label}`}
                            type="button"
                            onClick={() => {
                              setSelectedCitation(cit);
                              setFullPageText(null);
                            }}
                            className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-medium transition-colors ${
                              selectedCitation?.chunk_id === cit.chunk_id
                                ? "bg-primary text-primary-foreground border-primary"
                                : "bg-white text-primary border-primary/30 hover:bg-primary/5"
                            }`}
                          >
                            <ShieldCheck className="h-3 w-3" />
                            [{cit.label}] {cit.document_filename} p.{cit.page_number}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                ))
              )}
            </div>

            <form onSubmit={handleAsk} className="pt-3 mt-2 border-t border-border flex gap-2">
              <Input
                placeholder="Ask a case-scoped question..."
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                disabled={sending}
                className="text-xs"
              />
              <Button type="submit" size="sm" disabled={sending || !question.trim()}>
                {sending ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Send className="h-3.5 w-3.5" />
                )}
                Ask
              </Button>
            </form>
          </CardContent>
        </Card>

        {/* Evidence Citation Viewer Side Panel */}
        {selectedCitation && (
          <Card className="lg:col-span-4 border-primary/30">
            <CardHeader className="p-4 pb-2 flex flex-row items-start justify-between space-y-0">
              <div className="min-w-0">
                <CardTitle className="text-xs flex items-center gap-1.5">
                  <FileText className="h-3.5 w-3.5 text-primary shrink-0" />
                  <span className="truncate">
                    [{selectedCitation.label}] {selectedCitation.document_filename}
                  </span>
                </CardTitle>
                <CardDescription className="text-[11px]">
                  Page {selectedCitation.page_number} · relevance{" "}
                  {Math.round(selectedCitation.score * 100)}%
                </CardDescription>
              </div>
              <button
                type="button"
                onClick={() => setSelectedCitation(null)}
                className="text-muted-foreground hover:text-foreground"
              >
                <X className="h-4 w-4" />
              </button>
            </CardHeader>
            <CardContent className="p-4 pt-2 space-y-3 text-xs">
              <Badge variant={selectedCitation.verified_in_source ? "success" : "danger"}>
                <ShieldCheck className="h-3 w-3" />
                {selectedCitation.verified_in_source
                  ? "Verified Verbatim in Source Page"
                  : "Unverified Span"}
              </Badge>
              <div>
                <div className="text-[11px] font-semibold mb-1">Cited Excerpt</div>
                <pre className="whitespace-pre-wrap rounded border border-border bg-slate-50 p-3 font-mono text-[11px] leading-relaxed max-h-56 overflow-y-auto">
                  {selectedCitation.quoted_text}
                </pre>
              </div>
              <Button
                variant="outline"
                size="sm"
                className="w-full"
                disabled={loadingFullPage}
                onClick={() => void handleInspectFullPage(selectedCitation)}
              >
                {loadingFullPage && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                View Full Page {selectedCitation.page_number}
              </Button>
              {fullPageText && (
                <div>
                  <div className="text-[11px] font-semibold mb-1">
                    Full Source Page ({fullPageText.char_count} chars)
                  </div>
                  <pre className="whitespace-pre-wrap rounded border border-border bg-white p-3 font-mono text-[10px] leading-relaxed max-h-56 overflow-y-auto">
                    {fullPageText.text_content}
                  </pre>
                </div>
              )}
              <div className="text-[10px] font-mono text-muted-foreground break-all">
                doc_id: {selectedCitation.document_id}
              </div>
            </CardContent>
          </Card>
        )}
      </div>
    </div>
  );
}
