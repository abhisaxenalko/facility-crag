import { NavLink, Outlet } from 'react-router-dom';
import { Avatar, Button, Text, makeStyles, tokens } from '@fluentui/react-components';
import { BookRegular, HistoryRegular, SettingsRegular, SignOutRegular, WrenchRegular } from '@fluentui/react-icons';
import { useAuth, useHasRole } from '@/auth/AuthContext';
import { useTenant } from '@/tenancy/TenantContext';

const useStyles = makeStyles({
  shell: { minHeight: '100vh', display: 'flex', flexDirection: 'column', backgroundColor: tokens.colorNeutralBackground2 },
  header: {
    display: 'flex',
    alignItems: 'center',
    gap: tokens.spacingHorizontalL,
    padding: `${tokens.spacingVerticalS} ${tokens.spacingHorizontalL}`,
    backgroundColor: tokens.colorBrandBackground,
    color: tokens.colorNeutralForegroundOnBrand,
    flexWrap: 'wrap',
  },
  brand: { fontWeight: tokens.fontWeightSemibold, fontSize: tokens.fontSizeBase400 },
  nav: { display: 'flex', gap: tokens.spacingHorizontalXS, flex: 1, flexWrap: 'wrap' },
  link: {
    display: 'flex',
    alignItems: 'center',
    gap: tokens.spacingHorizontalXS,
    padding: `${tokens.spacingVerticalXS} ${tokens.spacingHorizontalS}`,
    borderRadius: tokens.borderRadiusMedium,
    color: tokens.colorNeutralForegroundOnBrand,
    textDecorationLine: 'none',
    ':hover': { backgroundColor: tokens.colorBrandBackgroundHover },
  },
  active: { backgroundColor: tokens.colorBrandBackgroundPressed },
  user: { display: 'flex', alignItems: 'center', gap: tokens.spacingHorizontalS },
  main: { flex: 1, padding: tokens.spacingHorizontalL },
});

export function AppLayout() {
  const s = useStyles();
  const { user, signOut } = useAuth();
  const { tenant } = useTenant();
  const isKbAdmin = useHasRole('KnowledgeAdmin', 'TenantAdmin');
  const isTenantAdmin = useHasRole('TenantAdmin');
  const cls = ({ isActive }: { isActive: boolean }) => (isActive ? `${s.link} ${s.active}` : s.link);

  return (
    <div className={s.shell}>
      <header className={s.header}>
        <span className={s.brand}>FacilityAssist</span>
        <nav className={s.nav} aria-label="Main">
          <NavLink to="/" end className={cls}><WrenchRegular /> Troubleshoot</NavLink>
          <NavLink to="/history" className={cls}><HistoryRegular /> History</NavLink>
          {isKbAdmin && <NavLink to="/knowledge" className={cls}><BookRegular /> Knowledge base</NavLink>}
          {isTenantAdmin && <NavLink to="/admin" className={cls}><SettingsRegular /> Admin</NavLink>}
        </nav>
        <div className={s.user}>
          <Text size={200}>{tenant.name}</Text>
          <Avatar name={user.name} size={28} color="colorful" />
          <Button appearance="transparent" icon={<SignOutRegular />} aria-label="Sign out" onClick={() => void signOut()} style={{ color: 'inherit' }} />
        </div>
      </header>
      <main className={s.main}>
        <Outlet />
      </main>
    </div>
  );
}
