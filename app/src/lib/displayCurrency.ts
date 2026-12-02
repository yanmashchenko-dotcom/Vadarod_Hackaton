import { formatBYN } from './format';

export const CURRENCIES = ['BYN', 'USD', 'EUR', 'RUB'] as const;
export type Currency = (typeof CURRENCIES)[number];

// Датированный снимок наличных курсов продажи Сбер Банка в Минске.
// https://zabiray.ru/obmen-valyut/belarus/minsk/
const SBER_SELL_QUOTE = {
  date: '01.12.2026',
  rates: { USD: { units: 1, byn: 3.025 }, EUR: { units: 1, byn: 3.295 }, RUB: { units: 100, byn: 3.665 } },
};

export function formatDisplayAmount(amountBYN: number, currency: Currency, options: { sign?: boolean } = {}): string {
  if (currency === 'BYN') return formatBYN(amountBYN, options);
  const { units, byn } = SBER_SELL_QUOTE.rates[currency];
  const converted = formatBYN(amountBYN * units / byn, { ...options, currency: false });
  return `≈ ${converted} ${currency}`;
}

export function exchangeRateLabel(currency: Currency): string | null {
  if (currency === 'BYN') return null;
  const { units, byn } = SBER_SELL_QUOTE.rates[currency];
  return `Сбер Банк, Минск · продажа наличных · ${SBER_SELL_QUOTE.date} · ${units} ${currency} = ${byn.toFixed(4).replace('.', ',')} BYN`;
}
