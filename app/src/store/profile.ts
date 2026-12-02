import AsyncStorage from '@react-native-async-storage/async-storage';
import { create } from 'zustand';

import { CURRENCIES, type Currency } from '../lib/displayCurrency';

const PROFILE_KEY = 'risk.profile.v1';
export const DEFAULT_PROFILE = { phone: '', email: '', currency: 'BYN' as Currency };
type Profile = typeof DEFAULT_PROFILE;

const useProfile = create<{ currency: Currency }>(() => ({ currency: DEFAULT_PROFILE.currency }));
export const useDisplayCurrency = () => useProfile((state) => state.currency);

export async function loadProfile(): Promise<Profile> {
  const value = await AsyncStorage.getItem(PROFILE_KEY);
  const saved = value ? JSON.parse(value) as Partial<Profile> | null : null;
  const profile = {
    phone: typeof saved?.phone === 'string' ? saved.phone : '',
    email: typeof saved?.email === 'string' ? saved.email : '',
    currency: saved?.currency && CURRENCIES.includes(saved.currency) ? saved.currency : DEFAULT_PROFILE.currency,
  };
  useProfile.setState({ currency: profile.currency });
  return profile;
}

export async function saveProfile(profile: Profile) {
  await AsyncStorage.setItem(PROFILE_KEY, JSON.stringify(profile));
  useProfile.setState({ currency: profile.currency });
}
