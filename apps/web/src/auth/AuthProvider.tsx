import { type ReactNode, useEffect, useMemo, useState } from 'react';
import {
  EventType,
  InteractionRequiredAuthError,
  InteractionType,
  type AuthenticationResult,
  type PublicClientApplication,
} from '@azure/msal-browser';
import { MsalAuthenticationTemplate, MsalProvider, useMsal } from '@azure/msal-react';
import { Spinner } from '@fluentui/react-components';
import { env } from '@/config/env';
import { AuthContext } from './AuthContext';
import { apiScopes, createMsalInstance } from './msalConfig';
import { rolesFromAccessToken } from './tokenRoles';
import type { AppRole, AuthContextValue } from './types';

/** Local-dev identity. Never enabled in production builds (see the check below). */
function MockAuthProvider({ children }: { children: ReactNode }) {
  const value = useMemo<AuthContextValue>(
    () => ({
      user: {
        id: 'mock-user-1',
        name: 'Alex Technician',
        email: 'alex.tech@contoso.example',
        entraTenantId: '00000000-0000-0000-0000-00000000c0de',
        roles: ['Technician', 'KnowledgeAdmin', 'TenantAdmin'],
      },
      getAccessToken: async () => 'mock-token',
      signOut: async () => window.location.reload(),
    }),
    [],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

function MsalBridge({ children }: { children: ReactNode }) {
  const { instance, accounts } = useMsal();
  const account = instance.getActiveAccount() ?? accounts[0];
  // App roles are defined on the API registration, so they arrive in the API access token
  // (not the SPA's ID token). Read them from there, keyed by account so a switch re-reads.
  const [apiRoles, setApiRoles] = useState<{ accountId: string; roles: AppRole[] } | null>(null);

  useEffect(() => {
    if (!account) return;
    let cancelled = false;
    instance
      .acquireTokenSilent({ scopes: apiScopes, account })
      .then((res) => {
        if (!cancelled) setApiRoles({ accountId: account.homeAccountId, roles: rolesFromAccessToken(res.accessToken) });
      })
      .catch((e: unknown) => {
        if (e instanceof InteractionRequiredAuthError) {
          void instance.acquireTokenRedirect({ scopes: apiScopes, account });
        } else if (!cancelled) {
          setApiRoles({ accountId: account.homeAccountId, roles: [] });
        }
      });
    return () => {
      cancelled = true;
    };
  }, [instance, account]);

  const roles = apiRoles && account && apiRoles.accountId === account.homeAccountId ? apiRoles.roles : null;

  const value = useMemo<AuthContextValue | null>(() => {
    if (!account || !roles) return null;
    const claims = (account.idTokenClaims ?? {}) as { oid?: string; tid?: string };
    return {
      user: {
        id: claims.oid ?? account.localAccountId,
        name: account.name ?? account.username,
        email: account.username,
        entraTenantId: claims.tid ?? account.tenantId,
        roles,
      },
      getAccessToken: async () => {
        try {
          const res = await instance.acquireTokenSilent({ scopes: apiScopes, account });
          return res.accessToken;
        } catch (e) {
          if (e instanceof InteractionRequiredAuthError) {
            await instance.acquireTokenRedirect({ scopes: apiScopes, account });
          }
          throw e;
        }
      },
      signOut: () => instance.logoutRedirect({ account }),
    };
  }, [instance, account, roles]);

  if (!value) return <Spinner label="Signing in..." />;
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

function RealAuthProvider({ children }: { children: ReactNode }) {
  const [msal, setMsal] = useState<PublicClientApplication | null>(null);

  useEffect(() => {
    const instance = createMsalInstance();
    instance.initialize().then(() => {
      const first = instance.getAllAccounts()[0];
      if (!instance.getActiveAccount() && first) instance.setActiveAccount(first);
      instance.addEventCallback((event) => {
        if (event.eventType === EventType.LOGIN_SUCCESS && event.payload) {
          instance.setActiveAccount((event.payload as AuthenticationResult).account);
        }
      });
      setMsal(instance);
    });
  }, []);

  if (!msal) return <Spinner label="Loading..." />;
  return (
    <MsalProvider instance={msal}>
      <MsalAuthenticationTemplate
        interactionType={InteractionType.Redirect}
        authenticationRequest={{ scopes: apiScopes }}
        loadingComponent={() => <Spinner label="Redirecting to sign-in..." />}
      >
        <MsalBridge>{children}</MsalBridge>
      </MsalAuthenticationTemplate>
    </MsalProvider>
  );
}

export function AuthProvider({ children }: { children: ReactNode }) {
  if (env.authMode === 'mock') {
    if (import.meta.env.PROD) throw new Error('Mock auth must not be used in production builds');
    return <MockAuthProvider>{children}</MockAuthProvider>;
  }
  return <RealAuthProvider>{children}</RealAuthProvider>;
}
