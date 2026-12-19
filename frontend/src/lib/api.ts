import type {
  AnalyzeCaseSummary,
  AuditEvent,
  AuthResponse,
  CaseClassification,
  CaseItem,
  CaseMember,
  CaseRole,
  CaseStatus,
  ChatMessage,
  ChatSession,
  DocumentPage,
  EvidenceDocument,
  FactItem,
  FindingItem,
  HealthResponse,
  IntegrityCheckResult,
  InvestigatorNote,
  ModelRun,
  OrgMember,
  OrgRole,
  OrganizationSummary,
  ProcessingJob,
  RemoveMemberResult,
  ResolvedEntity,
  ReviewDecision,
  ReviewItem,
  TimelineEntry,
  UserProfile,
} from "./types";

const API_BASE = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000/api/v1").replace(/\/$/, "");
const TOKEN_STORAGE_KEY = "evidenceiq_access_token";

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export function getStoredToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem(TOKEN_STORAGE_KEY);
}

export function setStoredToken(token: string | null): void {
  if (typeof window === "undefined") return;
  if (token) {
    window.localStorage.setItem(TOKEN_STORAGE_KEY, token);
  } else {
    window.localStorage.removeItem(TOKEN_STORAGE_KEY);
  }
}

async function request<T>(path: string, options: RequestInit = {}, token?: string | null): Promise<T> {
  const headers = new Headers(options.headers);
  if (!headers.has("Content-Type") && options.body && !(options.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }
  const authToken = token !== undefined ? token : getStoredToken();
  if (authToken) {
    headers.set("Authorization", `Bearer ${authToken}`);
  }

  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
    cache: "no-store",
  });

  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      if (typeof data?.detail === "string") {
        detail = data.detail;
      } else if (Array.isArray(data?.detail) && data.detail[0]?.msg) {
        detail = data.detail[0].msg;
      }
    } catch {
      // keep default message
    }
    throw new ApiError(detail, res.status);
  }

  if (res.status === 204) {
    return undefined as T;
  }
  return res.json() as Promise<T>;
}

export const api = {
  health: () => request<HealthResponse>("/health", {}, null),

  register: (payload: {
    organization_name: string;
    organization_description?: string;
    full_name: string;
    email: string;
    password: string;
  }) =>
    request<AuthResponse>(
      "/auth/register",
      { method: "POST", body: JSON.stringify(payload) },
      null
    ),

  login: (payload: { email: string; password: string }) =>
    request<AuthResponse>(
      "/auth/login",
      { method: "POST", body: JSON.stringify(payload) },
      null
    ),

  me: (token?: string | null) => request<UserProfile>("/auth/me", {}, token),

  logout: () => request<{ status: string }>("/auth/logout", { method: "POST" }),

  changePassword: (payload: {
    current_password: string;
    new_password: string;
    confirm_password: string;
  }) =>
    request<AuthResponse>("/auth/change-password", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getOrganization: (orgId: string) => request<OrganizationSummary>(`/organizations/${orgId}`),

  updateAiGovernance: (
    orgId: string,
    payload: { ai_data_processing_approved: boolean; ai_dpa_reference?: string }
  ) =>
    request<OrganizationSummary>(`/organizations/${orgId}/ai-governance`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  listOrgMembers: (orgId: string) => request<OrgMember[]>(`/organizations/${orgId}/members`),

  addOrgMember: (
    orgId: string,
    payload: { email: string; full_name: string; password: string; role: OrgRole }
  ) =>
    request<OrgMember>(`/organizations/${orgId}/members`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  updateOrgMemberRole: (orgId: string, membershipId: string, role: OrgRole) =>
    request<OrgMember>(`/organizations/${orgId}/members/${membershipId}`, {
      method: "PATCH",
      body: JSON.stringify({ role }),
    }),

  removeOrgMember: (orgId: string, membershipId: string) =>
    request<RemoveMemberResult>(`/organizations/${orgId}/members/${membershipId}`, {
      method: "DELETE",
    }),

  listAuditEvents: (orgId: string, limit = 50) =>
    request<AuditEvent[]>(`/organizations/${orgId}/audit-events?limit=${limit}`),

  listCases: () => request<CaseItem[]>("/cases"),

  createCase: (payload: {
    case_number: string;
    title: string;
    description?: string;
    classification: CaseClassification;
    allow_external_ai: boolean;
  }) =>
    request<CaseItem>("/cases", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  updateCase: (
    caseId: string,
    payload: {
      title?: string;
      description?: string;
      status?: CaseStatus;
      classification?: CaseClassification;
      allow_external_ai?: boolean;
    }
  ) =>
    request<CaseItem>(`/cases/${caseId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  listCaseMembers: (caseId: string) => request<CaseMember[]>(`/cases/${caseId}/members`),

  addCaseMember: (caseId: string, payload: { user_id: string; role: CaseRole }) =>
    request<CaseMember>(`/cases/${caseId}/members`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  removeCaseMember: (caseId: string, userId: string) =>
    request<void>(`/cases/${caseId}/members/${userId}`, { method: "DELETE" }),

  listDocuments: (caseId: string) =>
    request<EvidenceDocument[]>(`/cases/${caseId}/documents`),

  uploadDocument: (
    caseId: string,
    file: File,
    onProgress?: (percent: number) => void
  ): Promise<EvidenceDocument> => {
    return new Promise((resolve, reject) => {
      const form = new FormData();
      form.append("file", file);
      const xhr = new XMLHttpRequest();
      xhr.open("POST", `${API_BASE}/cases/${caseId}/documents`, true);
      const token = getStoredToken();
      if (token) {
        xhr.setRequestHeader("Authorization", `Bearer ${token}`);
      }
      if (onProgress) {
        xhr.upload.onprogress = (event) => {
          if (event.lengthComputable && event.total > 0) {
            onProgress(Math.min(100, Math.round((event.loaded / event.total) * 100)));
          }
        };
      }
      xhr.onload = () => {
        let parsed: Record<string, unknown> | null = null;
        try {
          parsed = JSON.parse(xhr.responseText);
        } catch {
          parsed = null;
        }
        if (xhr.status >= 200 && xhr.status < 300 && parsed) {
          onProgress?.(100);
          resolve(parsed as unknown as EvidenceDocument);
          return;
        }
        const detail =
          typeof parsed?.detail === "string"
            ? parsed.detail
            : `Upload failed (${xhr.status})`;
        reject(new ApiError(detail, xhr.status));
      };
      xhr.onerror = () => reject(new ApiError("Network error during evidence upload.", 0));
      xhr.send(form);
    });
  },

  listDocumentPages: (caseId: string, documentId: string) =>
    request<DocumentPage[]>(`/cases/${caseId}/documents/${documentId}/pages`),

  verifyDocumentIntegrity: (caseId: string, documentId: string) =>
    request<IntegrityCheckResult>(`/cases/${caseId}/documents/${documentId}/verify`, {
      method: "POST",
    }),

  retryDocumentExtraction: (caseId: string, documentId: string) =>
    request<ProcessingJob>(`/cases/${caseId}/documents/${documentId}/retry`, {
      method: "POST",
    }),

  downloadOriginalDocument: async (
    caseId: string,
    documentId: string,
    filename: string
  ): Promise<void> => {
    const token = getStoredToken();
    const res = await fetch(`${API_BASE}/cases/${caseId}/documents/${documentId}/download`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
      cache: "no-store",
    });
    if (!res.ok) {
      let detail = `Download failed (${res.status})`;
      try {
        const data = await res.json();
        if (typeof data?.detail === "string") detail = data.detail;
      } catch {
        // keep fallback
      }
      throw new ApiError(detail, res.status);
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  },

  analyzeCase: (caseId: string) =>
    request<AnalyzeCaseSummary>(`/cases/${caseId}/analyze`, { method: "POST" }),

  listFacts: (caseId: string, params?: { q?: string; uncertainty?: string }) => {
    const qs = new URLSearchParams();
    if (params?.q) qs.set("q", params.q);
    if (params?.uncertainty) qs.set("uncertainty", params.uncertainty);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return request<FactItem[]>(`/cases/${caseId}/facts${suffix}`);
  },

  listEntities: (caseId: string) => request<ResolvedEntity[]>(`/cases/${caseId}/entities`),

  listFindings: (caseId: string, classification?: string) => {
    const suffix = classification ? `?classification=${encodeURIComponent(classification)}` : "";
    return request<FindingItem[]>(`/cases/${caseId}/findings${suffix}`);
  },

  listModelRuns: (caseId: string) => request<ModelRun[]>(`/cases/${caseId}/model-runs`),

  listChatSessions: (caseId: string) =>
    request<ChatSession[]>(`/cases/${caseId}/chat/sessions`),

  createChatSession: (caseId: string, title = "New Investigation Session") =>
    request<ChatSession>(`/cases/${caseId}/chat/sessions`, {
      method: "POST",
      body: JSON.stringify({ title }),
    }),

  listChatMessages: (caseId: string, sessionId: string) =>
    request<ChatMessage[]>(`/cases/${caseId}/chat/sessions/${sessionId}/messages`),

  askAssistant: (caseId: string, sessionId: string, question: string) =>
    request<ChatMessage>(`/cases/${caseId}/chat/sessions/${sessionId}/messages`, {
      method: "POST",
      body: JSON.stringify({ question }),
    }),

  listFindingReviews: (caseId: string, findingId: string) =>
    request<ReviewItem[]>(`/cases/${caseId}/findings/${findingId}/reviews`),

  submitFindingReview: (
    caseId: string,
    findingId: string,
    payload: { decision: ReviewDecision; rationale: string }
  ) =>
    request<ReviewItem>(`/cases/${caseId}/findings/${findingId}/reviews`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  listNotes: (caseId: string) => request<InvestigatorNote[]>(`/cases/${caseId}/notes`),

  addNote: (
    caseId: string,
    payload: { content: string; linked_document_id?: string; page_number?: number }
  ) =>
    request<InvestigatorNote>(`/cases/${caseId}/notes`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  listCaseJobs: (caseId: string) => request<ProcessingJob[]>(`/cases/${caseId}/jobs`),

  retryFailedJob: (caseId: string, jobId: string) =>
    request<ProcessingJob>(`/cases/${caseId}/jobs/${jobId}/retry`, { method: "POST" }),

  getCaseTimeline: (caseId: string) => request<TimelineEntry[]>(`/cases/${caseId}/timeline`),

  getOpsMetrics: () => request<Record<string, unknown>>("/ops/metrics"),

  recoverStaleJobs: () =>
    request<{ recovered_jobs: number }>("/ops/recover-stale-jobs", { method: "POST" }),

  exportCaseReport: async (
    caseId: string,
    caseNumber: string,
    format: "pdf" | "markdown" | "json"
  ): Promise<void> => {
    const token = getStoredToken();
    const res = await fetch(
      `${API_BASE}/cases/${caseId}/reports/export?format=${encodeURIComponent(format)}`,
      {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        cache: "no-store",
      }
    );
    if (!res.ok) {
      let detail = `Export failed (${res.status})`;
      try {
        const data = await res.json();
        if (typeof data?.detail === "string") detail = data.detail;
      } catch {
        // keep default
      }
      throw new ApiError(detail, res.status);
    }
    const blob = await res.blob();
    const ext = format === "markdown" ? "md" : format;
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `EvidenceIQ_${caseNumber.replace(/\s+/g, "_")}_report.${ext}`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  },
};
