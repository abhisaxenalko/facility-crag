import { render, screen } from '@testing-library/react';
import { FluentProvider, webLightTheme } from '@fluentui/react-components';
import { ResolutionView } from './ResolutionView';
import { speechScript } from './speechScript';
import type { ResolutionAnswer } from '@/api/types';

const answer: ResolutionAnswer = {
  summary: 'Coil is iced',
  safetyWarnings: ['Lock out power'],
  requiresCertifiedTechnician: false,
  toolsAndParts: [],
  steps: Array.from({ length: 10 }, (_, i) => ({ order: i + 1, instruction: `Step text ${i + 1}`, citationIds: ['c1'] })),
  verification: [],
  escalateIf: ['Ice returns'],
  citations: [{ id: 'c1', title: 'NC-SP Guide', source: 'tenant_kb', page: 4, snippet: '...', pageImageUrl: 'https://example.test/p4.png' }],
  cragPath: 'internal',
  confidence: 0.8,
  standaloneQuestion: 'What if defrosting does not help? (follow-up to: AC iced)',
  observation: {
    equipmentType: 'hvac_split',
    make: 'Northwind',
    model: 'NC-SP24',
    errorCodes: ['E4'],
    visibleIssues: ['ice on the evaporator coil'],
    description: 'Indoor unit with frost.',
  },
};

const wrap = (ui: React.ReactNode) => render(<FluentProvider theme={webLightTheme}>{ui}</FluentProvider>);

it('shows what was seen in the photo, the condensed question and the source page', () => {
  wrap(<ResolutionView answer={answer} />);
  expect(screen.getByText('From your photo')).toBeInTheDocument();
  expect(screen.getByText('Nameplate: Northwind NC-SP24')).toBeInTheDocument();
  expect(screen.getByText(/Understood as: What if defrosting/)).toBeInTheDocument();
  expect(screen.getByAltText('Page 4 of NC-SP Guide')).toHaveAttribute('src', 'https://example.test/p4.png');
});

it('labels generated illustrations as AI-generated', () => {
  wrap(<ResolutionView answer={answer} illustration={{ url: 'data:image/png;base64,x', caption: 'Orientation only', generated: true }} />);
  expect(screen.getByText('AI-generated, illustrative only')).toBeInTheDocument();
  expect(screen.getByText('Orientation only')).toBeInTheDocument();
});

it('speaks safety first and caps the steps read aloud', () => {
  const script = speechScript(answer);
  expect(script.startsWith('Safety first. Lock out power.')).toBe(true);
  expect(script).toContain('Step 8.');
  expect(script).not.toContain('Step 9.');
  expect(script).toContain('2 more steps on screen');
});
