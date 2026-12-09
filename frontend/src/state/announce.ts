import { useEffect, useSyncExternalStore } from 'react';

/**
 * Screen-reader announcements for results that arrive after a click or a filter change.
 * One persistent live region (`<LiveAnnouncer />`, mounted once in App) speaks them; a card
 * that finishes loading calls `useAnnounce(message)` instead of owning a live region that
 * would be created at the same moment as its content and often go unread.
 */
let message = '';
let nonce = 0;
const listeners = new Set<() => void>();

function emit(): void {
  listeners.forEach((listener) => listener());
}

export function announce(text: string): void {
  // The same sentence twice in a row is still new information: alternate a trailing space.
  nonce += 1;
  message = nonce % 2 === 0 ? `${text}\u00a0` : text;
  emit();
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useAnnouncement(): string {
  return useSyncExternalStore(subscribe, () => message, () => '');
}

/**
 * Announce `text` politely when it or `key` changes; `null` stays silent. Pass the result object
 * as `key`, so a new result that reads the same as the last one is still announced.
 */
export function useAnnounce(text: string | null, key?: unknown): void {
  useEffect(() => {
    if (text) announce(text);
  }, [text, key]);
}
