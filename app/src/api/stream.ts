/**
 * Стриминг ответа агента. На iOS/Android используется `fetch` из `expo/fetch`
 * (поддерживает ReadableStream). Если поток недоступен — fallback на обычный
 * ответ (?stream=false), UI в это время показывает «агент думает».
 */
import { fetch as expoFetch } from 'expo/fetch';

import { NdjsonParser, Utf8StreamDecoder } from '../lib/ndjson';
import { ApiError, toApiError } from './client';
import { API_URL, assertApiConfigured } from './config';
import type { AgentEvent, ChatRequest } from './types';

export async function streamChat(
  body: ChatRequest,
  onEvent: (ev: AgentEvent) => void,
  opts: { signal?: AbortSignal; forceFallback?: boolean } = {},
): Promise<void> {
  assertApiConfigured();
  const url = `${API_URL}/api/agent/chat`;
  const init = {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'application/x-ndjson' },
    body: JSON.stringify(body),
    signal: opts.signal,
  };

  if (!opts.forceFallback) {
    let res: Awaited<ReturnType<typeof expoFetch>>;
    try {
      res = await expoFetch(url, init);
    } catch (e) {
      if ((e as Error)?.name === 'AbortError') throw e;
      throw new ApiError(`Нет связи с сервером ${API_URL}. Проверьте, что backend запущен.`, 'network_error', 0);
    }
    if (!res.ok) throw await toApiError(res as unknown as Response);
    const reader = res.body?.getReader?.();
    if (reader) {
      const parser = new NdjsonParser<AgentEvent>();
      const decoder = new Utf8StreamDecoder();
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        parser.push(decoder.decode(value)).forEach(onEvent);
      }
      parser.flush().forEach(onEvent);
      return;
    }
    // Потока нет — тело уже получено целиком; разбираем его как NDJSON.
    const text = await res.text();
    const parser = new NdjsonParser<AgentEvent>();
    [...parser.push(text), ...parser.flush()].forEach(onEvent);
    return;
  }

  const res = await fetch(`${url}?stream=false`, { ...init, headers: { 'Content-Type': 'application/json' } });
  if (!res.ok) throw await toApiError(res);
  const data = (await res.json()) as { events: AgentEvent[] };
  data.events.forEach(onEvent);
}
