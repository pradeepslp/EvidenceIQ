"use client";

import * as React from "react";
import {
  FileOutput,
  FileText,
  FileJson,
  FileCode2,
  Loader2,
  AlertTriangle,
  CheckCircle2,
  Info,
} from "lucide-react";
import { api, ApiError } from "@/lib/api";
import type { CaseItem } from "@/lib/types";
import { formatRoleLabel } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Select } from "@/components/ui/input";

interface ReportsPanelProps {
  cases: CaseItem[];
  selectedCaseId: string | null;
  onSelectCase: (caseId: string) => void;
}

export function ReportsPanel({ cases, selectedCaseId, onSelectCase }: ReportsPanelProps) {
  const activeCase = cases.find((c) => c.id === selectedCaseId) ?? cases[0] ?? null;
  const [busyFmt, setBusyFmt] = React.useState<"pdf" | "markdown" | "json" | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [notice, setNotice] = React.useState<string | null>(null);

  async function handleExport(fmt: "pdf" | "markdown" | "json") {
    if (!activeCase) return;
    setError(null);
    setNotice(null);
    setBusyFmt(fmt);
    try {
      await api.exportCaseReport(activeCase.id, activeCase.case_number, fmt);
      setNotice(
        `Exported ${fmt.toUpperCase()} investigation report for ${activeCase.case_number} (audit event recorded).`
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Report export failed.");
    } finally {
      setBusyFmt(null);
    }
  }

  if (cases.length === 0) {
    return (
      <Card className="border-dashed">
        <CardHeader>
          <CardTitle>No Investigation Cases Available</CardTitle>
          <CardDescription>Create a case before exporting forensic investigation reports.</CardDescription>
        </CardHeader>
      </Card>
    );
  }

  const formats: Array<{
    key: "pdf" | "markdown" | "json";
    title: string;
    desc: string;
    icon: React.ReactNode;
    badge: string;
  }> = [
    {
      key: "pdf",
      title: "PDF Investigation Report",
      desc: "Paginated executive brief with custody manifest, SHA-256 hashes, cited potential findings, append-only review history, notes, and audit trail.",
      icon: <FileText className="h-5 w-5 text-rose-600" />,
      badge: "Recommended",
    },
    {
      key: "markdown",
      title: "Markdown Report (.md)",
      desc: "Clean structured dossier ideal for legal/compliance review docs, Git archiving, or editing into formal briefing memos.",
      icon: <FileCode2 className="h-5 w-5 text-blue-600" />,
      badge: "Readable",
    },
    {
      key: "json",
      title: "Structured JSON Export (.json)",
      desc: "Complete machine-readable case snapshot including UUIDs, excerpt hashes, model run governance flags, and review transitions.",
      icon: <FileJson className="h-5 w-5 text-emerald-600" />,
      badge: "Machine-Readable",
    },
  ];

  return (
    <div className="space-y-5">
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold">Investigation Report Export</h2>
          <p className="text-xs text-muted-foreground">
            Generate authorized, audit-logged forensic deliverables with immutable SHA-256 evidence
            manifests and full source citations.
          </p>
        </div>
        <Select
          value={activeCase?.id ?? ""}
          onChange={(e) => onSelectCase(e.target.value)}
          className="w-72 text-xs"
        >
          {cases.map((c) => (
            <option key={c.id} value={c.id}>
              {c.case_number} — {c.title}
            </option>
          ))}
        </Select>
      </div>

      <div className="flex items-start gap-2.5 rounded-md border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-900">
        <Info className="h-4 w-4 shrink-0 mt-0.5 text-amber-700" />
        <span>
          Every exported report prominently stamps{" "}
          <strong>Potential Findings Only — Not Proven Facts</strong>, preserves original SHA-256
          hashes, and records a <code>report.exported</code> event in the immutable audit log.
        </span>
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

      {activeCase && (
        <Card>
          <CardHeader className="pb-2">
            <CardTitle className="flex items-center gap-2">
              <FileOutput className="h-4 w-4 text-primary" />
              Selected Case: {activeCase.case_number} — {activeCase.title}
            </CardTitle>
            <CardDescription>
              Classification: {formatRoleLabel(activeCase.classification)} · Status:{" "}
              {formatRoleLabel(activeCase.status)} · Documents: {activeCase.document_count}
            </CardDescription>
          </CardHeader>
          <CardContent className="grid md:grid-cols-3 gap-4 pt-2">
            {formats.map((f) => (
              <div
                key={f.key}
                className="rounded-lg border border-border bg-slate-50/60 p-4 flex flex-col justify-between gap-4"
              >
                <div className="space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    {f.icon}
                    <Badge variant={f.key === "pdf" ? "info" : "neutral"}>{f.badge}</Badge>
                  </div>
                  <div className="text-sm font-semibold">{f.title}</div>
                  <p className="text-xs text-muted-foreground leading-relaxed">{f.desc}</p>
                </div>
                <Button
                  size="sm"
                  variant={f.key === "pdf" ? "default" : "outline"}
                  disabled={busyFmt !== null}
                  onClick={() => void handleExport(f.key)}
                  className="w-full"
                >
                  {busyFmt === f.key && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                  Download {f.key.toUpperCase()}
                </Button>
              </div>
            ))}
          </CardContent>
        </Card>
      )}
    </div>
  );
}
