import { useEffect, useState } from "react";

/** useState that survives reloads via localStorage (JSON). */
export function usePersistent<T>(key: string, initial: T): [T, (v: T) => void] {
  const [value, setValue] = useState<T>(() => {
    try {
      const raw = localStorage.getItem(key);
      return raw == null ? initial : (JSON.parse(raw) as T);
    } catch {
      return initial;
    }
  });
  useEffect(() => {
    try {
      localStorage.setItem(key, JSON.stringify(value));
    } catch {
      /* storage full or blocked: keep it in memory */
    }
  }, [key, value]);
  return [value, setValue];
}

export type Theme = "system" | "light" | "dark";

/** Light / dark / follow the OS; applied as data-theme on <html>. It is chosen for every tool at once in UltraCU's
 *  Settings › Appearance (same "theme" key); a change made there reaches this frame as a storage event. */
export function useTheme(): Theme {
  const read = (): Theme => {
    try {
      const t = JSON.parse(localStorage.getItem("theme") ?? "null");
      return t === "light" || t === "dark" ? t : "system";
    } catch {
      return "system";
    }
  };
  const [theme, setTheme] = useState<Theme>(read);
  useEffect(() => {
    const onStorage = (e: StorageEvent) => {
      if (e.key === "theme" || e.key === null) setTheme(read());
    };
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, []);
  useEffect(() => {
    if (theme === "system") document.documentElement.removeAttribute("data-theme");
    else document.documentElement.setAttribute("data-theme", theme);
  }, [theme]);
  return theme;
}

/** The dashboard runs in a tab of the UltraCU Home (a frame): that tab bar already names it, so the dashboard's own
 *  title and its opening animation are left out. */
export const EMBEDDED: boolean = (() => {
  try {
    return window.self !== window.top;
  } catch {
    return true; // a cross-origin parent: still a frame
  }
})();
