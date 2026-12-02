import { useEffect, useRef } from 'react';
import { Animated, Easing, Image } from 'react-native';
import Svg, { Defs, LinearGradient, Path, Stop } from 'react-native-svg';

import { colors } from '../theme';
import { useReducedMotion } from '../lib/useReducedMotion';

/** Знак чата или звезда загрузки. Учитывает системную настройку уменьшения движения. */
export function StarLogo({ size = 40, pulse = false, risk = false }: { size?: number; pulse?: boolean; risk?: boolean }) {
  const reduced = useReducedMotion();
  const anim = useRef(new Animated.Value(0)).current;

  useEffect(() => {
    if (!pulse || reduced) {
      anim.setValue(0);
      return;
    }
    const loop = Animated.loop(
      Animated.sequence([
        Animated.timing(anim, { toValue: 1, duration: 700, easing: Easing.inOut(Easing.quad), useNativeDriver: true }),
        Animated.timing(anim, { toValue: 0, duration: 700, easing: Easing.inOut(Easing.quad), useNativeDriver: true }),
      ]),
    );
    loop.start();
    return () => loop.stop();
  }, [pulse, reduced, anim]);

  const scale = anim.interpolate({ inputRange: [0, 1], outputRange: [1, 1.18] });
  const opacity = anim.interpolate({ inputRange: [0, 1], outputRange: [1, 0.7] });
  const s = size;
  const d = `M${s / 2} 0 C${s * 0.56} ${s * 0.36} ${s * 0.64} ${s * 0.44} ${s} ${s / 2} C${s * 0.64} ${s * 0.56} ${s * 0.56} ${s * 0.64} ${s / 2} ${s} C${s * 0.44} ${s * 0.64} ${s * 0.36} ${s * 0.56} 0 ${s / 2} C${s * 0.36} ${s * 0.44} ${s * 0.44} ${s * 0.36} ${s / 2} 0 Z`;

  return (
    <Animated.View style={{ width: s, height: s, alignItems: 'center', justifyContent: 'center', transform: [{ scale }], opacity }} accessibilityElementsHidden importantForAccessibility="no-hide-descendants">
      {risk ? (
        <Image source={require('../../assets/risk-mark.png')} resizeMode="contain"
          style={{ width: s * 1.7, height: s * 1.7 }} />
      ) : (
        <Svg width={s} height={s} viewBox={`0 0 ${s} ${s}`}>
          <Defs>
            <LinearGradient id="star" x1="0" y1="0" x2="1" y2="1">
              <Stop offset="0" stopColor={colors.petalRouge} />
              <Stop offset="1" stopColor={colors.rosePunch} />
            </LinearGradient>
          </Defs>
          <Path d={d} fill="url(#star)" />
        </Svg>
      )}
    </Animated.View>
  );
}
