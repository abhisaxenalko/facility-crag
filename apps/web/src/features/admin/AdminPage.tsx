import { Text, Title3 } from '@fluentui/react-components';
import { useTenant } from '@/tenancy/TenantContext';

export function AdminPage() {
  const { tenant, sites } = useTenant();
  return (
    <>
      <Title3 as="h1">Tenant administration</Title3>
      <Text block>
        {tenant.name} · plan: {tenant.plan} · external fallback: {tenant.externalFallbackEnabled ? 'on' : 'off'} · {sites.length} sites
      </Text>
      <Text block>User and role management, sites and CRAG settings arrive in Phase 1 and Phase 5.</Text>
    </>
  );
}
