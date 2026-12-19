"use client";

import * as React from "react";
import { ShieldCheck, Database, Lock, AlertCircle, Loader2, CheckCircle2 } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import type { AuthResponse, HealthResponse } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Textarea } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";

interface AuthScreenProps {
  health: HealthResponse | null;
  healthError: string | null;
  onAuthenticated: (auth: AuthResponse) => void;
}

export function AuthScreen({ health, healthError, onAuthenticated }: AuthScreenProps) {
  const [mode, setMode] = React.useState<"login" | "register">("login");
  const [loading, setLoading] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  const [email, setEmail] = React.useState("");
  const [password, setPassword] = React.useState("");
  const [fullName, setFullName] = React.useState("");
  const [orgName, setOrgName] = React.useState("");
  const [orgDescription, setOrgDescription] = React.useState("");

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const response =
        mode === "register"
          ? await api.register({
              organization_name: orgName,
              organization_description: orgDescription || undefined,
              full_name: fullName,
              email,
              password,
            })
          : await api.login({ email, password });
      onAuthenticated(response);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError("Unable to reach the EvidenceIQ API server. Confirm the backend is running.");
      }
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col lg:flex-row">
      {/* Left Enterprise Overview Panel */}
      <div className="lg:w-1/2 p-8 lg:p-14 flex flex-col justify-between bg-gradient-to-br from-slate-900 via-slate-950 to-blue-950 border-b lg:border-b-0 lg:border-r border-slate-800">
        <div>
          <div className="flex items-center gap-3 mb-10">
            <div className="h-10 w-10 rounded-lg bg-blue-600/20 border border-blue-500/40 flex items-center justify-center">
              <ShieldCheck className="h-5 w-5 text-blue-400" />
            </div>
            <div>
              <h1 className="text-xl font-semibold tracking-tight text-white">EvidenceIQ</h1>
              <p className="text-xs text-slate-400">Organizational Forensic Evidence Intelligence</p>
            </div>
          </div>

          <h2 className="text-3xl font-semibold tracking-tight text-white leading-tight max-w-md mb-4">
            Chain-of-custody analysis with verifiable, cited intelligence.
          </h2>
          <p className="text-sm text-slate-300 leading-relaxed max-w-lg mb-8">
            Every uploaded document is hashed with SHA-256 and stored immutably. Backend RBAC enforces
            organization and case-level isolation on every request, and AI findings require explicit
            data-processing approval before external models are ever invoked.
          </p>

          <div className="grid sm:grid-cols-2 gap-4 max-w-lg">
            <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-4">
              <Lock className="h-4 w-4 text-blue-400 mb-2" />
              <div className="text-xs font-semibold text-white mb-1">Zero-Trust Authorization</div>
              <p className="text-xs text-slate-400">
                Multi-tenant org and case memberships verified server-side with append-only audit logs.
              </p>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-4">
              <Database className="h-4 w-4 text-emerald-400 mb-2" />
              <div className="text-xs font-semibold text-white mb-1">PostgreSQL + pgvector</div>
              <p className="text-xs text-slate-400">
                Supabase-ready schema with RLS policies, immutability triggers, and local dev fallback.
              </p>
            </div>
          </div>
        </div>

        {/* Live Backend Health Status */}
        <div className="mt-10 pt-6 border-t border-slate-800 flex flex-wrap items-center gap-3 text-xs">
          {health ? (
            <>
              <Badge variant={health.status === "ok" ? "success" : "warning"}>
                <CheckCircle2 className="h-3 w-3" />
                API: {health.status.toUpperCase()}
              </Badge>
              <Badge variant={health.database.status === "ok" ? "success" : "danger"}>
                DB: {health.database.detail}
              </Badge>
              <Badge variant="neutral">Auth: {health.auth_mode}</Badge>
              <Badge variant={health.external_ai_enabled ? "warning" : "neutral"}>
                External AI: {health.external_ai_enabled ? "Enabled (Gated)" : "Disabled"}
              </Badge>
            </>
          ) : (
            <Badge variant="danger">
              <AlertCircle className="h-3 w-3" />
              {healthError ?? "Checking API health..."}
            </Badge>
          )}
        </div>
      </div>

      {/* Right Auth Form Panel */}
      <div className="lg:w-1/2 p-6 lg:p-14 flex items-center justify-center bg-background text-foreground">
        <Card className="w-full max-w-md shadow-lg">
          <CardHeader className="pb-4">
            <div className="grid grid-cols-2 rounded-md bg-muted p-1 mb-4">
              <button
                type="button"
                onClick={() => {
                  setMode("login");
                  setError(null);
                }}
                className={`rounded py-1.5 text-xs font-medium transition-colors ${
                  mode === "login" ? "bg-card text-foreground shadow-sm" : "text-muted-foreground"
                }`}
              >
                Sign In
              </button>
              <button
                type="button"
                onClick={() => {
                  setMode("register");
                  setError(null);
                }}
                className={`rounded py-1.5 text-xs font-medium transition-colors ${
                  mode === "register" ? "bg-card text-foreground shadow-sm" : "text-muted-foreground"
                }`}
              >
                Register Organization
              </button>
            </div>
            <CardTitle className="text-lg">
              {mode === "login" ? "Sign in to EvidenceIQ" : "Create your forensic workspace"}
            </CardTitle>
            <CardDescription>
              {mode === "login"
                ? "Authenticate with your organization credentials to access authorized cases."
                : "Registers a new isolated organization and assigns you the Owner role."}
            </CardDescription>
          </CardHeader>

          <CardContent>
            <form onSubmit={handleSubmit} className="space-y-3.5">
              {mode === "register" && (
                <>
                  <div>
                    <label className="block text-xs font-medium mb-1">Organization Name</label>
                    <Input
                      required
                      minLength={2}
                      placeholder="e.g. Sentinel Legal Forensics"
                      value={orgName}
                      onChange={(e) => setOrgName(e.target.value)}
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-medium mb-1">
                      Description <span className="text-muted-foreground">(optional)</span>
                    </label>
                    <Textarea
                      rows={2}
                      placeholder="Internal investigations, compliance audit, or litigation support unit"
                      value={orgDescription}
                      onChange={(e) => setOrgDescription(e.target.value)}
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-medium mb-1">Your Full Name</label>
                    <Input
                      required
                      minLength={2}
                      placeholder="Jordan Mercer"
                      value={fullName}
                      onChange={(e) => setFullName(e.target.value)}
                    />
                  </div>
                </>
              )}

              <div>
                <label className="block text-xs font-medium mb-1">Work Email</label>
                <Input
                  required
                  type="email"
                  autoComplete="email"
                  placeholder="investigator@organization.com"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                />
              </div>

              <div>
                <label className="block text-xs font-medium mb-1">Password</label>
                <Input
                  required
                  type="password"
                  minLength={mode === "register" ? 8 : 1}
                  autoComplete={mode === "register" ? "new-password" : "current-password"}
                  placeholder={mode === "register" ? "Minimum 8 characters" : "Enter password"}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                />
              </div>

              {error && (
                <div className="flex items-start gap-2 rounded-md border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700">
                  <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
                  <span>{error}</span>
                </div>
              )}

              <Button type="submit" className="w-full" disabled={loading}>
                {loading && <Loader2 className="h-4 w-4 animate-spin" />}
                {mode === "login" ? "Sign In" : "Register Organization & Enter Workspace"}
              </Button>
            </form>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
