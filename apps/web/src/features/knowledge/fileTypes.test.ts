import { formatBytes, validateFile } from './fileTypes';

const file = (name: string, size: number) => new File([new Uint8Array(size)], name);

describe('validateFile', () => {
  it.each(['manual.pdf', 'pm.xlsx', 'deck.pptx', 'nameplate.JPG', 'notes.docx', 'scan.tiff'])('accepts %s', (n) => {
    expect(validateFile(file(n, 10))).toBeNull();
  });
  it('rejects unsupported and empty files', () => {
    expect(validateFile(file('setup.exe', 10))).toMatch(/Unsupported/);
    expect(validateFile(file('empty.pdf', 0))).toMatch(/Empty/);
  });
  it('formats sizes', () => {
    expect(formatBytes(512)).toBe('512 B');
    expect(formatBytes(1536)).toBe('1.5 KB');
  });
});
