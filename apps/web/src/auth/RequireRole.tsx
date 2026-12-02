import type { ReactNode } from 'react';
import { MessageBar, MessageBarBody } from '@fluentui/react-components';
import { useHasRole } from './AuthContext';
import type { AppRole } from './types';

export function RequireRole({ roles, children }: { roles: AppRole[]; children: ReactNode }) {
  const allowed = useHasRole(...roles);
  if (!allowed) {
    return (
      <MessageBar intent="warning">
        <MessageBarBody>You don't have access to this area. Required role: {roles.join(' or ')}.</MessageBarBody>
      </MessageBar>
    );
  }
  return <>{children}</>;
}
