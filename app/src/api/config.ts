import { Platform } from 'react-native';

/** same-origin для веб-сборки, которую обслуживает сам backend. */
const raw = process.env.EXPO_PUBLIC_API_URL ?? '';

export const API_URL = raw === 'same-origin'
  ? (Platform.OS === 'web' && typeof window !== 'undefined' ? window.location.origin : '')
  : raw.replace(/\/+$/, '');

export function assertApiConfigured(): void {
  if (!API_URL) {
    throw new Error('Не задан EXPO_PUBLIC_API_URL. Скопируйте app/.env.example в app/.env и впишите IP компьютера.');
  }
}
