"use client";

import * as React from "react";
import { Loader2 } from "lucide-react";
import { api, getStoredToken, setStoredToken } from "@/lib/api";
import type { AuthResponse, HealthResponse, OrganizationSummary, UserProfile } from "@/lib/types";
import { AuthScreen } from "@/components/auth-screen";
import { ChangePasswordScreen } from "@/components/change-password-screen";
import { WorkspaceShell } from "@/components/workspace-shell";

export default function HomePage() {
  const [bootstrapping, setBootstrapping] = React.useState(true);
  const [health, setHealth] = React.useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = React.useState<string | null>(null);
  const [user, setUser] = React.useState<UserProfile | null>(null);
  const [organization, setOrganization] = React.useState<OrganizationSummary | null>(null);
  const [initialNotice, setInitialNotice] = React.useState<string | null>(null);

  React.useEffect(() => {
    let active = true;
    async function bootstrap() {
      try {
        const h = await api.health();
        if (active) setHealth(h);
      } catch {
        if (active) setHealthError("API unreachable (check backend on port 8000)");
      }

      const token = getStoredToken();
      if (token) {
        try {
          const profile = await api.me(token);
          const primaryOrgId = profile.memberships[0]?.organization_id;
          if (primaryOrgId) {
            // If user still must change temporary password, backend blocks /organizations/{id};
            // construct minimal summary from /auth/me membership so ChangePasswordScreen renders cleanly.
            if (profile.must_change_password) {
              const m = profile.memberships[0];
              if (active) {
                setUser(profile);
                setOrganization({
                  id: m.organization_id,
                  name: m.organization_name,
                  slug: m.organization_slug,
                  description: null,
                  ai_data_processing_approved: m.ai_data_processing_approved,
                  ai_dpa_reference: null,
                  ai_approved_at: null,
                  created_at: profile.created_at,
                });
              }
            } else {
              const org = await api.getOrganization(primaryOrgId);
              if (active) {
                setUser(profile);
                setOrganization(org);
              }
            }
          }
        } catch {
          setStoredToken(null);
        }
      }
      if (active) setBootstrapping(false);
    }
    void bootstrap();
    return () => {
      active = false;
    };
  }, []);

  function handleAuthenticated(auth: AuthResponse) {
    setStoredToken(auth.access_token);
    setUser(auth.user);
    setOrganization(auth.active_organization);
    setInitialNotice(null);
  }

  function handlePasswordChanged(auth: AuthResponse, isMandatory: boolean) {
    setStoredToken(auth.access_token);
    setUser(auth.user);
    setOrganization(auth.active_organization);
    if (isMandatory) {
      setInitialNotice(
        "Password changed successfully. Your account is now active and ready to use."
      );
    }
  }

  async function handleLogout() {
    try {
      await api.logout();
    } catch {
      // ignore if token already expired
    }
    setStoredToken(null);
    setUser(null);
    setOrganization(null);
    setInitialNotice(null);
  }

  if (bootstrapping) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-background text-muted-foreground text-sm gap-2">
        <Loader2 className="h-4 w-4 animate-spin" />
        Initializing EvidenceIQ workspace...
      </div>
    );
  }

  if (!user || !organization) {
    return (
      <AuthScreen
        health={health}
        healthError={healthError}
        onAuthenticated={handleAuthenticated}
      />
    );
  }

  // Strictly block dashboard and all workspace modules until mandatory password change completes
  if (user.must_change_password) {
    return (
      <ChangePasswordScreen
        user={user}
        organization={organization}
        onPasswordChanged={(auth) => handlePasswordChanged(auth, true)}
        onLogout={() => void handleLogout()}
      />
    );
  }

  return (
    <WorkspaceShell
      user={user}
      organization={organization}
      health={health}
      initialNotice={initialNotice}
      onDismissInitialNotice={() => setInitialNotice(null)}
      onPasswordChanged={(auth) => handlePasswordChanged(auth, false)}
      onLogout={() => void handleLogout()}
      onOrganizationUpdated={(org) => setOrganization(org)}
    />
  );
}
