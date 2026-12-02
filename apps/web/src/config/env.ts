type AuthMode = 'mock' | 'msal';
type ApiMode = 'mock' | 'http';

function pick<T extends string>(value: string | undefined, allowed: readonly T[], fallback: T): T {
  return allowed.includes(value as T) ? (value as T) : fallback;
}

export const env = {
  authMode: pick<AuthMode>(import.meta.env.VITE_AUTH_MODE, ['mock', 'msal'], 'mock'),
  apiMode: pick<ApiMode>(import.meta.env.VITE_API_MODE, ['mock', 'http'], 'mock'),
  entraClientId: import.meta.env.VITE_ENTRA_CLIENT_ID ?? '',
  entraAuthority:
    import.meta.env.VITE_ENTRA_AUTHORITY ?? 'https://login.microsoftonline.com/organizations',
  apiScope: import.meta.env.VITE_API_SCOPE ?? '',
  apiBaseUrl: import.meta.env.VITE_API_BASE_URL ?? '/api',
} as const;

if (env.authMode === 'msal' && !env.entraClientId) {
  throw new Error('VITE_ENTRA_CLIENT_ID is required when VITE_AUTH_MODE=msal');
}
