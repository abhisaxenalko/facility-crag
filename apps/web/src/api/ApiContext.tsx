import { createContext, type ReactNode, useContext, useMemo } from 'react';
import { useAuth } from '@/auth/AuthContext';
import { type Api, createApi } from './client';

const ApiContext = createContext<Api | null>(null);

export function ApiProvider({ children }: { children: ReactNode }) {
  const { getAccessToken } = useAuth();
  const api = useMemo(() => createApi(getAccessToken), [getAccessToken]);
  return <ApiContext.Provider value={api}>{children}</ApiContext.Provider>;
}

export function useApi(): Api {
  const api = useContext(ApiContext);
  if (!api) throw new Error('useApi must be used inside <ApiProvider>');
  return api;
}
