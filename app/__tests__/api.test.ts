import { api } from '../src/api/client';

jest.mock('../src/api/config', () => ({
  API_URL: 'http://localhost:8000',
  assertApiConfigured: () => undefined,
}));

it('stops loading when the bank API never responds', async () => {
  jest.useFakeTimers();
  jest.spyOn(globalThis, 'fetch').mockImplementation((_url, init) => new Promise((_resolve, reject) => {
    init?.signal?.addEventListener('abort', () => reject(new Error('Aborted')), { once: true });
  }));

  try {
    const result = expect(api.balance()).rejects.toMatchObject({ code: 'request_timeout' });
    await jest.advanceTimersByTimeAsync(8_000);
    await result;
  } finally {
    jest.restoreAllMocks();
    jest.useRealTimers();
  }
});
