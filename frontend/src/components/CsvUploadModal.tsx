import {
  useEffect,
  useId,
  useRef,
  useState,
  type ChangeEvent,
  type DragEvent,
  type KeyboardEvent,
} from 'react';
import { ApiError, postForm } from '../api/client';
import type { components } from '../api/types';

type DatasetUploadResponse = components['schemas']['DatasetUploadResponse'];

export const MAX_CSV_SIZE_BYTES = 50 * 1024 * 1024; // 50 MB

export interface CsvUploadModalProps {
  open: boolean;
  onClose: () => void;
  onSuccess: (response: DatasetUploadResponse, fileName: string) => void;
}

interface UploadErrorState {
  code: string;
  message: string;
}

const FOCUSABLE_SELECTOR =
  'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function validateCsvFile(file: File): UploadErrorState | null {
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
  if (file.size > MAX_CSV_SIZE_BYTES) {
    return {
      code: 'upload_invalid',
      message: `File "${file.name}" (${formatFileSize(file.size)}) exceeds the 50 MB limit.`,
    };
  }
  return null;
}

function isAbortError(err: unknown): boolean {
  return err instanceof DOMException && err.name === 'AbortError';
}

export function CsvUploadModal({
  open,
  onClose,
  onSuccess,
}: CsvUploadModalProps) {
  const titleId = useId();
  const descId = useId();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const closeButtonRef = useRef<HTMLButtonElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const progressTimerRef = useRef<number | null>(null);

  const [dragActive, setDragActive] = useState(false);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [progressPct, setProgressPct] = useState(0);
  const [error, setError] = useState<UploadErrorState | null>(null);

  const clearProgressTimer = () => {
    if (progressTimerRef.current !== null) {
      window.clearInterval(progressTimerRef.current);
      progressTimerRef.current = null;
    }
  };

  const resetTransientState = () => {
    clearProgressTimer();
    abortRef.current?.abort();
    abortRef.current = null;
    setDragActive(false);
    setSelectedFile(null);
    setUploading(false);
    setProgressPct(0);
    setError(null);
    if (fileInputRef.current) {
      fileInputRef.current.value = '';
    }
  };

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    if (open) {
      previousFocusRef.current =
        document.activeElement instanceof HTMLElement
          ? document.activeElement
          : null;
      if (!dialog.open) {
        dialog.showModal();
      }
      closeButtonRef.current?.focus();
    } else if (dialog.open) {
      resetTransientState();
      dialog.close();
      previousFocusRef.current?.focus();
      previousFocusRef.current = null;
    }

    return () => {
      clearProgressTimer();
      abortRef.current?.abort();
      if (dialog.open) {
        dialog.close();
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const handleClose = () => {
    resetTransientState();
    onClose();
  };

  const handleDialogKeyDown = (event: KeyboardEvent<HTMLDialogElement>) => {
    if (event.key !== 'Tab') return;
    const dialog = dialogRef.current;
    if (!dialog) return;

    const focusable = Array.from(
      dialog.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR),
    );
    if (focusable.length === 0) {
      event.preventDefault();
      return;
    }

    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    const active = document.activeElement;

    if (event.shiftKey) {
      if (active === first || !dialog.contains(active)) {
        event.preventDefault();
        last.focus();
      }
    } else if (active === last || !dialog.contains(active)) {
      event.preventDefault();
      first.focus();
    }
  };

  const startUpload = async (file: File) => {
    const validationError = validateCsvFile(file);
    setSelectedFile(file);
    if (validationError) {
      setError(validationError);
      setUploading(false);
      setProgressPct(0);
      return;
    }

    abortRef.current?.abort();
    clearProgressTimer();

    const controller = new AbortController();
    abortRef.current = controller;

    setError(null);
    setUploading(true);
    setProgressPct(18);

    progressTimerRef.current = window.setInterval(() => {
      setProgressPct((prev) => {
        if (prev >= 88) return prev;
        return Math.min(88, prev + (prev < 55 ? 14 : 6));
      });
    }, 180);

    const formData = new FormData();
    formData.append('file', file);

    try {
      const res = await postForm<DatasetUploadResponse>(
        '/api/datasets/upload',
        formData,
        { signal: controller.signal },
      );
      if (controller.signal.aborted) return;
      clearProgressTimer();
      setProgressPct(100);
      setUploading(false);
      onSuccess(res, file.name);
    } catch (err: unknown) {
      if (isAbortError(err) || controller.signal.aborted) return;
      clearProgressTimer();
      setUploading(false);
      setProgressPct(0);
      if (err instanceof ApiError) {
        setError({
          code: err.code,
          message: err.message || 'CSV upload failed validation.',
        });
      } else if (err instanceof Error) {
        setError({ code: 'upload_failed', message: err.message });
      } else {
        setError({
          code: 'upload_failed',
          message: 'Unexpected error while uploading CSV.',
        });
      }
    }
  };

  const handleFileChange = (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) return;
    void startUpload(file);
  };

  const handleDragEnter = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    event.stopPropagation();
    if (!uploading) setDragActive(true);
  };

  const handleDragOver = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    event.stopPropagation();
    if (!uploading && !dragActive) setDragActive(true);
  };

  const handleDragLeave = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    event.stopPropagation();
    const related = event.relatedTarget as Node | null;
    if (!related || !event.currentTarget.contains(related)) {
      setDragActive(false);
    }
  };

  const handleDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    event.stopPropagation();
    setDragActive(false);
    if (uploading) return;
    const file = event.dataTransfer.files?.[0];
    if (!file) return;
    void startUpload(file);
  };

  const openFilePicker = () => {
    if (uploading) return;
    if (fileInputRef.current) {
      fileInputRef.current.value = '';
      fileInputRef.current.click();
    }
  };

  return (
    <dialog
      ref={dialogRef}
      data-testid="csv-upload-modal"
      aria-labelledby={titleId}
      aria-describedby={descId}
      onCancel={(event) => {
        event.preventDefault();
        handleClose();
      }}
      onClick={(event) => {
        if (event.target === dialogRef.current) {
          handleClose();
        }
      }}
      onKeyDown={handleDialogKeyDown}
      className="m-auto w-[calc(100%-2rem)] max-w-lg overflow-hidden rounded-lg border border-border bg-surface p-0 text-ink shadow-elevated backdrop:bg-ink/30 backdrop:backdrop-blur-[1px]"
    >
      {open && (
        <div className="flex flex-col">
          {/* Header */}
          <div className="flex items-start justify-between gap-4 border-b border-border px-6 py-4">
            <div>
              <div className="flex items-center gap-2">
                <span className="rounded-sm bg-accent-subtle px-1.5 py-0.5 font-mono text-[11px] font-medium text-accent-ink">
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
                UTF-8 CSV with a header row (≤ 50 MB). Columns are auto-profiled for
                Statistical Lens checks and Stat Lab analysis.
              </p>
            </div>
            <button
              ref={closeButtonRef}
              type="button"
              data-testid="csv-upload-close"
              onClick={handleClose}
              className="rounded-sm border border-border bg-surface px-2.5 py-1 text-xs font-medium text-ink-secondary transition-colors hover:border-border-strong hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              Close
            </button>
          </div>

          {/* Body */}
          <div className="space-y-4 p-6">
            <div
              data-testid="csv-drop-zone"
              role="button"
              tabIndex={uploading ? -1 : 0}
              aria-disabled={uploading}
              aria-label="Drop a CSV file here or press Enter to browse"
              onClick={openFilePicker}
              onKeyDown={(event) => {
                if (event.key === 'Enter' || event.key === ' ') {
                  event.preventDefault();
                  openFilePicker();
                }
              }}
              onDragEnter={handleDragEnter}
              onDragOver={handleDragOver}
              onDragLeave={handleDragLeave}
              onDrop={handleDrop}
              className={`flex cursor-pointer flex-col items-center justify-center rounded-lg border-2 border-dashed px-6 py-8 text-center transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                uploading
                  ? 'cursor-wait border-border bg-surface-muted/60 opacity-75'
                  : dragActive
                    ? 'border-accent bg-accent-subtle/60'
                    : 'border-border-strong bg-surface-subtle hover:border-accent/60 hover:bg-surface-muted/40'
              }`}
            >
              <input
                ref={fileInputRef}
                data-testid="csv-file-input"
                type="file"
                accept=".csv,text/csv"
                disabled={uploading}
                onChange={handleFileChange}
                className="sr-only"
                tabIndex={-1}
              />

              <div className="flex h-10 w-10 items-center justify-center rounded-full border border-border bg-surface text-accent shadow-card">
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
              </div>

              <p className="mt-3 text-sm font-medium text-ink">
                {dragActive
                  ? 'Drop your CSV file to upload'
                  : 'Drag and drop a CSV file here'}
              </p>
              <p className="mt-1 text-xs text-ink-muted">
                or{' '}
                <span className="font-medium text-accent underline underline-offset-2">
                  browse from your computer
                </span>
              </p>
              <p className="mt-2 font-mono text-[11px] text-ink-muted">
                .csv only · UTF-8 header row · max 50 MB
              </p>
            </div>

            {/* Progress indicator */}
            {uploading && selectedFile && (
              <div
                data-testid="csv-upload-progress"
                className="space-y-2 rounded-md border border-border bg-surface-subtle p-3.5"
              >
                <div className="flex items-center justify-between gap-2 text-xs">
                  <span className="truncate font-medium text-ink">
                    {selectedFile.name}
                  </span>
                  <span className="shrink-0 tabular-nums font-mono text-[11px] text-ink-muted">
                    {formatFileSize(selectedFile.size)} · {progressPct}%
                  </span>
                </div>
                <div
                  role="progressbar"
                  aria-label="CSV upload progress"
                  aria-valuemin={0}
                  aria-valuemax={100}
                  aria-valuenow={progressPct}
                  className="h-2 w-full overflow-hidden rounded-full bg-surface-muted"
                >
                  <div
                    className="h-full rounded-full bg-accent transition-all duration-200"
                    style={{ width: `${progressPct}%` }}
                  />
                </div>
                <p className="text-[11px] text-ink-muted">
                  Validating schema, loading into DuckDB, and profiling columns…
                </p>
              </div>
            )}

            {/* Error display */}
            {error && (
              <div
                role="alert"
                data-testid="csv-upload-error"
                className="rounded-md border border-critical/30 bg-critical-subtle px-4 py-3 text-xs"
              >
                <div className="flex items-center gap-2">
                  <span className="rounded-sm border border-critical/30 bg-surface px-1.5 py-0.5 font-mono text-[10px] font-semibold text-critical">
                    {error.code}
                  </span>
                  <span className="font-semibold text-critical">
                    Upload rejected
                  </span>
                </div>
                <p className="mt-1.5 text-ink">{error.message}</p>
              </div>
            )}
          </div>

          {/* Footer */}
          <div className="flex items-center justify-between border-t border-border bg-surface-subtle px-6 py-3 text-[11px] text-ink-muted">
            <span>Isolated per-upload DuckDB table</span>
            <button
              type="button"
              disabled={uploading}
              onClick={openFilePicker}
              className="rounded-sm border border-border bg-surface px-3 py-1.5 text-xs font-medium text-ink-secondary transition-colors hover:border-border-strong hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-not-allowed disabled:opacity-50"
            >
              Choose File…
            </button>
          </div>
        </div>
      )}
    </dialog>
  );
}
