/**
 * Дизайн-токены Vadarod. Палитра — из design/palette.jpg, стиль — сайт хакатона.
 * Одни и те же токены на iOS, Android и вебе.
 */
export const palette = {
  petalRouge: '#FF7099', // светлые акценты, ховеры, подписи
  rosePunch: '#DF367C', // основной акцент
  rosePunchDeep: '#C92C5C', // основная кнопка (чуть темнее)
  strawberryRed: '#FF3E41', // ошибки, отмена, критичные действия
  vintageBerry: '#883955', // вторичные поверхности, рамки, градиенты
  vintageGrape: '#4C3549', // фоны карточек, приглушённые элементы
} as const;

export const colors = {
  bg: '#14101A',
  bgDeep: '#0E0B12',
  bgPlum: '#20131F',
  surface: 'rgba(32, 19, 31, 0.78)',
  surfaceSolid: '#1E1520',
  surfaceRaised: '#2A1C29',
  border: 'rgba(255, 255, 255, 0.10)',
  borderStrong: 'rgba(255, 112, 153, 0.35)',
  text: '#F2F3F5',
  textMuted: '#B9A7B4', // приглушённый серо-розовый, контраст ≥ 4.5:1 на bg
  textFaint: '#8C7A88',
  accent: palette.rosePunch,
  accentSoft: palette.petalRouge,
  primaryButton: palette.rosePunchDeep,
  danger: palette.strawberryRed,
  success: '#5BD69B',
  warning: '#FFB35C',
  segmentEmpty: '#3A3039',
  ...palette,
} as const;

export const fonts = {
  regular: 'Manrope_400Regular',
  medium: 'Manrope_500Medium',
  semibold: 'Manrope_600SemiBold',
  bold: 'Manrope_700Bold',
  extrabold: 'Manrope_800ExtraBold',
} as const;

export const radii = { xs: 6, sm: 10, md: 16, lg: 24, xl: 32, pill: 999 } as const;

export const spacing = { xxs: 4, xs: 8, sm: 12, md: 16, lg: 24, xl: 32, xxl: 48 } as const;

export const typography = {
  display: { fontFamily: fonts.extrabold, fontSize: 30, lineHeight: 34, letterSpacing: -0.5 },
  title: { fontFamily: fonts.extrabold, fontSize: 22, lineHeight: 26, letterSpacing: -0.2 },
  number: { fontFamily: fonts.extrabold, fontSize: 32, lineHeight: 36, letterSpacing: -0.6 },
  body: { fontFamily: fonts.regular, fontSize: 15, lineHeight: 22 },
  bodyStrong: { fontFamily: fonts.semibold, fontSize: 15, lineHeight: 22 },
  small: { fontFamily: fonts.medium, fontSize: 13, lineHeight: 18 },
  // «— НАГРАДЫ»: капс, широкий трекинг, розовый
  label: { fontFamily: fonts.bold, fontSize: 11, lineHeight: 14, letterSpacing: 2.2, textTransform: 'uppercase' as const },
} as const;

/** Ширина, начиная с которой включается веб/планшетная раскладка с боковой панелью. */
export const WIDE_BREAKPOINT = 900;
