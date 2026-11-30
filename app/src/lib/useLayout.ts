import { useWindowDimensions } from 'react-native';

import { WIDE_BREAKPOINT } from '../theme';

/** Мобильная раскладка (одна колонка, нижние вкладки) или широкая (веб/планшет: панель шагов, верхняя навигация). */
export function useLayout() {
  const { width, height } = useWindowDimensions();
  return { width, height, wide: width >= WIDE_BREAKPOINT };
}
