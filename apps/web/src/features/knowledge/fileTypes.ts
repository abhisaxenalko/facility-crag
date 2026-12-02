/** File types the ingestion pipeline can parse (see docs/PLAN.md §5a). */
export const SUPPORTED_EXTENSIONS = [
  // documents
  'pdf', 'doc', 'docx', 'rtf', 'txt', 'md', 'html', 'htm',
  // spreadsheets
  'xls', 'xlsx', 'xlsm', 'csv',
  // presentations
  'ppt', 'pptx',
  // images (OCR + vision captioning)
  'png', 'jpg', 'jpeg', 'tif', 'tiff', 'bmp', 'heic', 'webp',
  // email / other
  'msg', 'eml', 'json', 'xml',
] as const;

export const MAX_FILE_BYTES = 500 * 1024 * 1024; // 500 MB per file

export const ACCEPT_ATTR = SUPPORTED_EXTENSIONS.map((e) => `.${e}`).join(',');

export function extensionOf(name: string): string {
  const i = name.lastIndexOf('.');
  return i === -1 ? '' : name.slice(i + 1).toLowerCase();
}

export function validateFile(file: File): string | null {
  if (!(SUPPORTED_EXTENSIONS as readonly string[]).includes(extensionOf(file.name))) return 'Unsupported file type';
  if (file.size === 0) return 'Empty file';
  if (file.size > MAX_FILE_BYTES) return 'File exceeds 500 MB';
  return null;
}

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  const units = ['KB', 'MB', 'GB', 'TB'];
  let v = n;
  let u = -1;
  do {
    v /= 1024;
    u++;
  } while (v >= 1024 && u < units.length - 1);
  return `${v.toFixed(v < 10 ? 1 : 0)} ${units[u]}`;
}
