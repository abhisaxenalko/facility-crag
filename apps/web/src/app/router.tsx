import { createBrowserRouter } from 'react-router-dom';
import { RequireRole } from '@/auth/RequireRole';
import { AppLayout } from './AppLayout';
import { TroubleshootPage } from '@/features/troubleshoot/TroubleshootPage';
import { HistoryPage } from '@/features/history/HistoryPage';
import { KnowledgePage } from '@/features/knowledge/KnowledgePage';
import { AdminPage } from '@/features/admin/AdminPage';

export const router = createBrowserRouter([
  {
    path: '/',
    element: <AppLayout />,
    children: [
      { index: true, element: <TroubleshootPage /> },
      { path: 'history', element: <HistoryPage /> },
      { path: 'knowledge', element: <RequireRole roles={['KnowledgeAdmin', 'TenantAdmin']}><KnowledgePage /></RequireRole> },
      { path: 'admin', element: <RequireRole roles={['TenantAdmin']}><AdminPage /></RequireRole> },
    ],
  },
]);
