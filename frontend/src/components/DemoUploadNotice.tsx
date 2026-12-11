/** Shown wherever a file can be uploaded to the public demo. */
export function DemoUploadNotice() {
  return (
    <p
      role="note"
      data-testid="demo-upload-notice"
      className="rounded-sm border border-warning/35 bg-warning-subtle px-3 py-2 text-[13px] text-ink"
    >
      <strong className="font-semibold">Public demo:</strong> every visitor can see and query the
      files uploaded here. They are cleared when the server restarts. Do not upload private data.
    </p>
  );
}
