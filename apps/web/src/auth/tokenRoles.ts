import type { AppRole } from './types';

const KNOWN_ROLES: readonly AppRole[] = ['Technician', 'Supervisor', 'KnowledgeAdmin', 'TenantAdmin'];

/**
 * App roles from an API access token's `roles` claim.
 *
 * The roles are defined on the API app registration, so Entra puts them in the API's
 * access token, not in the SPA's ID token. This only decides what the UI shows: the
 * API validates the token and enforces the roles itself. Unknown roles are dropped.
 */
export function rolesFromAccessToken(token: string): AppRole[] {
  const payload = token.split('.')[1];
  if (!payload) return [];
  try {
    const base64 = payload.replace(/-/g, '+').replace(/_/g, '/');
    const padded = base64 + '='.repeat((4 - (base64.length % 4)) % 4);
    const json = new TextDecoder().decode(Uint8Array.from(atob(padded), (c) => c.charCodeAt(0)));
    const roles: unknown = (JSON.parse(json) as { roles?: unknown }).roles;
    if (!Array.isArray(roles)) return [];
    return KNOWN_ROLES.filter((r) => roles.includes(r));
  } catch {
    return [];
  }
}
