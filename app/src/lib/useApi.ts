/** Простой хук загрузки данных: состояние загрузки/ошибки и перезагрузка при изменении данных счёта. */
import { useCallback, useEffect, useRef, useState } from 'react';

import { ApiError } from '../api/client';
import { useChat } from '../store/chat';

export function useApi<T>(loader: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const dataVersion = useChat((s) => s.dataVersion);
  const alive = useRef(true);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const result = await loader();
      if (alive.current) {
        setData(result);
        setError(null);
      }
    } catch (e) {
      if (alive.current) setError(e instanceof ApiError || e instanceof Error ? e.message : 'Ошибка загрузки');
    } finally {
      if (alive.current) setLoading(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  useEffect(() => {
    alive.current = true;
    void load();
    return () => {
      alive.current = false;
    };
  }, [load, dataVersion]);

  return { data, error, loading, reload: load };
}
