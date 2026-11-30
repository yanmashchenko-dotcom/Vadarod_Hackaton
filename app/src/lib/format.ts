/** Форматирование для интерфейса: суммы BYN, даты, приветствие. */

const NBSP = ' ';

/** 1200 → «1 200,00 BYN»; знак по желанию: «+ 1 200,00 BYN» / «− 50,00 BYN». */
export function formatBYN(amount: number, opts: { sign?: boolean; currency?: boolean } = {}): string {
  const { sign = false, currency = true } = opts;
  const rounded = Math.round(Math.abs(amount) * 100) / 100;
  const [whole, frac] = rounded.toFixed(2).split('.');
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, NBSP);
  const prefix = sign ? (amount < 0 ? `−${NBSP}` : `+${NBSP}`) : amount < 0 ? '−' : '';
  return `${prefix}${grouped},${frac}${currency ? `${NBSP}BYN` : ''}`;
}

const MONTHS_GEN = ['января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря'];

export function formatDate(iso: string): string {
  const d = new Date(iso.length === 10 ? `${iso}T00:00:00` : iso);
  return `${d.getDate()} ${MONTHS_GEN[d.getMonth()]}`;
}

export function formatDateTime(iso: string): string {
  const d = new Date(iso);
  const hh = String(d.getHours()).padStart(2, '0');
  const mm = String(d.getMinutes()).padStart(2, '0');
  return `${formatDate(iso)}, ${hh}:${mm}`;
}

export function greeting(name: string, hour: number = new Date().getHours()): string {
  const part = hour >= 5 && hour < 12 ? 'Доброе утро' : hour >= 12 && hour < 18 ? 'Добрый день' : hour >= 18 && hour < 23 ? 'Добрый вечер' : 'Доброй ночи';
  return name ? `${part}, ${name}` : part;
}

/** «2026-11» → «ноябрь 2026», «2026-Q4» → «4 квартал 2026». */
export function periodLabel(key: string): string {
  const months = ['январь', 'февраль', 'март', 'апрель', 'май', 'июнь', 'июль', 'август', 'сентябрь', 'октябрь', 'ноябрь', 'декабрь'];
  const q = key.match(/^(\d{4})-Q([1-4])$/);
  if (q) return `${q[2]} квартал ${q[1]}`;
  const m = key.match(/^(\d{4})-(\d{2})$/);
  return m ? `${months[Number(m[2]) - 1]} ${m[1]}` : key;
}
