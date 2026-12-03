/**
 * Light / dark / system theme. The choice is applied as <html data-theme> and persisted in
 * chrome.storage.local (instant on next open, works offline). When signed in it is also saved to
 * the backend preferences, so it follows the user to another browser profile.
 */
import { useCallback, useEffect, useState } from "react";

export type Theme = "system" | "light" | "dark";
export const THEME_KEY = "radar.theme";

export interface ThemeStorage {
  get(key: string): Promise<Record<string, unknown>>;
  set(items: Record<string, unknown>): Promise<void>;
}

const defaultStorage = (): ThemeStorage | null =>
  typeof chrome !== "undefined" && chrome.storage?.local ? chrome.storage.local : null;

export function isTheme(value: unknown): value is Theme {
  return value === "system" || value === "light" || value === "dark";
}

export function applyTheme(theme: Theme, root: HTMLElement = document.documentElement): void {
  if (theme === "system") delete root.dataset.theme;
  else root.dataset.theme = theme;
}

/** The theme actually shown (resolves "system" through the OS preference). */
export function resolvedTheme(theme: Theme): "light" | "dark" {
  if (theme !== "system") return theme;
  return typeof window !== "undefined" && window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

export function useTheme(
  storage: ThemeStorage | null = defaultStorage(),
  onPersist?: (theme: Theme) => Promise<unknown>,
) {
  const [theme, setThemeState] = useState<Theme>("system");

  useEffect(() => {
    let alive = true;
    void storage
      ?.get(THEME_KEY)
      .then((items) => {
        const saved = items[THEME_KEY];
        if (alive && isTheme(saved)) {
          setThemeState(saved);
          applyTheme(saved);
        }
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [storage]);

  const setTheme = useCallback(
    (next: Theme) => {
      setThemeState(next);
      applyTheme(next);
      void storage?.set({ [THEME_KEY]: next }).catch(() => undefined);
      void onPersist?.(next).catch(() => undefined);
    },
    [storage, onPersist],
  );

  /** Adopt the server-side choice (e.g. first open on a new profile) without re-saving it there. */
  const adopt = useCallback(
    (next: Theme) => {
      setThemeState(next);
      applyTheme(next);
      void storage?.set({ [THEME_KEY]: next }).catch(() => undefined);
    },
    [storage],
  );

  return { theme, setTheme, adopt };
}
