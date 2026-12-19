"use client";

import * as React from "react";
import { KeyRound, UserCheck, AlertCircle, CheckCircle2, Loader2, Shield } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import type { AuthResponse, OrganizationSummary, UserProfile } from "@/lib/types";
import { formatDate, formatRoleLabel } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { evaluatePasswordRules } from "@/components/change-password-screen";

interface AccountSecurityPanelProps {
  user: UserProfile;
  organization: OrganizationSummary;
  userRole: string;
  onPasswordChanged: (auth: AuthResponse) => void;
}

export function AccountSecurityPanel({
  user,
  organization,
  userRole,
  onPasswordChanged,
}: AccountSecurityPanelProps) {
  const [currentPassword, setCurrentPassword] = React.useState("");
  const [newPassword, setNewPassword] = React.useState("");
  const [confirmPassword, setConfirmPassword] = React.useState("");
  const [saving, setSaving] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [notice, setNotice] = React.useState<string | null>(null);

  const rules = evaluatePasswordRules(newPassword, currentPassword, confirmPassword);
  const allValid = rules.every((r) => r.met) && currentPassword.length > 0;

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setNotice(null);
    if (newPassword !== confirmPassword) {
      setError("New password and confirmation do not match.");
      return;
    }
    if (newPassword === currentPassword) {
      setError("New password must be different from your current password.");
      return;
    }
    setSaving(true);
    try {
      const auth = await api.changePassword({
        current_password: currentPassword,
        new_password: newPassword,
        confirm_password: confirmPassword,
      });
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
      setNotice(
        "Your password has been updated. All previously issued sessions have been invalidated."
      );
      onPasswordChanged(auth);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update password.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="space-y-5">
      <div>
        <h2 className="text-base font-semibold">My Account &amp; Security Settings</h2>
        <p className="text-xs text-muted-foreground">
          Review your account profile and securely update your own password at any time.
        </p>
      </div>

      <div className="grid lg:grid-cols-2 gap-5 items-start">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <UserCheck className="h-4 w-4 text-primary" />
              Account Information
            </CardTitle>
            <CardDescription>Identity verified by backend authentication.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 text-xs">
            <div className="flex items-center justify-between border-b border-border pb-2">
              <span className="text-muted-foreground">Full Name</span>
              <span className="font-medium text-foreground">{user.full_name}</span>
            </div>
            <div className="flex items-center justify-between border-b border-border pb-2">
              <span className="text-muted-foreground">Email</span>
              <span className="font-mono text-foreground">{user.email}</span>
            </div>
            <div className="flex items-center justify-between border-b border-border pb-2">
              <span className="text-muted-foreground">Organization</span>
              <span className="font-medium text-foreground">{organization.name}</span>
            </div>
            <div className="flex items-center justify-between border-b border-border pb-2">
              <span className="text-muted-foreground">Organization Role</span>
              <Badge variant="info">{formatRoleLabel(userRole)}</Badge>
            </div>
            <div className="flex items-center justify-between border-b border-border pb-2">
              <span className="text-muted-foreground">Account Status</span>
              <Badge variant={user.is_active ? "success" : "danger"}>
                {user.is_active ? "Active" : "Inactive"}
              </Badge>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-muted-foreground">Password Last Changed</span>
              <span className="text-foreground">
                {user.password_changed_at ? formatDate(user.password_changed_at) : "Never updated"}
              </span>
            </div>
            <div className="mt-3 rounded-md bg-slate-50 border border-border p-3 text-[11px] text-muted-foreground flex items-start gap-2">
              <Shield className="h-4 w-4 text-primary shrink-0 mt-0.5" />
              <span>
                You can only update your own account password here. Changing your password
                immediately invalidates older active sessions and records an audit event without
                storing or logging passwords.
              </span>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <KeyRound className="h-4 w-4 text-primary" />
              Change Password
            </CardTitle>
            <CardDescription>
              Verify your current password and choose a strong replacement (12+ characters).
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={handleSubmit} className="space-y-3.5">
              <div>
                <label className="block text-xs font-medium mb-1">Current Password</label>
                <Input
                  required
                  type="password"
                  autoComplete="current-password"
                  placeholder="Enter current password"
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
              {notice && (
                <div className="flex items-start gap-2 rounded-md border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-700">
                  <CheckCircle2 className="h-4 w-4 shrink-0 mt-0.5" />
                  <span>{notice}</span>
                </div>
              )}

              <Button type="submit" size="sm" className="w-full" disabled={saving || !allValid}>
                {saving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                Update Password
              </Button>
            </form>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
