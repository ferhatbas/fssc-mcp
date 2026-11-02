import { useEffect, useState } from 'react';

/**\n * Small UI preferences written to localStorage (active tab, view segment, accent).\n * If storage access is restricted (private window etc.) it silently works in memory only.\n */
export function usePersistedState<T extends string>(key: string, initial: T, allowed?: readonly T[]) {
  const [value, setValue] = useState<T>(() => {
    try {
      const raw = localStorage.getItem(key);
      if (raw !== null && (!allowed || (allowed as readonly string[]).includes(raw))) return raw as T;
    } catch {
      /* no storage */
    }
    return initial;
  });

  useEffect(() => {
    try {
      localStorage.setItem(key, value);
    } catch {
      /* no storage */
    }
  }, [key, value]);

  return [value, setValue] as const;
}
