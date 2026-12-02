import { monthlyCashFlow } from '../src/lib/analytics';

it('сравнивает шесть месяцев, исключает свои переводы и считает суммы в копейках', () => {
  const months = monthlyCashFlow([
    { booked_at: '2025-12-31T20:00:00', direction: 'in', amount: 0.3, category: 'revenue', category_title: 'Выручка' },
    { booked_at: '2025-12-31T21:00:00', direction: 'out', amount: 0.1, category: 'expense', category_title: 'Расход' },
    { booked_at: '2025-12-31T22:00:00', direction: 'out', amount: 0.2, category: 'expense', category_title: 'Расход' },
    { booked_at: '2026-01-03T09:00:00', direction: 'out', amount: 150, category: 'own_transfer', category_title: 'Перевод' },
    { booked_at: '2026-02-01T10:00:00', direction: 'in', amount: 1, category: 'revenue', category_title: 'Выручка' },
  ]);
  expect(months.map((month) => month.key)).toEqual([
    '2025-09', '2025-10', '2025-11', '2025-12', '2026-01', '2026-02',
  ]);
  expect(months[3]).toMatchObject({
    income: 0.3, outflow: 0.3, net: 0, count: 3, categories: [{ label: 'Расход', amount: 0.3 }],
  });
  expect(months[4]).toMatchObject({ income: 0, outflow: 0, count: 0 });
});
