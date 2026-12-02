import { createContext, useContext } from 'react';
import type { AppRole, AuthContextValue } from './types';

export const AuthContext = createContext<AuthContextValue | null>(null);

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside <AuthProvider>');
  return ctx;
}

export function useHasRole(...roles: AppRole[]): boolean {
  const { user } = useAuth();
  return roles.some((r) => user.roles.includes(r));
}
