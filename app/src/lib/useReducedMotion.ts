import { useEffect, useState } from 'react';
import { AccessibilityInfo } from 'react-native';

/** Учитывает системную настройку «Уменьшить движение» (iOS/Android) и prefers-reduced-motion (веб). */
export function useReducedMotion(): boolean {
  const [reduced, setReduced] = useState(false);
  useEffect(() => {
    let mounted = true;
    AccessibilityInfo.isReduceMotionEnabled().then((v) => mounted && setReduced(v)).catch(() => undefined);
    const sub = AccessibilityInfo.addEventListener('reduceMotionChanged', setReduced);
    return () => {
      mounted = false;
      sub.remove();
    };
  }, []);
  return reduced;
}
