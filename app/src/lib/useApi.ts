/** Простой хук загрузки данных: состояние загрузки/ошибки и перезагрузка при изменении данных счёта. */
import { useCallback, useEffect, useRef, useState } from 'react';

import { ApiError } from '../api/client';
import { useChat } from '../store/chat';

export function useApi<T>(loader: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const dataVersion = useChat((s) => s.dataVersion);
  const requestId = useRef(0);

  const load = useCallback(async () => {
    const id = ++requestId.current;
    setLoading(true);
    try {
      const result = await loader();
      if (id === requestId.current) {
        setData(result);
        setError(null);
      }
    } catch (e) {
      if (id === requestId.current) setError(e instanceof ApiError || e instanceof Error ? e.message : 'Ошибка загрузки');
    } finally {
      if (id === requestId.current) setLoading(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  useEffect(() => {
    void load();
    return () => {
      requestId.current += 1;
    };
  }, [load, dataVersion]);

  return { data, error, loading, reload: load };
}
