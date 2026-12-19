"use client";

import * as React from "react";
import {
  ShieldCheck,
  LayoutDashboard,
  FolderKanban,
  FileText,
  Sparkles,
  Scale,
  MessageSquareText,
  FileOutput,
  Users,
  LogOut,
  Plus,
  Lock,
  CheckCircle2,
  AlertTriangle,
  Database,
  Activity,
  Loader2,
  RefreshCw,
  Settings2,
  FolderOpen,
  Trash2,
  Bell,
  Clock,
  KeyRound,
} from "lucide-react";
import { api, ApiError } from "@/lib/api";
import type {
  AuditEvent,
  AuthResponse,
  CaseClassification,
  CaseItem,
  CaseMember,
  CaseRole,
  CaseStatus,
  HealthResponse,
  OrgMember,
  OrgRole,
  OrganizationSummary,
  ProcessingJob,
  UserProfile,
} from "@/lib/types";
import { formatDate, formatRoleLabel } from "@/lib/utils";
import { EvidenceLibrary } from "@/components/evidence-library";
import { FactExplorer } from "@/components/fact-explorer";
import { ContradictionReview } from "@/components/contradiction-review";
import { AIAssistant } from "@/components/ai-assistant";
import { CaseTimeline } from "@/components/case-timeline";
import { ReportsPanel } from "@/components/reports-panel";
import { AccountSecurityPanel } from "@/components/account-security-panel";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Input, Select, Textarea } from "@/components/ui/input";

type NavKey =
  | "dashboard"
  | "cases"
  | "evidence"
  | "facts"
  | "contradictions"
  | "assistant"
  | "timeline"
  | "reports"
  | "team"
  | "account";

interface WorkspaceShellProps {
  user: UserProfile;
  organization: OrganizationSummary;
  health: HealthResponse | null;
  initialNotice?: string | null;
  onDismissInitialNotice?: () => void;
  onPasswordChanged: (auth: AuthResponse) => void;
  onLogout: () => void;
  onOrganizationUpdated: (org: OrganizationSummary) => void;
}

const ORG_ROLES: OrgRole[] = [
  "owner",
  "admin",
  "lead_investigator",
  "analyst",
  "reviewer",
  "viewer",
];

export function WorkspaceShell({
  user,
  organization,
  health,
  initialNotice,
  onDismissInitialNotice,
  onPasswordChanged,
  onLogout,
  onOrganizationUpdated,
}: WorkspaceShellProps) {
  const [activeNav, setActiveNav] = React.useState<NavKey>("dashboard");
  const [cases, setCases] = React.useState<CaseItem[]>([]);
  const [members, setMembers] = React.useState<OrgMember[]>([]);
  const [auditEvents, setAuditEvents] = React.useState<AuditEvent[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [bannerError, setBannerError] = React.useState<string | null>(null);
  const [bannerNotice, setBannerNotice] = React.useState<string | null>(initialNotice ?? null);

  React.useEffect(() => {
    if (initialNotice) {
      setBannerNotice(initialNotice);
      onDismissInitialNotice?.();
    }
  }, [initialNotice, onDismissInitialNotice]);

  // Delete member confirmation modal state (Owner-only)
  const [memberPendingDelete, setMemberPendingDelete] = React.useState<OrgMember | null>(null);
  const [deletingMember, setDeletingMember] = React.useState(false);

  // Create Case form state
  const [showCreateCase, setShowCreateCase] = React.useState(false);
  const [caseNumber, setCaseNumber] = React.useState("");
  const [caseTitle, setCaseTitle] = React.useState("");
  const [caseDescription, setCaseDescription] = React.useState("");
  const [caseClassification, setCaseClassification] =
    React.useState<CaseClassification>("confidential");
  const [caseAllowExternalAi, setCaseAllowExternalAi] = React.useState(false);
  const [creatingCase, setCreatingCase] = React.useState(false);

  // Selected / Managed Case state
  const [selectedCaseId, setSelectedCaseId] = React.useState<string | null>(null);
  const [managingCase, setManagingCase] = React.useState<CaseItem | null>(null);
  const [editCaseTitle, setEditCaseTitle] = React.useState("");
  const [editCaseDesc, setEditCaseDesc] = React.useState("");
  const [editCaseStatus, setEditCaseStatus] = React.useState<CaseStatus>("open");
  const [editCaseClass, setEditCaseClass] = React.useState<CaseClassification>("confidential");
  const [editCaseExternalAi, setEditCaseExternalAi] = React.useState(false);
  const [caseMembers, setCaseMembers] = React.useState<CaseMember[]>([]);
  const [assignUserId, setAssignUserId] = React.useState("");
  const [assignCaseRole, setAssignCaseRole] = React.useState<CaseRole>("analyst");
  const [savingCase, setSavingCase] = React.useState(false);

  // Add Member form state
  const [memberEmail, setMemberEmail] = React.useState("");
  const [memberName, setMemberName] = React.useState("");
  const [memberPassword, setMemberPassword] = React.useState("");
  const [memberRole, setMemberRole] = React.useState<OrgRole>("analyst");
  const [addingMember, setAddingMember] = React.useState(false);

  // AI Governance state
  const [dpaRef, setDpaRef] = React.useState(organization.ai_dpa_reference ?? "");
  const [savingGov, setSavingGov] = React.useState(false);

  // Live processing notifications state
  const [caseJobs, setCaseJobs] = React.useState<ProcessingJob[]>([]);
  const [showJobsPopover, setShowJobsPopover] = React.useState(false);

  React.useEffect(() => {
    if (!selectedCaseId) {
      setCaseJobs([]);
      return;
    }
    let alive = true;
    const poll = async () => {
      try {
        const jobs = await api.listCaseJobs(selectedCaseId);
        if (alive) setCaseJobs(jobs);
      } catch {
        // silent background poll
      }
    };
    void poll();
    const id = window.setInterval(() => {
      void poll();
    }, 5000);
    return () => {
      alive = false;
      window.clearInterval(id);
    };
  }, [selectedCaseId]);

  const activeJobsCount = caseJobs.filter(
    (j) => j.status === "queued" || j.status === "running"
  ).length;
  const failedJobsCount = caseJobs.filter(
    (j) => j.status === "failed" || j.status === "dead_letter"
  ).length;

  const currentMembership = user.memberships.find(
    (m) => m.organization_id === organization.id
  );
  const userRole = currentMembership?.role ?? "viewer";
  const isOwner = userRole === "owner";
  const isAdmin = userRole === "owner" || userRole === "admin";
  const canCreateCase = isAdmin || userRole === "lead_investigator";
  const ownerCount = members.filter((m) => m.role === "owner").length;

  const loadWorkspaceData = React.useCallback(async () => {
    setLoading(true);
    setBannerError(null);
    try {
      const [caseList, memberList] = await Promise.all([
        api.listCases(),
        api.listOrgMembers(organization.id),
      ]);
      setCases(caseList);
      setSelectedCaseId((prev) => prev ?? caseList[0]?.id ?? null);
      setMembers(memberList);
      if (isAdmin) {
        const events = await api.listAuditEvents(organization.id, 30);
        setAuditEvents(events);
      } else {
        setAuditEvents([]);
      }
    } catch (err) {
      setBannerError(err instanceof ApiError ? err.message : "Failed to load workspace data.");
    } finally {
      setLoading(false);
    }
  }, [organization.id, isAdmin]);

  React.useEffect(() => {
    void loadWorkspaceData();
  }, [loadWorkspaceData]);

  async function handleCreateCase(e: React.FormEvent) {
    e.preventDefault();
    setBannerError(null);
    setBannerNotice(null);
    setCreatingCase(true);
    try {
      const created = await api.createCase({
        case_number: caseNumber,
        title: caseTitle,
        description: caseDescription || undefined,
        classification: caseClassification,
        allow_external_ai: caseAllowExternalAi,
      });
      setCases((prev) => [created, ...prev]);
      setSelectedCaseId(created.id);
      setCaseNumber("");
      setCaseTitle("");
      setCaseDescription("");
      setCaseClassification("confidential");
      setCaseAllowExternalAi(false);
      setShowCreateCase(false);
      setBannerNotice(`Case ${created.case_number} created and assigned.`);
      if (isAdmin) {
        const events = await api.listAuditEvents(organization.id, 30);
        setAuditEvents(events);
      }
    } catch (err) {
      setBannerError(err instanceof ApiError ? err.message : "Failed to create case.");
    } finally {
      setCreatingCase(false);
    }
  }

  async function handleAddMember(e: React.FormEvent) {
    e.preventDefault();
    setBannerError(null);
    setBannerNotice(null);
    setAddingMember(true);
    try {
      const added = await api.addOrgMember(organization.id, {
        email: memberEmail,
        full_name: memberName,
        password: memberPassword,
        role: memberRole,
      });
      setMembers((prev) => [...prev, added]);
      setMemberEmail("");
      setMemberName("");
      setMemberPassword("");
      setMemberRole("analyst");
      setBannerNotice(`Added ${added.full_name} as ${formatRoleLabel(added.role)}.`);
      const events = await api.listAuditEvents(organization.id, 30);
      setAuditEvents(events);
    } catch (err) {
      setBannerError(err instanceof ApiError ? err.message : "Failed to add team member.");
    } finally {
      setAddingMember(false);
    }
  }

  async function handleRoleChange(membershipId: string, newRole: OrgRole) {
    setBannerError(null);
    setBannerNotice(null);
    try {
      const updated = await api.updateOrgMemberRole(organization.id, membershipId, newRole);
      setMembers((prev) =>
        prev.map((m) => (m.membership_id === membershipId ? updated : m))
      );
      setBannerNotice(`Updated ${updated.full_name}'s role to ${formatRoleLabel(updated.role)}.`);
      const events = await api.listAuditEvents(organization.id, 30);
      setAuditEvents(events);
    } catch (err) {
      setBannerError(err instanceof ApiError ? err.message : "Role update failed.");
    }
  }

  async function handleConfirmDeleteMember() {
    if (!memberPendingDelete) return;
    setBannerError(null);
    setBannerNotice(null);
    setDeletingMember(true);
    try {
      const res = await api.removeOrgMember(
        organization.id,
        memberPendingDelete.membership_id
      );
      setMembers((prev) =>
        prev.filter((m) => m.membership_id !== memberPendingDelete.membership_id)
      );
      setMemberPendingDelete(null);
      setBannerNotice(
        `Removed ${res.full_name} (${res.email}) from organization. Active access revoked; historical records and audit history preserved.`
      );
      const events = await api.listAuditEvents(organization.id, 30);
      setAuditEvents(events);
    } catch (err) {
      setBannerError(err instanceof ApiError ? err.message : "Failed to remove member.");
    } finally {
      setDeletingMember(false);
    }
  }

  async function handleToggleAiGovernance(approved: boolean) {
    setBannerError(null);
    setBannerNotice(null);
    setSavingGov(true);
    try {
      const updated = await api.updateAiGovernance(organization.id, {
        ai_data_processing_approved: approved,
        ai_dpa_reference: dpaRef || undefined,
      });
      onOrganizationUpdated(updated);
      setBannerNotice(
        approved
          ? "External AI data processing approved for this organization."
          : "External AI data processing revoked. Evidence remains local-only."
      );
      const events = await api.listAuditEvents(organization.id, 30);
      setAuditEvents(events);
    } catch (err) {
      setBannerError(err instanceof ApiError ? err.message : "Governance update failed.");
    } finally {
      setSavingGov(false);
    }
  }

  async function openManageCase(c: CaseItem) {
    setManagingCase(c);
    setEditCaseTitle(c.title);
    setEditCaseDesc(c.description ?? "");
    setEditCaseStatus(c.status);
    setEditCaseClass(c.classification);
    setEditCaseExternalAi(c.allow_external_ai);
    setAssignUserId("");
    setBannerError(null);
    try {
      const list = await api.listCaseMembers(c.id);
      setCaseMembers(list);
    } catch (err) {
      setBannerError(err instanceof ApiError ? err.message : "Failed to load case members.");
    }
  }

  async function handleSaveCase(e: React.FormEvent) {
    e.preventDefault();
    if (!managingCase) return;
    setSavingCase(true);
    setBannerError(null);
    setBannerNotice(null);
    try {
      const updated = await api.updateCase(managingCase.id, {
        title: editCaseTitle,
        description: editCaseDesc,
        status: editCaseStatus,
        classification: editCaseClass,
        allow_external_ai: editCaseExternalAi,
      });
      setCases((prev) => prev.map((c) => (c.id === updated.id ? updated : c)));
      setManagingCase(updated);
      setBannerNotice(`Updated case ${updated.case_number}.`);
    } catch (err) {
      setBannerError(err instanceof ApiError ? err.message : "Failed to update case.");
    } finally {
      setSavingCase(false);
    }
  }

  async function handleAssignCaseMember(e: React.FormEvent) {
    e.preventDefault();
    if (!managingCase || !assignUserId) return;
    setBannerError(null);
    setBannerNotice(null);
    try {
      const added = await api.addCaseMember(managingCase.id, {
        user_id: assignUserId,
        role: assignCaseRole,
      });
      setCaseMembers((prev) => [...prev, added]);
      setCases((prev) =>
        prev.map((c) =>
          c.id === managingCase.id ? { ...c, member_count: c.member_count + 1 } : c
        )
      );
      setAssignUserId("");
      setBannerNotice(`Assigned ${added.full_name} to ${managingCase.case_number}.`);
    } catch (err) {
      setBannerError(err instanceof ApiError ? err.message : "Failed to assign case member.");
    }
  }

  async function handleRemoveCaseMember(userId: string) {
    if (!managingCase) return;
    setBannerError(null);
    try {
      await api.removeCaseMember(managingCase.id, userId);
      setCaseMembers((prev) => prev.filter((m) => m.user_id !== userId));
      setCases((prev) =>
        prev.map((c) =>
          c.id === managingCase.id
            ? { ...c, member_count: Math.max(0, c.member_count - 1) }
            : c
        )
      );
    } catch (err) {
      setBannerError(err instanceof ApiError ? err.message : "Failed to remove case member.");
    }
  }

  const navItems: Array<{ key: NavKey; label: string; icon: React.ReactNode; phase?: string }> = [
    { key: "dashboard", label: "Dashboard", icon: <LayoutDashboard className="h-4 w-4" /> },
    { key: "cases", label: "Cases", icon: <FolderKanban className="h-4 w-4" /> },
    { key: "evidence", label: "Evidence Library", icon: <FileText className="h-4 w-4" /> },
    { key: "facts", label: "Fact Explorer", icon: <Sparkles className="h-4 w-4" /> },
    { key: "contradictions", label: "Contradiction Review", icon: <Scale className="h-4 w-4" /> },
    { key: "assistant", label: "AI Assistant", icon: <MessageSquareText className="h-4 w-4" /> },
    { key: "timeline", label: "Notes & Timeline", icon: <Clock className="h-4 w-4" /> },
    { key: "reports", label: "Reports", icon: <FileOutput className="h-4 w-4" /> },
    { key: "team", label: "Team & Governance", icon: <Users className="h-4 w-4" /> },
    { key: "account", label: "My Account / Security", icon: <KeyRound className="h-4 w-4" /> },
  ];

  return (
    <div className="min-h-screen flex bg-background text-foreground">
      {/* Sidebar */}
      <aside className="w-64 shrink-0 bg-slate-950 text-slate-200 flex flex-col border-r border-slate-800">
        <div className="p-5 border-b border-slate-800 flex items-center gap-2.5">
          <div className="h-8 w-8 rounded-md bg-blue-600/20 border border-blue-500/40 flex items-center justify-center">
            <ShieldCheck className="h-4 w-4 text-blue-400" />
          </div>
          <div className="min-w-0">
            <div className="text-sm font-semibold text-white truncate">EvidenceIQ</div>
            <div className="text-[11px] text-slate-400 truncate">{organization.name}</div>
          </div>
        </div>

        <nav className="flex-1 p-3 space-y-1">
          {navItems.map((item) => {
            const active = activeNav === item.key;
            return (
              <button
                key={item.key}
                type="button"
                onClick={() => setActiveNav(item.key)}
                className={`w-full flex items-center justify-between px-3 py-2 rounded-md text-xs font-medium transition-colors ${
                  active
                    ? "bg-blue-600/20 text-white border border-blue-500/30"
                    : "text-slate-300 hover:bg-slate-900 hover:text-white border border-transparent"
                }`}
              >
                <span className="flex items-center gap-2.5">
                  {item.icon}
                  {item.label}
                </span>
                {item.phase && (
                  <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-800 text-slate-400">
                    {item.phase}
                  </span>
                )}
              </button>
            );
          })}
        </nav>

        <div className="p-4 border-t border-slate-800 space-y-3">
          <div className="text-xs">
            <div className="font-medium text-white truncate">{user.full_name}</div>
            <div className="text-[11px] text-slate-400 truncate">{user.email}</div>
            <div className="mt-1.5">
              <Badge variant="info" className="bg-blue-950 text-blue-200 border-blue-800">
                {formatRoleLabel(userRole)}
              </Badge>
            </div>
          </div>
          <Button
            variant="outline"
            size="sm"
            onClick={onLogout}
            className="w-full bg-slate-900 border-slate-700 text-slate-200 hover:bg-slate-800 hover:text-white"
          >
            <LogOut className="h-3.5 w-3.5" />
            Sign Out
          </Button>
        </div>
      </aside>

      {/* Main Content */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Top bar */}
        <header className="h-14 border-b border-border bg-card px-6 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3 min-w-0">
            <h1 className="text-sm font-semibold truncate">
              {navItems.find((n) => n.key === activeNav)?.label}
            </h1>
            <Badge variant={organization.ai_data_processing_approved ? "warning" : "success"}>
              <Lock className="h-3 w-3" />
              {organization.ai_data_processing_approved
                ? "External AI Approved (DPA)"
                : "Local-Only Evidence Mode"}
            </Badge>
          </div>
          <div className="flex items-center gap-2 relative">
            {health && (
              <Badge variant={health.database.status === "ok" ? "success" : "danger"}>
                <Database className="h-3 w-3" />
                {health.database.detail}
              </Badge>
            )}
            <Button
              variant="outline"
              size="sm"
              onClick={() => setShowJobsPopover((v) => !v)}
              title="Live Processing Notifications"
            >
              <Bell className={`h-3.5 w-3.5 ${activeJobsCount > 0 ? "text-blue-600 animate-pulse" : ""}`} />
              <span>
                {activeJobsCount > 0
                  ? `${activeJobsCount} Processing`
                  : failedJobsCount > 0
                    ? `${failedJobsCount} Failed`
                    : `${caseJobs.length} Jobs`}
              </span>
            </Button>
            {showJobsPopover && (
              <div className="absolute right-0 top-10 z-50 w-80 rounded-lg border border-border bg-card shadow-lg p-3 space-y-2">
                <div className="flex items-center justify-between text-xs font-semibold">
                  <span>Live Processing Queue</span>
                  <button
                    type="button"
                    className="text-[11px] font-normal text-muted-foreground hover:text-foreground"
                    onClick={() => setShowJobsPopover(false)}
                  >
                    Close
                  </button>
                </div>
                {caseJobs.length === 0 ? (
                  <p className="text-[11px] text-muted-foreground py-2">
                    No background jobs for the selected case yet.
                  </p>
                ) : (
                  <div className="space-y-1.5 max-h-60 overflow-y-auto">
                    {caseJobs.slice(0, 8).map((j) => (
                      <div key={j.id} className="rounded border border-border p-2 text-[11px] space-y-0.5">
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-mono font-medium truncate">{j.job_type}</span>
                          <Badge
                            variant={
                              j.status === "succeeded"
                                ? "success"
                                : j.status === "running" || j.status === "queued"
                                  ? "info"
                                  : "danger"
                            }
                          >
                            {j.status}
                          </Badge>
                        </div>
                        <div className="text-[10px] text-muted-foreground">
                          Attempt {j.attempts}/{j.max_attempts} · {formatDate(j.updated_at)}
                        </div>
                        {j.last_error && (
                          <div className="text-[10px] text-rose-600 line-clamp-2">{j.last_error}</div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
            <Button variant="outline" size="sm" onClick={() => void loadWorkspaceData()}>
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              Refresh
            </Button>
          </div>
        </header>

        <main className="flex-1 p-6 space-y-5 overflow-y-auto">
          {bannerError && (
            <div className="flex items-center gap-2 rounded-md border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-700">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              <span>{bannerError}</span>
            </div>
          )}
          {bannerNotice && (
            <div className="flex items-center gap-2 rounded-md border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs text-emerald-700">
              <CheckCircle2 className="h-4 w-4 shrink-0" />
              <span>{bannerNotice}</span>
            </div>
          )}

          {/* DASHBOARD */}
          {activeNav === "dashboard" && (
            <div className="space-y-5">
              <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-4">
                <Card>
                  <CardHeader className="pb-1">
                    <CardDescription>Authorized Cases</CardDescription>
                    <CardTitle className="text-2xl font-semibold">{cases.length}</CardTitle>
                  </CardHeader>
                  <CardContent className="text-xs text-muted-foreground">
                    Scoped by org &amp; case RBAC
                  </CardContent>
                </Card>
                <Card>
                  <CardHeader className="pb-1">
                    <CardDescription>Team Members</CardDescription>
                    <CardTitle className="text-2xl font-semibold">{members.length}</CardTitle>
                  </CardHeader>
                  <CardContent className="text-xs text-muted-foreground">
                    Role-based access active
                  </CardContent>
                </Card>
                <Card>
                  <CardHeader className="pb-1">
                    <CardDescription>Evidence Documents</CardDescription>
                    <CardTitle className="text-2xl font-semibold">
                      {cases.reduce((sum, c) => sum + c.document_count, 0)}
                    </CardTitle>
                  </CardHeader>
                  <CardContent className="text-xs text-muted-foreground">
                    SHA-256 immutable storage
                  </CardContent>
                </Card>
                <Card>
                  <CardHeader className="pb-1">
                    <CardDescription>System Health</CardDescription>
                    <CardTitle className="text-2xl font-semibold capitalize">
                      {health?.status ?? "Checking"}
                    </CardTitle>
                  </CardHeader>
                  <CardContent className="text-xs text-muted-foreground">
                    Supabase: {health?.supabase.status ?? "unknown"}
                  </CardContent>
                </Card>
              </div>

              <div className="grid lg:grid-cols-3 gap-5">
                <Card className="lg:col-span-2">
                  <CardHeader className="flex flex-row items-center justify-between space-y-0">
                    <div>
                      <CardTitle>Active Investigation Cases</CardTitle>
                      <CardDescription>
                        Only cases authorized for your organization and role are displayed.
                      </CardDescription>
                    </div>
                    {canCreateCase && (
                      <Button
                        size="sm"
                        onClick={() => {
                          setActiveNav("cases");
                          setShowCreateCase(true);
                        }}
                      >
                        <Plus className="h-3.5 w-3.5" />
                        New Case
                      </Button>
                    )}
                  </CardHeader>
                  <CardContent>
                    {loading ? (
                      <div className="py-8 flex items-center justify-center text-xs text-muted-foreground">
                        <Loader2 className="h-4 w-4 animate-spin mr-2" />
                        Loading cases...
                      </div>
                    ) : cases.length === 0 ? (
                      <div className="rounded-md border border-dashed border-border p-8 text-center">
                        <FolderKanban className="h-6 w-6 text-muted-foreground mx-auto mb-2" />
                        <p className="text-sm font-medium">No cases created yet</p>
                        <p className="text-xs text-muted-foreground mt-1">
                          {canCreateCase
                            ? "Create your first investigation case to prepare for immutable evidence ingestion."
                            : "Ask an organization owner or lead investigator to assign you to a case."}
                        </p>
                      </div>
                    ) : (
                      <div className="divide-y divide-border">
                        {cases.slice(0, 6).map((c) => (
                          <div key={c.id} className="py-3 flex items-center justify-between gap-4">
                            <div className="min-w-0">
                              <div className="flex items-center gap-2">
                                <span className="font-mono text-xs font-semibold text-primary">
                                  {c.case_number}
                                </span>
                                <span className="text-sm font-medium truncate">{c.title}</span>
                              </div>
                              <p className="text-xs text-muted-foreground mt-0.5">
                                Classification: {c.classification} · Members: {c.member_count} · Docs:{" "}
                                {c.document_count}
                              </p>
                            </div>
                            <div className="flex items-center gap-2 shrink-0">
                              <Badge variant={c.status === "open" ? "success" : "neutral"}>
                                {formatRoleLabel(c.status)}
                              </Badge>
                              <Badge variant="info">{formatRoleLabel(c.effective_role)}</Badge>
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </CardContent>
                </Card>

                <Card>
                  <CardHeader>
                    <CardTitle className="flex items-center gap-2">
                      <Activity className="h-4 w-4 text-primary" />
                      Recent Audit Events
                    </CardTitle>
                    <CardDescription>
                      {isAdmin
                        ? "Append-only security and governance log."
                        : "Visible to organization Owners and Admins."}
                    </CardDescription>
                  </CardHeader>
                  <CardContent>
                    {!isAdmin ? (
                      <p className="text-xs text-muted-foreground">
                        Your role ({formatRoleLabel(userRole)}) does not have permission to view
                        organization-wide audit events.
                      </p>
                    ) : auditEvents.length === 0 ? (
                      <p className="text-xs text-muted-foreground">No events recorded yet.</p>
                    ) : (
                      <div className="space-y-3">
                        {auditEvents.slice(0, 6).map((ev) => (
                          <div key={ev.id} className="text-xs border-b border-border pb-2 last:border-0">
                            <div className="flex items-center justify-between gap-2">
                              <span className="font-mono font-medium text-foreground truncate">
                                {ev.action}
                              </span>
                              <Badge variant={ev.outcome === "success" ? "success" : "danger"}>
                                {ev.outcome}
                              </Badge>
                            </div>
                            <div className="text-[11px] text-muted-foreground mt-0.5">
                              {formatDate(ev.created_at)}
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </CardContent>
                </Card>
              </div>
            </div>
          )}

          {/* CASES */}
          {activeNav === "cases" && (
            <div className="space-y-5">
              <div className="flex items-center justify-between gap-4">
                <div>
                  <h2 className="text-base font-semibold">Case Registry</h2>
                  <p className="text-xs text-muted-foreground">
                    Every case isolates evidence files, extracted facts, findings, chat history, and
                    audit events.
                  </p>
                </div>
                {canCreateCase && (
                  <Button size="sm" onClick={() => setShowCreateCase((v) => !v)}>
                    <Plus className="h-3.5 w-3.5" />
                    {showCreateCase ? "Close Form" : "Create Case"}
                  </Button>
                )}
              </div>

              {showCreateCase && canCreateCase && (
                <Card className="border-primary/30">
                  <CardHeader>
                    <CardTitle>Create New Investigation Case</CardTitle>
                    <CardDescription>
                      You will be automatically assigned as the Lead Investigator for this case.
                    </CardDescription>
                  </CardHeader>
                  <CardContent>
                    <form onSubmit={handleCreateCase} className="grid md:grid-cols-2 gap-4">
                      <div>
                        <label className="block text-xs font-medium mb-1">Case Number</label>
                        <Input
                          required
                          placeholder="INV-2026-001"
                          value={caseNumber}
                          onChange={(e) => setCaseNumber(e.target.value)}
                        />
                      </div>
                      <div>
                        <label className="block text-xs font-medium mb-1">Classification</label>
                        <Select
                          value={caseClassification}
                          onChange={(e) =>
                            setCaseClassification(e.target.value as CaseClassification)
                          }
                        >
                          <option value="internal">Internal</option>
                          <option value="confidential">Confidential</option>
                          <option value="restricted">Restricted</option>
                          <option value="privileged">Privileged (Legal Hold)</option>
                        </Select>
                      </div>
                      <div className="md:col-span-2">
                        <label className="block text-xs font-medium mb-1">Case Title</label>
                        <Input
                          required
                          minLength={3}
                          placeholder="Q3 Vendor Invoice Discrepancy Review"
                          value={caseTitle}
                          onChange={(e) => setCaseTitle(e.target.value)}
                        />
                      </div>
                      <div className="md:col-span-2">
                        <label className="block text-xs font-medium mb-1">Scope / Description</label>
                        <Textarea
                          rows={2}
                          placeholder="Key allegations, timeframe, custodians, and investigative questions..."
                          value={caseDescription}
                          onChange={(e) => setCaseDescription(e.target.value)}
                        />
                      </div>
                      <div className="md:col-span-2 flex items-center gap-2">
                        <input
                          id="allowExternalAi"
                          type="checkbox"
                          checked={caseAllowExternalAi}
                          onChange={(e) => setCaseAllowExternalAi(e.target.checked)}
                          className="rounded border-border"
                        />
                        <label htmlFor="allowExternalAi" className="text-xs text-muted-foreground">
                          Permit external AI processing (still requires global env flag &amp; org DPA approval)
                        </label>
                      </div>
                      <div className="md:col-span-2 flex justify-end gap-2">
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => setShowCreateCase(false)}
                        >
                          Cancel
                        </Button>
                        <Button type="submit" size="sm" disabled={creatingCase}>
                          {creatingCase && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                          Create Case
                        </Button>
                      </div>
                    </form>
                  </CardContent>
                </Card>
              )}

              <Card>
                <CardContent className="p-0">
                  {cases.length === 0 ? (
                    <div className="p-10 text-center text-xs text-muted-foreground">
                      No authorized cases found.
                    </div>
                  ) : (
                    <div className="overflow-x-auto">
                      <table className="w-full text-left text-xs">
                        <thead className="bg-muted/60 text-muted-foreground border-b border-border">
                          <tr>
                            <th className="px-4 py-3 font-medium">Case #</th>
                            <th className="px-4 py-3 font-medium">Title</th>
                            <th className="px-4 py-3 font-medium">Classification</th>
                            <th className="px-4 py-3 font-medium">Status</th>
                            <th className="px-4 py-3 font-medium">Your Role</th>
                            <th className="px-4 py-3 font-medium">External AI</th>
                            <th className="px-4 py-3 font-medium">Docs</th>
                            <th className="px-4 py-3 font-medium text-right">Actions</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-border">
                          {cases.map((c) => (
                            <tr key={c.id} className="hover:bg-muted/30">
                              <td className="px-4 py-3 font-mono font-semibold text-primary">
                                {c.case_number}
                              </td>
                              <td className="px-4 py-3">
                                <div className="font-medium text-foreground">{c.title}</div>
                                {c.description && (
                                  <div className="text-[11px] text-muted-foreground truncate max-w-md">
                                    {c.description}
                                  </div>
                                )}
                              </td>
                              <td className="px-4 py-3">
                                <Badge variant={c.classification === "privileged" ? "danger" : "neutral"}>
                                  {formatRoleLabel(c.classification)}
                                </Badge>
                              </td>
                              <td className="px-4 py-3">
                                <Badge variant={c.status === "open" ? "success" : "neutral"}>
                                  {formatRoleLabel(c.status)}
                                </Badge>
                              </td>
                              <td className="px-4 py-3">{formatRoleLabel(c.effective_role)}</td>
                              <td className="px-4 py-3">
                                <Badge variant={c.allow_external_ai ? "warning" : "success"}>
                                  {c.allow_external_ai ? "Allowed" : "Local Only"}
                                </Badge>
                              </td>
                              <td className="px-4 py-3 text-muted-foreground whitespace-nowrap">
                                {c.document_count}
                              </td>
                              <td className="px-4 py-3 text-right whitespace-nowrap">
                                <div className="inline-flex items-center gap-1.5">
                                  <Button
                                    variant="outline"
                                    size="sm"
                                    onClick={() => {
                                      setSelectedCaseId(c.id);
                                      setActiveNav("evidence");
                                    }}
                                  >
                                    <FolderOpen className="h-3.5 w-3.5" />
                                    Evidence
                                  </Button>
                                  <Button
                                    variant="outline"
                                    size="sm"
                                    onClick={() => void openManageCase(c)}
                                  >
                                    <Settings2 className="h-3.5 w-3.5" />
                                    Manage
                                  </Button>
                                </div>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </CardContent>
              </Card>

              {managingCase && (
                <Card className="border-primary/30">
                  <CardHeader className="flex flex-row items-start justify-between space-y-0">
                    <div>
                      <CardTitle>
                        Manage Case — {managingCase.case_number}
                      </CardTitle>
                      <CardDescription>
                        Update case metadata, status, AI policy, and assigned case members.
                      </CardDescription>
                    </div>
                    <Button variant="ghost" size="sm" onClick={() => setManagingCase(null)}>
                      Close
                    </Button>
                  </CardHeader>
                  <CardContent className="grid lg:grid-cols-2 gap-6">
                    <form onSubmit={handleSaveCase} className="space-y-3">
                      <div className="text-xs font-semibold">Case Settings</div>
                      <div>
                        <label className="block text-xs font-medium mb-1">Title</label>
                        <Input
                          required
                          value={editCaseTitle}
                          onChange={(e) => setEditCaseTitle(e.target.value)}
                          disabled={!["owner", "admin", "lead_investigator"].includes(managingCase.effective_role)}
                        />
                      </div>
                      <div className="grid grid-cols-2 gap-3">
                        <div>
                          <label className="block text-xs font-medium mb-1">Status</label>
                          <Select
                            value={editCaseStatus}
                            onChange={(e) => setEditCaseStatus(e.target.value as CaseStatus)}
                            disabled={!["owner", "admin", "lead_investigator"].includes(managingCase.effective_role)}
                          >
                            <option value="open">Open</option>
                            <option value="in_review">In Review</option>
                            <option value="closed">Closed</option>
                            <option value="archived">Archived</option>
                          </Select>
                        </div>
                        <div>
                          <label className="block text-xs font-medium mb-1">Classification</label>
                          <Select
                            value={editCaseClass}
                            onChange={(e) => setEditCaseClass(e.target.value as CaseClassification)}
                            disabled={!["owner", "admin", "lead_investigator"].includes(managingCase.effective_role)}
                          >
                            <option value="internal">Internal</option>
                            <option value="confidential">Confidential</option>
                            <option value="restricted">Restricted</option>
                            <option value="privileged">Privileged</option>
                          </Select>
                        </div>
                      </div>
                      <div>
                        <label className="block text-xs font-medium mb-1">Description</label>
                        <Textarea
                          rows={2}
                          value={editCaseDesc}
                          onChange={(e) => setEditCaseDesc(e.target.value)}
                          disabled={!["owner", "admin", "lead_investigator"].includes(managingCase.effective_role)}
                        />
                      </div>
                      <label className="flex items-center gap-2 text-xs text-muted-foreground">
                        <input
                          type="checkbox"
                          checked={editCaseExternalAi}
                          onChange={(e) => setEditCaseExternalAi(e.target.checked)}
                          disabled={!["owner", "admin", "lead_investigator"].includes(managingCase.effective_role)}
                        />
                        Permit external AI processing (still gated by org DPA approval)
                      </label>
                      {["owner", "admin", "lead_investigator"].includes(managingCase.effective_role) && (
                        <Button type="submit" size="sm" disabled={savingCase}>
                          {savingCase && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                          Save Case Settings
                        </Button>
                      )}
                    </form>

                    <div className="space-y-3">
                      <div className="text-xs font-semibold">Case Team ({caseMembers.length})</div>
                      <div className="divide-y divide-border rounded-md border border-border">
                        {caseMembers.map((cm) => (
                          <div key={cm.membership_id} className="px-3 py-2 flex items-center justify-between gap-2 text-xs">
                            <div className="min-w-0">
                              <div className="font-medium truncate">{cm.full_name}</div>
                              <div className="text-[11px] text-muted-foreground truncate">{cm.email}</div>
                            </div>
                            <div className="flex items-center gap-2 shrink-0">
                              <Badge variant="info">{formatRoleLabel(cm.role)}</Badge>
                              {["owner", "admin", "lead_investigator"].includes(managingCase.effective_role) && (
                                <button
                                  type="button"
                                  onClick={() => void handleRemoveCaseMember(cm.user_id)}
                                  className="text-muted-foreground hover:text-rose-600"
                                  title="Remove from case"
                                >
                                  <Trash2 className="h-3.5 w-3.5" />
                                </button>
                              )}
                            </div>
                          </div>
                        ))}
                      </div>
                      {["owner", "admin", "lead_investigator"].includes(managingCase.effective_role) && (
                        <form onSubmit={handleAssignCaseMember} className="flex flex-wrap items-center gap-2 pt-1">
                          <Select
                            value={assignUserId}
                            onChange={(e) => setAssignUserId(e.target.value)}
                            className="flex-1 min-w-[160px] h-8 text-xs"
                          >
                            <option value="">Select org member...</option>
                            {members
                              .filter((m) => !caseMembers.some((cm) => cm.user_id === m.user_id))
                              .map((m) => (
                                <option key={m.user_id} value={m.user_id}>
                                  {m.full_name} ({m.email})
                                </option>
                              ))}
                          </Select>
                          <Select
                            value={assignCaseRole}
                            onChange={(e) => setAssignCaseRole(e.target.value as CaseRole)}
                            className="w-36 h-8 text-xs"
                          >
                            <option value="lead_investigator">Lead Investigator</option>
                            <option value="analyst">Analyst</option>
                            <option value="reviewer">Reviewer</option>
                            <option value="viewer">Viewer</option>
                          </Select>
                          <Button type="submit" size="sm" disabled={!assignUserId}>
                            Assign
                          </Button>
                        </form>
                      )}
                    </div>
                  </CardContent>
                </Card>
              )}
            </div>
          )}

          {/* EVIDENCE LIBRARY */}
          {activeNav === "evidence" && (
            <EvidenceLibrary
              cases={cases}
              selectedCaseId={selectedCaseId}
              onSelectCase={(id) => setSelectedCaseId(id)}
              onDocumentsChanged={() => void loadWorkspaceData()}
            />
          )}

          {/* TEAM & GOVERNANCE */}
          {activeNav === "team" && (
            <div className="space-y-5">
              {/* AI Data-Processing Governance Card */}
              <Card>
                <CardHeader>
                  <CardTitle>AI Data-Processing Governance</CardTitle>
                  <CardDescription>
                    Confidential evidence is never transmitted to an external AI model (Gemini API)
                    unless BOTH the server flag (<code>EXTERNAL_AI_ENABLED</code>) and this
                    organization approval are enabled, plus the target case allows external AI.
                  </CardDescription>
                </CardHeader>
                <CardContent className="flex flex-col md:flex-row md:items-end gap-4">
                  <div className="flex-1">
                    <label className="block text-xs font-medium mb-1">
                      DPA / Approval Reference ID
                    </label>
                    <Input
                      disabled={!isAdmin || savingGov}
                      placeholder="e.g. DPA-2026-042"
                      value={dpaRef}
                      onChange={(e) => setDpaRef(e.target.value)}
                    />
                  </div>
                  <div className="flex items-center gap-2">
                    <Badge
                      variant={organization.ai_data_processing_approved ? "warning" : "success"}
                    >
                      {organization.ai_data_processing_approved
                        ? "Approved for External AI"
                        : "Blocked (Local Only)"}
                    </Badge>
                    {isAdmin && (
                      <Button
                        size="sm"
                        variant={organization.ai_data_processing_approved ? "destructive" : "default"}
                        disabled={savingGov}
                        onClick={() =>
                          void handleToggleAiGovernance(!organization.ai_data_processing_approved)
                        }
                      >
                        {organization.ai_data_processing_approved
                          ? "Revoke Approval"
                          : "Approve DPA"}
                      </Button>
                    )}
                  </div>
                </CardContent>
              </Card>

              {/* Members Table & Add Member */}
              <div className="grid lg:grid-cols-3 gap-5">
                <Card className="lg:col-span-2">
                  <CardHeader>
                    <CardTitle>Organization Members</CardTitle>
                    <CardDescription>
                      Manage role-based access enforced on every FastAPI route.
                    </CardDescription>
                  </CardHeader>
                  <CardContent className="p-0">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-muted/60 text-muted-foreground border-y border-border">
                        <tr>
                          <th className="px-4 py-2.5 font-medium">Name</th>
                          <th className="px-4 py-2.5 font-medium">Email</th>
                          <th className="px-4 py-2.5 font-medium">Role</th>
                          <th className="px-4 py-2.5 font-medium">Added</th>
                          {isOwner && (
                            <th className="px-4 py-2.5 font-medium text-right">Actions</th>
                          )}
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border">
                        {members.map((m) => {
                          const isSelf = m.user_id === user.id;
                          const isLastOwner = m.role === "owner" && ownerCount <= 1;
                          const canDelete = isOwner && !isSelf && !isLastOwner;
                          return (
                            <tr key={m.membership_id}>
                              <td className="px-4 py-3">
                                <div className="font-medium flex items-center gap-1.5">
                                  {m.full_name}
                                  {isSelf && (
                                    <Badge variant="neutral" className="text-[10px]">You</Badge>
                                  )}
                                </div>
                                {m.must_change_password && (
                                  <Badge variant="warning" className="mt-1 text-[10px]">
                                    Password Reset Required
                                  </Badge>
                                )}
                              </td>
                              <td className="px-4 py-3 text-muted-foreground">{m.email}</td>
                              <td className="px-4 py-3">
                                {isAdmin ? (
                                  <Select
                                    value={m.role}
                                    className="h-8 text-xs w-40"
                                    onChange={(e) =>
                                      void handleRoleChange(
                                        m.membership_id,
                                        e.target.value as OrgRole
                                      )
                                    }
                                  >
                                    {ORG_ROLES.map((r) => (
                                      <option key={r} value={r}>
                                        {formatRoleLabel(r)}
                                      </option>
                                    ))}
                                  </Select>
                                ) : (
                                  <Badge variant="info">{formatRoleLabel(m.role)}</Badge>
                                )}
                              </td>
                              <td className="px-4 py-3 text-muted-foreground whitespace-nowrap">
                                {formatDate(m.created_at)}
                              </td>
                              {isOwner && (
                                <td className="px-4 py-3 text-right whitespace-nowrap">
                                  {canDelete ? (
                                    <Button
                                      variant="outline"
                                      size="sm"
                                      className="text-rose-600 hover:bg-rose-50 hover:text-rose-700 border-rose-200"
                                      title={`Remove ${m.full_name}`}
                                      onClick={() => setMemberPendingDelete(m)}
                                    >
                                      <Trash2 className="h-3.5 w-3.5" />
                                      Delete User
                                    </Button>
                                  ) : (
                                    <span className="text-[11px] text-muted-foreground">
                                      {isSelf ? "Current Owner" : "Protected"}
                                    </span>
                                  )}
                                </td>
                              )}
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </CardContent>
                </Card>

                <Card>
                  <CardHeader>
                    <CardTitle>Add Organization Member</CardTitle>
                    <CardDescription>
                      {isAdmin
                        ? "Provision a user and assign their least-privilege role."
                        : "Only Owners and Admins can provision new members."}
                    </CardDescription>
                  </CardHeader>
                  <CardContent>
                    {isAdmin ? (
                      <form onSubmit={handleAddMember} className="space-y-3">
                        <div>
                          <label className="block text-xs font-medium mb-1">Full Name</label>
                          <Input
                            required
                            placeholder="Alex Rivera"
                            value={memberName}
                            onChange={(e) => setMemberName(e.target.value)}
                          />
                        </div>
                        <div>
                          <label className="block text-xs font-medium mb-1">Email</label>
                          <Input
                            required
                            type="email"
                            placeholder="alex@organization.com"
                            value={memberEmail}
                            onChange={(e) => setMemberEmail(e.target.value)}
                          />
                        </div>
                        <div>
                          <label className="block text-xs font-medium mb-1">Temporary Password</label>
                          <Input
                            required
                            type="password"
                            minLength={8}
                            placeholder="Min 8 chars (must change on first login)"
                            value={memberPassword}
                            onChange={(e) => setMemberPassword(e.target.value)}
                          />
                          <p className="text-[10px] text-muted-foreground mt-1">
                            New users must replace this temporary password on first login (12+ chars,
                            mixed case, number, special char).
                          </p>
                        </div>
                        <div>
                          <label className="block text-xs font-medium mb-1">Organization Role</label>
                          <Select
                            value={memberRole}
                            onChange={(e) => setMemberRole(e.target.value as OrgRole)}
                          >
                            {ORG_ROLES.filter((r) => userRole === "owner" || r !== "owner").map(
                              (r) => (
                                <option key={r} value={r}>
                                  {formatRoleLabel(r)}
                                </option>
                              )
                            )}
                          </Select>
                        </div>
                        <Button type="submit" size="sm" className="w-full" disabled={addingMember}>
                          {addingMember && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                          Add Member
                        </Button>
                      </form>
                    ) : (
                      <p className="text-xs text-muted-foreground">
                        Contact your organization owner to invite additional team members.
                      </p>
                    )}
                  </CardContent>
                </Card>
              </div>

              {isAdmin && (
                <Card>
                  <CardHeader>
                    <CardTitle className="flex items-center gap-2">
                      <Activity className="h-4 w-4 text-primary" />
                      Audit Event History ({auditEvents.length})
                    </CardTitle>
                    <CardDescription>
                      Append-only security, access-denial, custody, governance, and report export log.
                    </CardDescription>
                  </CardHeader>
                  <CardContent className="p-0">
                    {auditEvents.length === 0 ? (
                      <p className="p-6 text-xs text-muted-foreground">No audit events recorded yet.</p>
                    ) : (
                      <div className="overflow-x-auto max-h-96">
                        <table className="w-full text-left text-xs">
                          <thead className="bg-muted/60 text-muted-foreground border-y border-border">
                            <tr>
                              <th className="px-4 py-2 font-medium">Timestamp</th>
                              <th className="px-4 py-2 font-medium">Action</th>
                              <th className="px-4 py-2 font-medium">Resource</th>
                              <th className="px-4 py-2 font-medium">Outcome</th>
                              <th className="px-4 py-2 font-medium">IP</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-border">
                            {auditEvents.map((ev) => (
                              <tr key={ev.id}>
                                <td className="px-4 py-2 text-muted-foreground whitespace-nowrap">
                                  {formatDate(ev.created_at)}
                                </td>
                                <td className="px-4 py-2 font-mono font-medium">{ev.action}</td>
                                <td className="px-4 py-2 text-muted-foreground">
                                  {ev.resource_type}
                                </td>
                                <td className="px-4 py-2">
                                  <Badge
                                    variant={
                                      ev.outcome === "success"
                                        ? "success"
                                        : ev.outcome === "denied"
                                          ? "warning"
                                          : "danger"
                                    }
                                  >
                                    {ev.outcome}
                                  </Badge>
                                </td>
                                <td className="px-4 py-2 font-mono text-[11px] text-muted-foreground">
                                  {ev.ip_address ?? "—"}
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
          )}

          {/* FACT EXPLORER */}
          {activeNav === "facts" && (
            <FactExplorer
              cases={cases}
              selectedCaseId={selectedCaseId}
              onSelectCase={(id) => setSelectedCaseId(id)}
              orgExternalAiApproved={organization.ai_data_processing_approved}
              onAnalysisComplete={() => void loadWorkspaceData()}
            />
          )}

          {/* CONTRADICTION REVIEW */}
          {activeNav === "contradictions" && (
            <ContradictionReview
              cases={cases}
              selectedCaseId={selectedCaseId}
              onSelectCase={(id) => setSelectedCaseId(id)}
            />
          )}

          {/* AI ASSISTANT */}
          {activeNav === "assistant" && (
            <AIAssistant
              cases={cases}
              selectedCaseId={selectedCaseId}
              onSelectCase={(id) => setSelectedCaseId(id)}
              orgExternalAiApproved={organization.ai_data_processing_approved}
            />
          )}

          {/* INVESTIGATOR NOTES & ACTIVITY TIMELINE */}
          {activeNav === "timeline" && (
            <CaseTimeline
              cases={cases}
              selectedCaseId={selectedCaseId}
              onSelectCase={(id) => setSelectedCaseId(id)}
            />
          )}

          {/* REPORTS EXPORT */}
          {activeNav === "reports" && (
            <ReportsPanel
              cases={cases}
              selectedCaseId={selectedCaseId}
              onSelectCase={(id) => setSelectedCaseId(id)}
            />
          )}

          {/* MY ACCOUNT / SECURITY SETTINGS (ALL AUTHENTICATED USERS) */}
          {activeNav === "account" && (
            <AccountSecurityPanel
              user={user}
              organization={organization}
              userRole={userRole}
              onPasswordChanged={onPasswordChanged}
            />
          )}
        </main>
      </div>

      {/* Owner-Only Delete User Confirmation Dialog */}
      {memberPendingDelete && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4">
          <Card className="w-full max-w-md shadow-2xl border-rose-200">
            <CardHeader>
              <CardTitle className="text-base text-rose-700 flex items-center gap-2">
                <AlertTriangle className="h-4 w-4" />
                Confirm User Removal
              </CardTitle>
              <CardDescription>
                Remove this member&apos;s access to <strong>{organization.name}</strong>?
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4 text-xs">
              <div className="rounded-md border border-border bg-slate-50 p-3 space-y-1">
                <div>
                  <span className="text-muted-foreground">Name: </span>
                  <strong className="text-foreground">{memberPendingDelete.full_name}</strong>
                </div>
                <div>
                  <span className="text-muted-foreground">Email: </span>
                  <span className="font-mono text-foreground">{memberPendingDelete.email}</span>
                </div>
                <div>
                  <span className="text-muted-foreground">Role: </span>
                  <span>{formatRoleLabel(memberPendingDelete.role)}</span>
                </div>
              </div>
              <p className="text-muted-foreground leading-relaxed">
                Their organization membership, case assignments, and active sessions for this
                organization will be <strong>revoked immediately</strong>. All historical cases,
                evidence files, findings, and audit records created by this user will be preserved.
              </p>
              <div className="flex justify-end gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  disabled={deletingMember}
                  onClick={() => setMemberPendingDelete(null)}
                >
                  Cancel
                </Button>
                <Button
                  variant="destructive"
                  size="sm"
                  disabled={deletingMember}
                  onClick={() => void handleConfirmDeleteMember()}
                >
                  {deletingMember && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                  Remove Member
                </Button>
              </div>
            </CardContent>
          </Card>
        </div>
      )}
    </div>
  );
}
