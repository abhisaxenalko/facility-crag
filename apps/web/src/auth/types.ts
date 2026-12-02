export type AppRole = 'Technician' | 'Supervisor' | 'KnowledgeAdmin' | 'TenantAdmin';

export interface AuthUser {
  id: string;
  name: string;
  email: string;
  /** Entra tenant id (`tid`). Display only: the API resolves the tenant from the token. */
  entraTenantId: string;
  roles: AppRole[];
}

export interface AuthContextValue {
  user: AuthUser;
  getAccessToken: () => Promise<string>;
  signOut: () => Promise<void>;
}
