import { type DragEvent, useRef, useState } from 'react';
import {
  Badge,
  Button,
  Card,
  Dropdown,
  Field,
  Input,
  Option,
  ProgressBar,
  Table,
  TableBody,
  TableCell,
  TableHeader,
  TableHeaderCell,
  TableRow,
  Text,
  Title3,
  makeStyles,
  mergeClasses,
  shorthands,
  tokens,
} from '@fluentui/react-components';
import { ArrowClockwiseRegular, DocumentArrowUpRegular, FolderArrowUpRegular, SearchRegular } from '@fluentui/react-icons';
import { useQuery } from '@tanstack/react-query';
import { useApi } from '@/api/ApiContext';
import type { AssetType, IngestionStatus } from '@/api/types';
import { useTenant } from '@/tenancy/TenantContext';
import { ACCEPT_ATTR, formatBytes } from './fileTypes';
import { useUploadQueue } from './useUploadQueue';

const assetOptions: AssetType[] = ['hvac_split', 'hvac_vrf', 'chiller', 'ahu', 'boiler', 'electrical', 'plumbing', 'lift', 'other'];
const MAX_VISIBLE_ROWS = 50;

const statusColor: Record<IngestionStatus, 'success' | 'warning' | 'danger' | 'informative'> = {
  uploading: 'informative',
  queued: 'informative',
  parsing: 'warning',
  indexing: 'warning',
  ready: 'success',
  failed: 'danger',
};

const useStyles = makeStyles({
  root: { display: 'flex', flexDirection: 'column', gap: tokens.spacingVerticalL, maxWidth: '1200px', margin: '0 auto' },
  drop: {
    border: `2px dashed ${tokens.colorNeutralStroke1}`,
    borderRadius: tokens.borderRadiusLarge,
    padding: tokens.spacingVerticalXXL,
    textAlign: 'center',
    display: 'flex',
    flexDirection: 'column',
    alignItems: 'center',
    gap: tokens.spacingVerticalS,
  },
  dropActive: { ...shorthands.borderColor(tokens.colorBrandStroke1), backgroundColor: tokens.colorBrandBackground2 },
  row: { display: 'flex', flexWrap: 'wrap', gap: tokens.spacingHorizontalS, alignItems: 'center' },
  grid: { display: 'grid', gap: tokens.spacingHorizontalM, gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))' },
  muted: { color: tokens.colorNeutralForeground3 },
  hidden: { display: 'none' },
});

export function KnowledgePage() {
  const s = useStyles();
  const api = useApi();
  const { sites } = useTenant();
  const queue = useUploadQueue();
  const [assetTypes, setAssetTypes] = useState<AssetType[]>([]);
  const [siteIds, setSiteIds] = useState<string[]>([]);
  const [dragging, setDragging] = useState(false);
  const [search, setSearch] = useState('');
  const fileInput = useRef<HTMLInputElement>(null);
  const folderInput = useRef<HTMLInputElement>(null);

  const docs = useQuery({
    queryKey: ['knowledge-docs', search],
    queryFn: () => api.listDocuments({ search }),
    refetchInterval: 3000, // ingestion status polling; replace with SignalR / Web PubSub push later
  });

  const add = (files: FileList | File[] | null) => {
    if (files && files.length) queue.addFiles(Array.from(files), { assetTypes, siteIds });
  };

  const onDrop = async (e: DragEvent) => {
    e.preventDefault();
    setDragging(false);
    add(await filesFromDrop(e.dataTransfer));
  };

  const st = queue.stats;
  const active = queue.items.filter((i) => i.status === 'uploading' || i.status === 'failed' || i.status === 'rejected').slice(0, MAX_VISIBLE_ROWS);

  return (
    <div className={s.root}>
      <Title3 as="h1">Knowledge base</Title3>

      <Card>
        <div className={s.grid}>
          <Field label="Tag asset types (applied to this upload)">
            <Dropdown multiselect placeholder="Any" selectedOptions={assetTypes} onOptionSelect={(_, d) => setAssetTypes(d.selectedOptions as AssetType[])}>
              {assetOptions.map((a) => <Option key={a} value={a}>{a}</Option>)}
            </Dropdown>
          </Field>
          <Field label="Restrict to sites">
            <Dropdown multiselect placeholder="All sites" selectedOptions={siteIds} onOptionSelect={(_, d) => setSiteIds(d.selectedOptions)}>
              {sites.map((site) => <Option key={site.id} value={site.id}>{site.name}</Option>)}
            </Dropdown>
          </Field>
        </div>

        <div
          className={mergeClasses(s.drop, dragging && s.dropActive)}
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={onDrop}
        >
          <DocumentArrowUpRegular fontSize={40} />
          <Text weight="semibold">Drag files or whole folders here</Text>
          <Text size={200} className={s.muted}>
            PDF, Word, Excel, PowerPoint, images (PNG/JPG/TIFF/HEIC), CSV, text, email. Up to 500 MB per file, with no limit on file count.
          </Text>
          <div className={s.row}>
            <Button icon={<DocumentArrowUpRegular />} onClick={() => fileInput.current?.click()}>Select files</Button>
            <Button icon={<FolderArrowUpRegular />} onClick={() => folderInput.current?.click()}>Select folder</Button>
          </div>
          <input ref={fileInput} className={s.hidden} type="file" multiple accept={ACCEPT_ATTR} onChange={(e) => { add(e.target.files); e.target.value = ''; }} />
          <input
            ref={folderInput}
            className={s.hidden}
            type="file"
            multiple
            {...{ webkitdirectory: '', directory: '' }}
            onChange={(e) => { add(e.target.files); e.target.value = ''; }}
          />
        </div>
      </Card>

      {st.total > 0 && (
        <Card>
          <div className={s.row}>
            <Text weight="semibold">
              {st.done}/{st.total - st.rejected} uploaded · {formatBytes(st.totalBytes)}
            </Text>
            <Text size={200} className={s.muted}>
              {st.uploading} uploading · {st.pending} queued · {st.failed} failed · {st.rejected} rejected
            </Text>
          </div>
          <ProgressBar value={st.overallProgress} thickness="large" aria-label="Overall upload progress" />
          <div className={s.row}>
            <Button size="small" onClick={queue.cancelAll} disabled={st.pending + st.uploading === 0}>Cancel remaining</Button>
            <Button size="small" icon={<ArrowClockwiseRegular />} onClick={queue.retryFailed} disabled={st.failed + st.cancelled === 0}>Retry failed</Button>
            <Button size="small" onClick={queue.clearFinished}>Clear finished</Button>
          </div>
          {active.length > 0 && (
            <Table size="small" aria-label="Active uploads">
              <TableBody>
                {active.map((i) => (
                  <TableRow key={i.id}>
                    <TableCell>{i.path}</TableCell>
                    <TableCell>{formatBytes(i.file.size)}</TableCell>
                    <TableCell>
                      {i.status === 'uploading' ? <ProgressBar value={i.progress} /> : <Text size={200} style={{ color: tokens.colorPaletteRedForeground1 }}>{i.error}</Text>}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </Card>
      )}

      <Card>
        <div className={s.row}>
          <Text weight="semibold">Documents {docs.data?.totalCount !== undefined && `(${docs.data.totalCount})`}</Text>
          <Input contentBefore={<SearchRegular />} placeholder="Search by file name" value={search} onChange={(_, d) => setSearch(d.value)} />
        </div>
        <Table size="small" aria-label="Knowledge documents">
          <TableHeader>
            <TableRow>
              <TableHeaderCell>File</TableHeaderCell>
              <TableHeaderCell>Size</TableHeaderCell>
              <TableHeaderCell>Tags</TableHeaderCell>
              <TableHeaderCell>Status</TableHeaderCell>
              <TableHeaderCell>Uploaded</TableHeaderCell>
            </TableRow>
          </TableHeader>
          <TableBody>
            {docs.data?.items.map((d) => (
              <TableRow key={d.id}>
                <TableCell>{d.fileName}</TableCell>
                <TableCell>{formatBytes(d.sizeBytes)}</TableCell>
                <TableCell>{d.assetTypes.join(', ') || 'none'}</TableCell>
                <TableCell>
                  <Badge appearance="tint" color={statusColor[d.status]} title={d.error}>{d.status}{d.chunkCount ? ` · ${d.chunkCount} chunks` : ''}</Badge>
                </TableCell>
                <TableCell>{new Date(d.uploadedAt).toLocaleString()}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Card>
    </div>
  );
}

/** Collects files from a drop, including files inside dropped folders (recursively). */
async function filesFromDrop(dt: DataTransfer): Promise<File[]> {
  const entries = Array.from(dt.items)
    .map((i) => i.webkitGetAsEntry?.())
    .filter((e): e is FileSystemEntry => !!e);
  if (entries.length === 0) return Array.from(dt.files);

  const out: File[] = [];
  const walk = async (entry: FileSystemEntry): Promise<void> => {
    if (entry.isFile) {
      out.push(await new Promise<File>((res, rej) => (entry as FileSystemFileEntry).file(res, rej)));
    } else if (entry.isDirectory) {
      const reader = (entry as FileSystemDirectoryEntry).createReader();
      // readEntries returns results in pages, so keep reading until it returns an empty page.
      let page: FileSystemEntry[];
      do {
        page = await new Promise<FileSystemEntry[]>((res, rej) => reader.readEntries(res, rej));
        for (const child of page) await walk(child);
      } while (page.length > 0);
    }
  };
  for (const e of entries) await walk(e);
  return out;
}
