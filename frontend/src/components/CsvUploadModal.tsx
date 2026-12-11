import {
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
  type ChangeEvent,
  type DragEvent,
} from 'react';
import { ApiError, postForm } from '../api/client';
import { formatUploadLimit, type ServerInfo } from '../api/serverInfo';
import type { components } from '../api/types';
import { DemoUploadNotice } from './DemoUploadNotice';

type DatasetUploadResponse = components['schemas']['DatasetUploadResponse'];

export interface CsvUploadModalProps {
  open: boolean;
  onClose: () => void;
  onSuccess: (response: DatasetUploadResponse, fileName: string) => void;
  server: ServerInfo;
}

interface UploadErrorState {
  code: string;
  message: string;
}

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function validateCsvFile(file: File, maxBytes: number): UploadErrorState | null {
  const lower = file.name.trim().toLowerCase();
  if (!lower.endsWith('.csv')) {
    return {
      code: 'upload_invalid',
      message: `Unsupported file "${file.name}". Only .csv files are accepted.`,
    };
  }
  if (file.size === 0) {
    return {
      code: 'upload_invalid',
      message: `File "${file.name}" is empty (0 bytes). Provide a UTF-8 CSV with a header row.`,
    };
  }
  if (file.size > maxBytes) {
    return {
      code: 'upload_invalid',
      message: `File "${file.name}" (${formatFileSize(file.size)}) exceeds the ${formatUploadLimit(maxBytes)} limit.`,
    };
  }
  return null;
}

function isAbortError(err: unknown): boolean {
  return err instanceof DOMException && err.name === 'AbortError';
}

/** The API sends `upload_invalid` with a message; a proxy or a dead server does not. */
function toUploadError(err: unknown, maxBytes: number): UploadErrorState {
  if (err instanceof ApiError) {
    if (err.code === 'upload_invalid') return { code: err.code, message: err.message };
    if (err.status === 413) {
      const message = `The server rejected the file as too large (${formatUploadLimit(maxBytes)} limit).`;
      return { code: 'upload_invalid', message };
    }
    return {
      code: err.code,
      message: err.message || `The upload failed with HTTP ${err.status}.`,
    };
  }
  if (err instanceof TypeError) {
    return {
      code: 'network_error',
      message: 'Could not reach the StatLens API. Check that it is running, then try again.',
    };
  }
  return {
    code: 'upload_failed',
    message: err instanceof Error ? err.message : 'Unexpected error while uploading the CSV.',
  };
}

/** Native modal dialog; the form inside mounts per opening, so no state carries over. */
export function CsvUploadModal({ open, onClose, onSuccess, server }: CsvUploadModalProps) {
  const titleId = useId();
  const descId = useId();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const busyRef = useRef(false);
  const setBusy = useCallback((busy: boolean) => {
    busyRef.current = busy;
  }, []);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog || !open) return;
    if (!dialog.open) dialog.showModal();
    // Closing a modal dialog returns focus to the control that opened it.
    return () => {
      if (dialog.open) dialog.close();
    };
  }, [open]);

  // A file dropped beside the drop zone must not make the browser navigate to it.
  const ignoreDrop = (event: DragEvent<HTMLDialogElement>) => event.preventDefault();

  return (
    <dialog
      ref={dialogRef}
      data-testid="csv-upload-modal"
      aria-labelledby={titleId}
      aria-describedby={descId}
      onCancel={(event) => {
        // Dismissing the OS file picker fires a `cancel` that bubbles up from the input.
        if (event.target !== event.currentTarget) return;
        event.preventDefault();
        onClose();
      }}
      onClick={(event) => {
        // A stray backdrop click must not abort an upload; Cancel and Escape do.
        if (event.target === dialogRef.current && !busyRef.current) onClose();
      }}
      onDragOver={ignoreDrop}
      onDrop={ignoreDrop}
      className="m-auto w-[calc(100%-2rem)] max-w-lg overflow-hidden rounded-lg border border-border bg-surface p-0 text-ink shadow-elevated backdrop:bg-ink/30 backdrop:backdrop-blur-[1px]"
    >
      {open && (
        <UploadForm
          titleId={titleId}
          descId={descId}
          onClose={onClose}
          onSuccess={onSuccess}
          onBusyChange={setBusy}
          server={server}
        />
      )}
    </dialog>
  );
}

function UploadForm({
  titleId,
  descId,
  onClose,
  onSuccess,
  onBusyChange,
  server,
}: {
  titleId: string;
  descId: string;
  onClose: () => void;
  onSuccess: CsvUploadModalProps['onSuccess'];
  onBusyChange: (busy: boolean) => void;
  server: ServerInfo;
}) {
  const fileInputRef = useRef<HTMLInputElement>(null);
  const abortRef = useRef<AbortController | null>(null);

  const [dragActive, setDragActive] = useState(false);
  const [uploadingFile, setUploadingFile] = useState<File | null>(null);
  const [error, setError] = useState<UploadErrorState | null>(null);
  const uploading = uploadingFile !== null;

  useEffect(() => {
    onBusyChange(uploading);
    return () => onBusyChange(false);
  }, [uploading, onBusyChange]);

  // Closing the dialog unmounts the form and cancels a request in flight.
  useEffect(() => () => abortRef.current?.abort(), []);

  const startUpload = async (file: File) => {
    if (uploading) return;
    const invalid = validateCsvFile(file, server.maxUploadBytes);
    setError(invalid);
    if (invalid) return;

    const controller = new AbortController();
    abortRef.current = controller;
    setUploadingFile(file);

    const formData = new FormData();
    formData.append('file', file);

    try {
      const res = await postForm<DatasetUploadResponse>('/api/datasets/upload', formData, {
        signal: controller.signal,
      });
      if (controller.signal.aborted) return;
      onSuccess(res, file.name);
    } catch (err: unknown) {
      if (isAbortError(err) || controller.signal.aborted) return;
      setUploadingFile(null);
      setError(toUploadError(err, server.maxUploadBytes));
    }
  };

  const handleFileChange = (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    // Reset so that choosing the same file again fires another change event.
    event.target.value = '';
    if (file) void startUpload(file);
  };

  const handleDragOver = (event: DragEvent<HTMLButtonElement>) => {
    event.preventDefault();
    if (!uploading) setDragActive(true);
  };

  const handleDragLeave = (event: DragEvent<HTMLButtonElement>) => {
    const related = event.relatedTarget as Node | null;
    if (!related || !event.currentTarget.contains(related)) setDragActive(false);
  };

  const handleDrop = (event: DragEvent<HTMLButtonElement>) => {
    event.preventDefault();
    setDragActive(false);
    if (uploading) return;
    const files = event.dataTransfer.files;
    if (files.length > 1) {
      setError({ code: 'upload_invalid', message: 'Drop one CSV file at a time.' });
      return;
    }
    if (files[0]) void startUpload(files[0]);
  };

  return (
    <div className="flex flex-col">
      {/* Header */}
      <div className="flex items-start justify-between gap-4 border-b border-border px-6 py-4">
        <div>
          <div className="flex items-center gap-2">
            <span className="rounded-sm bg-accent-subtle px-1.5 py-0.5 font-mono text-[13px] font-medium text-accent-ink">
              BYO CSV
            </span>
            <span className="text-xs text-ink-muted">DuckDB ingestion</span>
          </div>
          <h2
            id={titleId}
            className="mt-1 text-sm font-semibold text-ink"
          >
            Upload CSV Dataset
          </h2>
          <p id={descId} className="mt-0.5 text-xs text-ink-muted">
            UTF-8 CSV with a header row (≤ {formatUploadLimit(server.maxUploadBytes)}). Columns are auto-profiled for
            Statistical Lens checks and Stat Lab analysis.
          </p>
        </div>
        <button
          type="button"
          data-testid="csv-upload-close"
          onClick={onClose}
          className="rounded-sm border border-border bg-surface px-2.5 py-1 text-xs font-medium text-ink-secondary transition-colors hover:border-border-strong hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          {uploading ? 'Cancel' : 'Close'}
        </button>
      </div>

      {/* Body */}
      <div className="space-y-4 p-6">
        {server.demo && <DemoUploadNotice />}
        <button
          type="button"
          data-testid="csv-drop-zone"
          aria-disabled={uploading}
          onClick={() => {
            if (!uploading) fileInputRef.current?.click();
          }}
          onDragEnter={handleDragOver}
          onDragOver={handleDragOver}
          onDragLeave={handleDragLeave}
          onDrop={handleDrop}
          className={`flex w-full flex-col items-center justify-center rounded-lg border-2 border-dashed px-6 py-8 text-center transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent aria-disabled:cursor-wait aria-disabled:opacity-60 ${
            dragActive
              ? 'border-accent bg-accent-subtle/60'
              : 'border-border-strong bg-surface-subtle hover:border-accent/60 hover:bg-surface-muted/40'
          }`}
        >
          <span className="flex h-10 w-10 items-center justify-center rounded-full border border-border bg-surface text-accent shadow-card">
            <svg
              className="h-5 w-5"
              viewBox="0 0 20 20"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.75"
              aria-hidden="true"
            >
              <path
                d="M10 13V4m0 0L6.5 7.5M10 4l3.5 3.5"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
              <path
                d="M3.5 13.5v1.75A1.75 1.75 0 005.25 17h9.5a1.75 1.75 0 001.75-1.75V13.5"
                strokeLinecap="round"
              />
            </svg>
          </span>
          <span className="mt-3 block text-sm font-medium text-ink">
            {dragActive ? 'Drop your CSV file to upload' : 'Drag and drop a CSV file here'}
          </span>
          <span className="mt-1 block text-xs text-ink-muted">
            or{' '}
            <span className="font-medium text-accent underline underline-offset-2">
              browse from your computer
            </span>
          </span>
          <span className="mt-2 block font-mono text-[13px] text-ink-muted">
            .csv only · UTF-8 header row · max {formatUploadLimit(server.maxUploadBytes)}
          </span>
        </button>

        {/* Indeterminate: fetch reports no upload byte progress. */}
        {uploadingFile && (
          <div
            data-testid="csv-upload-progress"
            className="space-y-2 rounded-md border border-border bg-surface-subtle p-3.5"
          >
            <div className="flex items-center justify-between gap-2 text-xs">
              <span className="truncate font-medium text-ink">{uploadingFile.name}</span>
              <span className="shrink-0 font-mono text-[13px] tabular-nums text-ink-muted">
                {formatFileSize(uploadingFile.size)}
              </span>
            </div>
            <div
              role="progressbar"
              aria-label="Uploading CSV"
              className="h-2 w-full overflow-hidden rounded-full bg-surface-muted"
            >
              <div className="h-full w-full animate-pulse rounded-full bg-accent" />
            </div>
            <p role="status" className="text-[13px] text-ink-muted">
              Uploading and loading into DuckDB…
            </p>
          </div>
        )}

        {error && (
          <div
            role="alert"
            data-testid="csv-upload-error"
            data-error-code={error.code}
            className="rounded-md border border-critical/30 bg-critical-subtle px-4 py-3 text-xs"
          >
            <div className="flex items-center gap-2">
              <span aria-hidden="true" className="text-[13px] text-critical">
                ▲
              </span>
              <span className="font-semibold text-critical">Upload failed</span>
            </div>
            <p className="mt-1.5 break-words text-ink">{error.message}</p>
          </div>
        )}

        <input
          ref={fileInputRef}
          data-testid="csv-file-input"
          type="file"
          accept=".csv,text/csv"
          aria-label="CSV file"
          disabled={uploading}
          onChange={handleFileChange}
          className="sr-only"
          tabIndex={-1}
        />
      </div>
    </div>
  );
}
