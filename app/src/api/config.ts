/**
 * Адрес backend берётся из EXPO_PUBLIC_API_URL (app/.env).
 * localhost намеренно не используется: телефон в Expo Go его не увидит.
 */
const raw = process.env.EXPO_PUBLIC_API_URL ?? '';

export const API_URL = raw.replace(/\/+$/, '');

export function assertApiConfigured(): void {
  if (!API_URL) {
    throw new Error('Не задан EXPO_PUBLIC_API_URL. Скопируйте app/.env.example в app/.env и впишите IP компьютера.');
  }
}
