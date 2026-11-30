import { useState, type ReactNode } from 'react';
import { StyleSheet, View, type LayoutChangeEvent, type StyleProp, type ViewStyle } from 'react-native';
import Svg, { Defs, Line, LinearGradient, Path, Stop } from 'react-native-svg';

import { colors } from '../theme';

interface Props {
  children: ReactNode;
  style?: StyleProp<ViewStyle>;
  accent?: string;
  chamfer?: number;
  hatch?: boolean;
}

/**
 * Карточка в стиле сайта: тёмный полупрозрачный фон с градиентом в бордовый,
 * розовая линия слева, срезанный правый верхний угол и диагональные штрихи в нижнем углу.
 */
export function ChamferCard({ children, style, accent = colors.petalRouge, chamfer = 18, hatch = true }: Props) {
  const [size, setSize] = useState({ w: 0, h: 0 });
  const onLayout = (e: LayoutChangeEvent) => {
    const { width, height } = e.nativeEvent.layout;
    if (width !== size.w || height !== size.h) setSize({ w: width, h: height });
  };
  const { w, h } = size;
  const c = Math.min(chamfer, w / 4, h / 4);
  const path = `M0 0 H${w - c} L${w} ${c} V${h} H0 Z`;
  return (
    <View style={[styles.wrap, style]} onLayout={onLayout}>
      {w > 0 && (
        <Svg width={w} height={h} style={StyleSheet.absoluteFill} pointerEvents="none">
          <Defs>
            <LinearGradient id="cardBg" x1="0" y1="0" x2="1" y2="1">
              <Stop offset="0" stopColor={colors.vintageBerry} stopOpacity={0.55} />
              <Stop offset="0.55" stopColor={colors.bgPlum} stopOpacity={0.88} />
              <Stop offset="1" stopColor={colors.bgDeep} stopOpacity={0.92} />
            </LinearGradient>
          </Defs>
          <Path d={path} fill="url(#cardBg)" stroke="rgba(255,255,255,0.08)" strokeWidth={1} />
          {hatch &&
            Array.from({ length: 9 }, (_, i) => (
              <Line key={i} x1={w - 12 - i * 9} y1={h - 1} x2={w - 6 - i * 9} y2={h - 9} stroke={accent} strokeOpacity={0.75} strokeWidth={2} />
            ))}
        </Svg>
      )}
      <View style={[styles.accent, { backgroundColor: accent }]} />
      <View style={styles.content}>{children}</View>
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { position: 'relative', overflow: 'hidden' },
  accent: { position: 'absolute', left: 0, top: 0, bottom: 0, width: 3 },
  content: { padding: 20, paddingLeft: 22 },
});
