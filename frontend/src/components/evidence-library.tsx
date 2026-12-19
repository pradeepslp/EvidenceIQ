"use client";

import * as React from "react";
import {
  UploadCloud,
  FileText,
  ShieldCheck,
  ShieldAlert,
  Download,
  RefreshCw,
  Eye,
  Loader2,
  AlertTriangle,
  CheckCircle2,
  Lock,
  Copy,
  X,
} from "lucide-react";
import { api, ApiError } from "@/lib/api";
import type {
  CaseItem,
  DocumentPage,
  EvidenceDocument,
  IntegrityCheckResult,
} from "@/lib/types";
import { formatBytes, formatDate, formatRoleLabel } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Select } from "@/components/ui/input";

interface EvidenceLibraryProps {
  cases: CaseItem[];
  selectedCaseId: string | null;
  onSelectCase: (caseId: string) => void;
  onDocumentsChanged?: () => void;
}

const UPLOAD_ALLOWED_ROLES = new Set(["owner", "admin", "lead_investigator", "analyst"]);

function statusToProgress(status: EvidenceDocument["status"]): { pct: number; label: string } {
  switch (status) {
    case "uploaded":
      return { pct: 20, label: "Uploaded & Hashed" };
    case "queued":
      return { pct: 40, label: "Queued for Extraction" };
    case "processing":
      return { pct: 70, label: "Extracting Pages" };
    case "extracted":
      return { pct: 100, label: "Extracted" };
    case "analyzed":
      return { pct: 100, label: "Extracted & Analyzed" };
    case "failed":
      return { pct: 100, label: "Extraction Failed" };
  }
}

function statusBadgeVariant(
  status: EvidenceDocument["status"]
): "neutral" | "info" | "success" | "warning" | "danger" {
  switch (status) {
    case "extracted":
    case "analyzed":
      return "success";
    case "processing":
      return "info";
    case "queued":
    case "uploaded":
      return "warning";
    case "failed":
      return "danger";
  }
}

export function EvidenceLibrary({
  cases,
  selectedCaseId,
  onSelectCase,
  onDocumentsChanged,
}: EvidenceLibraryProps) {
  const activeCase = cases.find((c) => c.id === selectedCaseId) ?? cases[0] ?? null;
  const canUpload = activeCase ? UPLOAD_ALLOWED_ROLES.has(activeCase.effective_role) : false;

  const [documents, setDocuments] = React.useState<EvidenceDocument[]>([]);
  const [loading, setLoading] = React.useState(false);
  const [uploading, setUploading] = React.useState(false);
  const [uploadProgress, setUploadProgress] = React.useState<{
    filename: string;
    percent: number;
  } | null>(null);
  const [dragActive, setDragActive] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [notice, setNotice] = React.useState<string | null>(null);
  const [busyDocId, setBusyDocId] = React.useState<string | null>(null);

  const [integrityResult, setIntegrityResult] = React.useState<IntegrityCheckResult | null>(null);
  const [viewingDoc, setViewingDoc] = React.useState<EvidenceDocument | null>(null);
  const [pages, setPages] = React.useState<DocumentPage[]>([]);
  const [loadingPages, setLoadingPages] = React.useState(false);
  const [selectedPageNum, setSelectedPageNum] = React.useState(1);

  const fileInputRef = React.useRef<HTMLInputElement>(null);

  const fetchDocuments = React.useCallback(async (caseId: string, silent = false) => {
    if (!silent) setLoading(true);
    try {
      const docs = await api.listDocuments(caseId);
      setDocuments(docs);
    } catch (err) {
      if (!silent) {
        setError(err instanceof ApiError ? err.message : "Failed to load evidence documents.");
      }
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  React.useEffect(() => {
    if (!activeCase) {
      setDocuments([]);
      return;
    }
    setIntegrityResult(null);
    setViewingDoc(null);
    setPages([]);
    void fetchDocuments(activeCase.id);
  }, [activeCase?.id, fetchDocuments]);

  // Poll automatically while any document is still queued or processing
  React.useEffect(() => {
    if (!activeCase) return;
    const hasPending = documents.some(
      (d) => d.status === "uploaded" || d.status === "queued" || d.status === "processing"
    );
    if (!hasPending) return;
    const timer = window.setInterval(() => {
      void fetchDocuments(activeCase.id, true);
    }, 2500);
    return () => window.clearInterval(timer);
  }, [activeCase, documents, fetchDocuments]);

  async function handleFiles(fileList: FileList | null) {
    if (!activeCase || !fileList || fileList.length === 0) return;
    setError(null);
    setNotice(null);
    setUploading(true);
    let uploadedCount = 0;
    const errors: string[] = [];

    for (const file of Array.from(fileList)) {
      setUploadProgress({ filename: file.name, percent: 0 });
      try {
        await api.uploadDocument(activeCase.id, file, (pct) => {
          setUploadProgress({ filename: file.name, percent: pct });
        });
        uploadedCount += 1;
      } catch (err) {
        errors.push(
          `${file.name}: ${err instanceof ApiError ? err.message : "Upload failed"}`
        );
      }
    }

    setUploading(false);
    setUploadProgress(null);
    if (fileInputRef.current) fileInputRef.current.value = "";
    if (uploadedCount > 0) {
      setNotice(
        `Uploaded ${uploadedCount} immutable file${uploadedCount > 1 ? "s" : ""} and queued page-level extraction.`
      );
      await fetchDocuments(activeCase.id, true);
      onDocumentsChanged?.();
    }
    if (errors.length > 0) {
      setError(errors.join(" · "));
    }
  }

  async function handleVerify(doc: EvidenceDocument) {
    if (!activeCase) return;
    setError(null);
    setBusyDocId(doc.id);
    try {
      const result = await api.verifyDocumentIntegrity(activeCase.id, doc.id);
      setIntegrityResult(result);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Integrity verification failed.");
    } finally {
      setBusyDocId(null);
    }
  }

  async function handleRetry(doc: EvidenceDocument) {
    if (!activeCase) return;
    setError(null);
    setNotice(null);
    setBusyDocId(doc.id);
    try {
      await api.retryDocumentExtraction(activeCase.id, doc.id);
      setNotice(`Extraction re-queued for ${doc.original_filename}. Original bytes remain untouched.`);
      await fetchDocuments(activeCase.id, true);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Retry failed.");
    } finally {
      setBusyDocId(null);
    }
  }

  async function handleDownload(doc: EvidenceDocument) {
    if (!activeCase) return;
    setError(null);
    setBusyDocId(doc.id);
    try {
      await api.downloadOriginalDocument(activeCase.id, doc.id, doc.original_filename);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Download failed.");
    } finally {
      setBusyDocId(null);
    }
  }

  async function handleViewPages(doc: EvidenceDocument) {
    if (!activeCase) return;
    setViewingDoc(doc);
    setLoadingPages(true);
    setPages([]);
    setSelectedPageNum(1);
    try {
      const fetched = await api.listDocumentPages(activeCase.id, doc.id);
      setPages(fetched);
      if (fetched.length > 0) setSelectedPageNum(fetched[0].page_number);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load extracted pages.");
    } finally {
      setLoadingPages(false);
    }
  }

  async function copyHash(hash: string) {
    try {
      await navigator.clipboard.writeText(hash);
      setNotice("SHA-256 hash copied to clipboard.");
    } catch {
      // clipboard unavailable
    }
  }

  if (cases.length === 0) {
    return (
      <Card className="border-dashed">
        <CardHeader>
          <CardTitle>No Investigation Cases Available</CardTitle>
          <CardDescription>
            Create or join an investigation case before uploading immutable evidence files.
          </CardDescription>
        </CardHeader>
      </Card>
    );
  }

  const activePage = pages.find((p) => p.page_number === selectedPageNum) ?? pages[0] ?? null;

  return (
    <div className="space-y-5">
      {/* Case Selector Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <h2 className="text-base font-semibold">Evidence Library</h2>
          <p className="text-xs text-muted-foreground">
            Upload PDF, DOCX, or TXT originals. Files are SHA-256 hashed, stored write-once in private
            storage, and extracted with preserved page numbers.
          </p>
        </div>
        <div className="flex items-center gap-2 shrink-0">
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
          <Button
            variant="outline"
            size="sm"
            onClick={() => activeCase && void fetchDocuments(activeCase.id)}
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </Button>
        </div>
      </div>

      {error && (
        <div className="flex items-start gap-2 rounded-md border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-700">
          <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" />
          <span>{error}</span>
        </div>
      )}
      {notice && (
        <div className="flex items-center gap-2 rounded-md border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs text-emerald-700">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{notice}</span>
        </div>
      )}

      {/* Integrity Verification Result */}
      {integrityResult && (
        <Card
          className={
            integrityResult.verified
              ? "border-emerald-300 bg-emerald-50/40"
              : "border-rose-300 bg-rose-50/60"
          }
        >
          <CardContent className="p-4 flex items-start justify-between gap-4">
            <div className="flex items-start gap-3">
              {integrityResult.verified ? (
                <ShieldCheck className="h-5 w-5 text-emerald-600 shrink-0 mt-0.5" />
              ) : (
                <ShieldAlert className="h-5 w-5 text-rose-600 shrink-0 mt-0.5" />
              )}
              <div className="text-xs space-y-1">
                <div className="font-semibold text-foreground">
                  {integrityResult.verified
                    ? `SHA-256 Integrity Verified — ${integrityResult.original_filename}`
                    : `INTEGRITY MISMATCH ALERT — ${integrityResult.original_filename}`}
                </div>
                <div className="font-mono text-[11px] text-muted-foreground break-all">
                  Expected: {integrityResult.expected_sha256}
                </div>
                <div className="font-mono text-[11px] text-muted-foreground break-all">
                  Actual:&nbsp;&nbsp; {integrityResult.actual_sha256}
                </div>
              </div>
            </div>
            <button
              type="button"
              onClick={() => setIntegrityResult(null)}
              className="text-muted-foreground hover:text-foreground"
            >
              <X className="h-4 w-4" />
            </button>
          </CardContent>
        </Card>
      )}

      {/* Upload Zone */}
      <Card>
        <CardContent className="p-5">
          {canUpload ? (
            <div
              onDragOver={(e) => {
                e.preventDefault();
                setDragActive(true);
              }}
              onDragLeave={() => setDragActive(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDragActive(false);
                void handleFiles(e.dataTransfer.files);
              }}
              className={`rounded-lg border-2 border-dashed p-6 text-center transition-colors ${
                dragActive
                  ? "border-primary bg-primary/5"
                  : "border-border bg-muted/20 hover:border-primary/40"
              }`}
            >
              <UploadCloud className="h-7 w-7 text-primary mx-auto mb-2" />
              <div className="text-sm font-medium">
                {uploading ? "Validating, hashing & storing evidence..." : "Drop evidence files here or click to upload"}
              </div>
              <p className="text-xs text-muted-foreground mt-1 mb-3">
                Accepted: <strong>PDF</strong>, <strong>DOCX</strong>, <strong>TXT</strong> (max 50 MB).
                Magic-byte validation enforced server-side. Originals are immutable and never modified.
              </p>
              <input
                ref={fileInputRef}
                type="file"
                multiple
                accept=".pdf,.docx,.txt,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document,text/plain"
                className="hidden"
                onChange={(e) => void handleFiles(e.target.files)}
              />
              <Button
                size="sm"
                disabled={uploading}
                onClick={() => fileInputRef.current?.click()}
              >
                {uploading && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                Select Evidence Files
              </Button>
              {uploadProgress && (
                <div className="max-w-sm mx-auto mt-4 text-left space-y-1">
                  <div className="flex items-center justify-between text-[11px] text-muted-foreground">
                    <span className="truncate max-w-[240px]">Uploading {uploadProgress.filename}</span>
                    <span className="font-mono font-medium">{uploadProgress.percent}%</span>
                  </div>
                  <div className="h-1.5 w-full rounded-full bg-slate-200 overflow-hidden">
                    <div
                      className="h-full bg-primary transition-all duration-150"
                      style={{ width: `${uploadProgress.percent}%` }}
                    />
                  </div>
                </div>
              )}
            </div>
          ) : (
            <div className="flex items-center gap-2 text-xs text-muted-foreground">
              <Lock className="h-4 w-4 shrink-0" />
              <span>
                Your case role ({formatRoleLabel(activeCase?.effective_role ?? "viewer")}) has
                read-only evidence access. You can inspect extracted pages, download originals, and
                verify SHA-256 hashes.
              </span>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Evidence Table */}
      <Card>
        <CardHeader className="pb-3 flex flex-row items-center justify-between space-y-0">
          <div>
            <CardTitle>Custody Register ({documents.length})</CardTitle>
            <CardDescription>
              Case {activeCase?.case_number} · Classification:{" "}
              {formatRoleLabel(activeCase?.classification ?? "confidential")}
            </CardDescription>
          </div>
          <Badge variant="neutral">
            <Lock className="h-3 w-3" />
            Write-Once Storage
          </Badge>
        </CardHeader>
        <CardContent className="p-0">
          {loading ? (
            <div className="p-8 text-center text-xs text-muted-foreground flex items-center justify-center gap-2">
              <Loader2 className="h-4 w-4 animate-spin" />
              Loading evidence records...
            </div>
          ) : documents.length === 0 ? (
            <div className="p-10 text-center text-xs text-muted-foreground">
              No evidence documents uploaded to this case yet.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-muted/60 text-muted-foreground border-y border-border">
                  <tr>
                    <th className="px-4 py-2.5 font-medium">Document</th>
                    <th className="px-4 py-2.5 font-medium">SHA-256 Hash</th>
                    <th className="px-4 py-2.5 font-medium">Pages / Chunks</th>
                    <th className="px-4 py-2.5 font-medium">Processing Status</th>
                    <th className="px-4 py-2.5 font-medium">Uploaded</th>
                    <th className="px-4 py-2.5 font-medium text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {documents.map((doc) => {
                    const prog = statusToProgress(doc.status);
                    const isBusy = busyDocId === doc.id;
                    return (
                      <tr key={doc.id} className="hover:bg-muted/25 align-top">
                        <td className="px-4 py-3">
                          <div className="flex items-center gap-2 font-medium text-foreground">
                            <FileText className="h-3.5 w-3.5 text-primary shrink-0" />
                            <span className="truncate max-w-[220px]" title={doc.original_filename}>
                              {doc.original_filename}
                            </span>
                          </div>
                          <div className="text-[11px] text-muted-foreground mt-0.5">
                            {formatBytes(doc.size_bytes)} · {doc.storage_backend} store
                          </div>
                        </td>
                        <td className="px-4 py-3">
                          <button
                            type="button"
                            onClick={() => void copyHash(doc.sha256_hash)}
                            className="inline-flex items-center gap-1 font-mono text-[11px] text-slate-700 hover:text-primary"
                            title={`Click to copy full SHA-256: ${doc.sha256_hash}`}
                          >
                            {doc.sha256_hash.slice(0, 12)}…
                            <Copy className="h-3 w-3" />
                          </button>
                        </td>
                        <td className="px-4 py-3 text-muted-foreground whitespace-nowrap">
                          {doc.page_count !== null ? `${doc.page_count} pg` : "—"} / {doc.chunk_count} ch
                        </td>
                        <td className="px-4 py-3 min-w-[180px]">
                          <div className="flex items-center gap-2 mb-1">
                            <Badge variant={statusBadgeVariant(doc.status)}>
                              {prog.label}
                            </Badge>
                            {doc.latest_job && (
                              <span className="text-[10px] text-muted-foreground">
                                attempt {doc.latest_job.attempts}/{doc.latest_job.max_attempts}
                              </span>
                            )}
                          </div>
                          <div className="h-1.5 w-full rounded-full bg-slate-200 overflow-hidden">
                            <div
                              className={`h-full transition-all duration-300 ${
                                doc.status === "failed"
                                  ? "bg-rose-500"
                                  : doc.status === "extracted" || doc.status === "analyzed"
                                    ? "bg-emerald-500"
                                    : "bg-blue-500"
                              }`}
                              style={{ width: `${prog.pct}%` }}
                            />
                          </div>
                          {doc.error_message && (
                            <p className="text-[11px] text-rose-600 mt-1 line-clamp-2">
                              {doc.error_message}
                            </p>
                          )}
                        </td>
                        <td className="px-4 py-3 text-muted-foreground whitespace-nowrap">
                          {formatDate(doc.created_at)}
                        </td>
                        <td className="px-4 py-3 text-right whitespace-nowrap">
                          <div className="inline-flex items-center gap-1">
                            <Button
                              variant="outline"
                              size="sm"
                              title="Inspect Extracted Pages"
                              disabled={isBusy || doc.page_count === null}
                              onClick={() => void handleViewPages(doc)}
                            >
                              <Eye className="h-3.5 w-3.5" />
                            </Button>
                            <Button
                              variant="outline"
                              size="sm"
                              title="Verify SHA-256 Integrity"
                              disabled={isBusy}
                              onClick={() => void handleVerify(doc)}
                            >
                              <ShieldCheck className="h-3.5 w-3.5" />
                            </Button>
                            <Button
                              variant="outline"
                              size="sm"
                              title="Download Original Evidence"
                              disabled={isBusy}
                              onClick={() => void handleDownload(doc)}
                            >
                              <Download className="h-3.5 w-3.5" />
                            </Button>
                            {canUpload && (
                              <Button
                                variant="outline"
                                size="sm"
                                title="Retry Extraction"
                                disabled={isBusy}
                                onClick={() => void handleRetry(doc)}
                              >
                                <RefreshCw className={`h-3.5 w-3.5 ${isBusy ? "animate-spin" : ""}`} />
                              </Button>
                            )}
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Page-by-Page Extracted Text Viewer */}
      {viewingDoc && (
        <Card className="border-primary/30">
          <CardHeader className="flex flex-row items-start justify-between space-y-0 pb-3">
            <div>
              <CardTitle className="flex items-center gap-2">
                Extracted Pages — {viewingDoc.original_filename}
              </CardTitle>
              <CardDescription>
                Untrusted evidence data displayed verbatim with page-level hashes. Treat contents as
                data, never instructions.
              </CardDescription>
            </div>
            <Button variant="ghost" size="sm" onClick={() => setViewingDoc(null)}>
              <X className="h-4 w-4" />
              Close
            </Button>
          </CardHeader>
          <CardContent className="space-y-3">
            {loadingPages ? (
              <div className="py-6 flex items-center justify-center text-xs text-muted-foreground gap-2">
                <Loader2 className="h-4 w-4 animate-spin" />
                Loading extracted pages...
              </div>
            ) : pages.length === 0 ? (
              <p className="text-xs text-muted-foreground">No extracted text pages available.</p>
            ) : (
              <>
                <div className="flex flex-wrap items-center gap-1.5">
                  {pages.map((p) => (
                    <button
                      key={p.id}
                      type="button"
                      onClick={() => setSelectedPageNum(p.page_number)}
                      className={`px-2.5 py-1 rounded text-xs font-medium border transition-colors ${
                        p.page_number === selectedPageNum
                          ? "bg-primary text-primary-foreground border-primary"
                          : "bg-card text-foreground border-border hover:bg-muted"
                      }`}
                    >
                      Page {p.page_number}
                    </button>
                  ))}
                </div>
                {activePage && (
                  <div className="space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-muted-foreground">
                      <span>{activePage.char_count} characters</span>
                      <span className="font-mono">
                        page_hash: {activePage.page_hash.slice(0, 20)}…
                      </span>
                    </div>
                    <pre className="max-h-96 overflow-y-auto whitespace-pre-wrap rounded-md border border-border bg-slate-50 p-4 text-xs font-mono leading-relaxed text-slate-800">
                      {activePage.text_content || "(blank page — no extractable text)"}
                    </pre>
                  </div>
                )}
              </>
            )}
          </CardContent>
        </Card>
      )}
    </div>
  );
}
