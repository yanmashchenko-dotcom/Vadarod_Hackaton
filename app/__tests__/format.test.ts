import { formatBYN, greeting, periodLabel } from '../src/lib/format';

const NB = ' ';

describe('formatBYN', () => {
  it('группирует разряды и ставит BYN', () => {
    expect(formatBYN(1200)).toBe(`1${NB}200,00${NB}BYN`);
    expect(formatBYN(21127.83)).toBe(`21${NB}127,83${NB}BYN`);
    expect(formatBYN(6000000)).toBe(`6${NB}000${NB}000,00${NB}BYN`);
  });
  it('округляет до копеек', () => {
    expect(formatBYN(0.005)).toBe(`0,01${NB}BYN`);
    expect(formatBYN(12.3)).toBe(`12,30${NB}BYN`);
  });
  it('знак и отрицательные суммы', () => {
    expect(formatBYN(-50, { sign: true })).toBe(`−${NB}50,00${NB}BYN`);
    expect(formatBYN(50, { sign: true })).toBe(`+${NB}50,00${NB}BYN`);
    expect(formatBYN(-50)).toBe(`−50,00${NB}BYN`);
    expect(formatBYN(1200, { currency: false })).toBe(`1${NB}200,00`);
  });
});

describe('greeting', () => {
  it.each([
    [8, 'Доброе утро, Ян'],
    [14, 'Добрый день, Ян'],
    [20, 'Добрый вечер, Ян'],
    [2, 'Доброй ночи, Ян'],
  ])('%i ч → %s', (h, expected) => expect(greeting('Ян', h)).toBe(expected));
});

it('periodLabel', () => {
  expect(periodLabel('2026-11')).toBe('ноябрь 2026');
  expect(periodLabel('2026-Q4')).toBe('4 квартал 2026');
});
