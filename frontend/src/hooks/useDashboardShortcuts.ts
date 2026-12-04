import { useEffect, useRef } from "react";

export interface DashboardShortcutHandlers {
  /** ⌘K / Ctrl+K. */
  onTogglePalette: () => void;
  /** Second key of a `g <key>` chord, lower-cased. */
  onGoTo: (key: string) => void;
  enabled?: boolean;
}

/** Milliseconds allowed between `g` and the section key. */
export const CHORD_TIMEOUT_MS = 1200;

export function isTypingTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  if (target.isContentEditable) return true;
  const tag = target.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
}

/**
 * Global dashboard keyboard shortcuts: ⌘K / Ctrl+K toggles the command palette,
 * and `g` followed by a section key jumps to that section. Ignored while typing.
 */
export function useDashboardShortcuts({ onTogglePalette, onGoTo, enabled = true }: DashboardShortcutHandlers) {
  const chordStartedAt = useRef<number | null>(null);
  const handlers = useRef({ onTogglePalette, onGoTo });
  handlers.current = { onTogglePalette, onGoTo };

  useEffect(() => {
    if (!enabled) return undefined;
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        chordStartedAt.current = null;
        handlers.current.onTogglePalette();
        return;
      }
      if (event.metaKey || event.ctrlKey || event.altKey || isTypingTarget(event.target)) return;
      const key = event.key.toLowerCase();
      const startedAt = chordStartedAt.current;
      if (startedAt != null && Date.now() - startedAt <= CHORD_TIMEOUT_MS && key !== "g") {
        chordStartedAt.current = null;
        handlers.current.onGoTo(key);
        return;
      }
      chordStartedAt.current = key === "g" ? Date.now() : null;
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [enabled]);
}
