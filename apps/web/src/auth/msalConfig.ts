import { type Configuration, LogLevel, PublicClientApplication } from '@azure/msal-browser';
import { env } from '@/config/env';

export const msalConfig: Configuration = {
  auth: {
    clientId: env.entraClientId,
    // Multi-tenant: "organizations" accepts any Entra work/school tenant.
    // The API decides whether that tenant is onboarded.
    authority: env.entraAuthority,
    redirectUri: window.location.origin,
    postLogoutRedirectUri: window.location.origin,
  },
  cache: { cacheLocation: 'sessionStorage' },
  system: {
    loggerOptions: {
      logLevel: LogLevel.Warning,
      piiLoggingEnabled: false,
      loggerCallback: (level, message) => {
        if (level === LogLevel.Error) console.error(message);
      },
    },
  },
};

export const apiScopes = env.apiScope ? [env.apiScope] : [];

export function createMsalInstance() {
  return new PublicClientApplication(msalConfig);
}
