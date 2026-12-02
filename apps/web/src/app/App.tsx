import { FluentProvider, webLightTheme } from '@fluentui/react-components';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { RouterProvider } from 'react-router-dom';
import { AuthProvider } from '@/auth/AuthProvider';
import { ApiProvider } from '@/api/ApiContext';
import { TenantProvider } from '@/tenancy/TenantContext';
import { ErrorBoundary } from '@/components/ErrorBoundary';
import { router } from './router';

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false } },
});

export function App() {
  return (
    <FluentProvider theme={webLightTheme}>
      <ErrorBoundary>
        <AuthProvider>
          <QueryClientProvider client={queryClient}>
            <ApiProvider>
              <TenantProvider>
                <RouterProvider router={router} />
              </TenantProvider>
            </ApiProvider>
          </QueryClientProvider>
        </AuthProvider>
      </ErrorBoundary>
    </FluentProvider>
  );
}
