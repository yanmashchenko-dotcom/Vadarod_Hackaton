export function useNativeDictation(
  _onText: (text: string) => void,
  _onStatus: (message: string) => void,
): { listening: boolean; working: boolean; toggle: () => void } | null {
  return null;
}
