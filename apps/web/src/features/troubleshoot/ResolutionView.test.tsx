import { render, screen } from '@testing-library/react';
import { FluentProvider, webLightTheme } from '@fluentui/react-components';
import { ResolutionView } from './ResolutionView';
import type { ResolutionAnswer } from '@/api/types';

const answer: ResolutionAnswer = {
  summary: 'AC not cooling',
  safetyWarnings: ['Lock out power'],
  requiresCertifiedTechnician: true,
  toolsAndParts: ['Multimeter'],
  steps: [{ order: 1, instruction: 'Check filter', citationIds: ['c1'] }],
  verification: ['Split 8-12°C'],
  escalateIf: ['Compressor dead'],
  citations: [{ id: 'c1', title: 'SOP-114', source: 'tenant_kb', page: 3, snippet: '...' }],
  cragPath: 'internal',
  confidence: 0.9,
};

it('renders safety, steps, citations and the CRAG path', () => {
  render(<FluentProvider theme={webLightTheme}><ResolutionView answer={answer} /></FluentProvider>);
  expect(screen.getByText('Lock out power')).toBeInTheDocument();
  expect(screen.getByText(/requires a certified technician/)).toBeInTheDocument();
  expect(screen.getByText('Check filter')).toBeInTheDocument();
  expect(screen.getByText('[1] SOP-114, p.3')).toBeInTheDocument();
  expect(screen.getByText(/90% confidence/)).toBeInTheDocument();
});
