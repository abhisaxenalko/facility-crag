import { createContext, type ReactNode, useContext } from 'react';
import { useQuery } from '@tanstack/react-query';
import { MessageBar, MessageBarBody, MessageBarTitle, Spinner } from '@fluentui/react-components';
import { useApi } from '@/api/ApiContext';
import { ApiError } from '@/api/client';
import type { MeResponse } from '@/api/types';

const TenantContext = createContext<MeResponse | null>(null);

/** Loads the tenant profile for the signed-in user. The API derives the tenant from the token's `tid`. */
export function TenantProvider({ children }: { children: ReactNode }) {
  const api = useApi();
  const { data, error, isPending } = useQuery({ queryKey: ['me'], queryFn: () => api.getMe(), staleTime: 5 * 60_000 });

  if (isPending) return <Spinner label="Loading your organisation..." style={{ marginTop: 80 }} />;
  if (error) {
    const notOnboarded = error instanceof ApiError && error.status === 403;
    return (
      <MessageBar intent="error" style={{ margin: 24 }}>
        <MessageBarBody>
          <MessageBarTitle>{notOnboarded ? 'Organisation not onboarded' : 'Could not load your organisation'}</MessageBarTitle>
          {notOnboarded ? 'Ask your administrator to complete FacilityAssist onboarding for your tenant.' : error.message}
        </MessageBarBody>
      </MessageBar>
    );
  }
  return <TenantContext.Provider value={data}>{children}</TenantContext.Provider>;
}

export function useTenant(): MeResponse {
  const ctx = useContext(TenantContext);
  if (!ctx) throw new Error('useTenant must be used inside <TenantProvider>');
  return ctx;
}
