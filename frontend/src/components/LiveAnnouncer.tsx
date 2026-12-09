import { useAnnouncement } from '../state/announce';

/** The single polite live region of the app; see `state/announce.ts`. */
export function LiveAnnouncer() {
  const message = useAnnouncement();
  return (
    <div
      data-testid="live-announcer"
      role="status"
      aria-live="polite"
      aria-atomic="true"
      className="sr-only"
    >
      {message}
    </div>
  );
}
