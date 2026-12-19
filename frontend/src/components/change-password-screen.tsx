"use client";

import * as React from "react";
import {
  ShieldCheck,
  KeyRound,
  AlertCircle,
  CheckCircle2,
  Loader2,
  LogOut,
  Lock,
} from "lucide-react";
import { api, ApiError } from "@/lib/api";
import type { AuthResponse, OrganizationSummary, UserProfile } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";

interface ChangePasswordScreenProps {
  user: UserProfile;
  organization: OrganizationSummary;
  onPasswordChanged: (auth: AuthResponse) => void;
  onLogout: () => void;
}

export function evaluatePasswordRules(newPassword: string, currentPassword: string, confirmPassword: string) {
  return [
    { label: "At least 12 characters", met: newPassword.length >= 12 },
    { label: "Uppercase letter (A–Z)", met: /[A-Z]/.test(newPassword) },
    { label: "Lowercase letter (a–z)", met: /[a-z]/.test(newPassword) },
    { label: "Number (0–9)", met: /\d/.test(newPassword) },
    { label: "Special character (!@#$…)", met: /[^A-Za-z0-9]/.test(newPassword) },
    {
      label: "Different from temporary password",
      met: Boolean(newPassword) && newPassword !== currentPassword,
    },
    {
      label: "Matches confirmation password",
      met: Boolean(newPassword) && newPassword === confirmPassword,
    },
  ];
}

export function ChangePasswordScreen({
  user,
  organization,
  onPasswordChanged,
  onLogout,
}: ChangePasswordScreenProps) {
  const [currentPassword, setCurrentPassword] = React.useState("");
  const [newPassword, setNewPassword] = React.useState("");
  const [confirmPassword, setConfirmPassword] = React.useState("");
  const [loading, setLoading] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  const rules = evaluatePasswordRules(newPassword, currentPassword, confirmPassword);
  const allValid = rules.every((r) => r.met) && currentPassword.length > 0;

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (newPassword !== confirmPassword) {
      setError("New password and confirmation do not match.");
      return;
    }
    if (newPassword === currentPassword) {
      setError("New password must be different from your temporary password.");
      return;
    }
    setLoading(true);
    try {
      const auth = await api.changePassword({
        current_password: currentPassword,
        new_password: newPassword,
        confirm_password: confirmPassword,
      });
      onPasswordChanged(auth);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update password.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="min-h-screen bg-slate-950 flex items-center justify-center p-6">
      <div className="w-full max-w-md space-y-5">
        <div className="flex items-center justify-center gap-3 text-white">
          <div className="h-10 w-10 rounded-lg bg-blue-600/20 border border-blue-500/40 flex items-center justify-center">
            <ShieldCheck className="h-5 w-5 text-blue-400" />
          </div>
          <div>
            <div className="text-lg font-semibold tracking-tight">EvidenceIQ</div>
            <div className="text-xs text-slate-400">{organization.name}</div>
          </div>
        </div>

        <Card className="shadow-xl">
          <CardHeader className="pb-4">
            <div className="flex items-center gap-2 text-amber-700 bg-amber-50 border border-amber-200 rounded-md px-3 py-2 text-xs mb-3">
              <Lock className="h-4 w-4 shrink-0" />
              <span>
                <strong>Mandatory Password Change:</strong> Your temporary password can only be used
                for first login. Workspace access is locked until you set a permanent password.
              </span>
            </div>
            <CardTitle className="text-lg flex items-center gap-2">
              <KeyRound className="h-4 w-4 text-primary" />
              Change Your Password
            </CardTitle>
            <CardDescription>
              Signed in as <strong>{user.full_name}</strong> ({user.email})
            </CardDescription>
          </CardHeader>

          <CardContent>
            <form onSubmit={handleSubmit} className="space-y-3.5">
              <div>
                <label className="block text-xs font-medium mb-1">Current Temporary Password</label>
                <Input
                  required
                  type="password"
                  autoComplete="current-password"
                  placeholder="Enter temporary password"
                  value={currentPassword}
                  onChange={(e) => setCurrentPassword(e.target.value)}
                />
              </div>

              <div>
                <label className="block text-xs font-medium mb-1">New Password</label>
                <Input
                  required
                  type="password"
                  minLength={12}
                  autoComplete="new-password"
                  placeholder="Minimum 12 characters"
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                />
              </div>

              <div>
                <label className="block text-xs font-medium mb-1">Confirm New Password</label>
                <Input
                  required
                  type="password"
                  minLength={12}
                  autoComplete="new-password"
                  placeholder="Re-enter new password"
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                />
              </div>

              <div className="rounded-md border border-border bg-slate-50 p-3 space-y-1">
                <div className="text-[11px] font-semibold text-foreground mb-1">
                  Password Requirements
                </div>
                {rules.map((rule) => (
                  <div
                    key={rule.label}
                    className={`flex items-center gap-1.5 text-[11px] ${
                      rule.met ? "text-emerald-700" : "text-muted-foreground"
                    }`}
                  >
                    <CheckCircle2
                      className={`h-3 w-3 shrink-0 ${
                        rule.met ? "text-emerald-600" : "text-slate-300"
                      }`}
                    />
                    <span>{rule.label}</span>
                  </div>
                ))}
              </div>

              {error && (
                <div className="flex items-start gap-2 rounded-md border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700">
                  <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
                  <span>{error}</span>
                </div>
              )}

              <Button type="submit" className="w-full" disabled={loading || !allValid}>
                {loading && <Loader2 className="h-4 w-4 animate-spin" />}
                Set New Password &amp; Enter Workspace
              </Button>

              <Button
                variant="outline"
                size="sm"
                className="w-full"
                onClick={onLogout}
              >
                <LogOut className="h-3.5 w-3.5" />
                Sign Out
              </Button>
            </form>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
