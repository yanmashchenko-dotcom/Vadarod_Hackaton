import type { Transaction } from '../api/types';

type CashFlowTransaction = Pick<Transaction, 'booked_at' | 'direction' | 'amount' | 'category' | 'category_title'>;

export function monthlyCashFlow(transactions: CashFlowTransaction[]) {
  const relevant = transactions.filter((tx) => tx.category !== 'own_transfer');
  const latest = relevant.reduce((key, tx) => {
    const month = tx.booked_at.slice(0, 7);
    return month > key ? month : key;
  }, '');
  if (!latest) return [];

  const [year, month] = latest.split('-').map(Number);
  const months = Array.from({ length: 6 }, (_, index) => {
    const date = new Date(Date.UTC(year, month - 6 + index, 1));
    return {
      key: date.toISOString().slice(0, 7),
      income: 0,
      outflow: 0,
      count: 0,
      categories: new Map<string, number>(),
    };
  });

  for (const tx of relevant) {
    const period = months.find((entry) => entry.key === tx.booked_at.slice(0, 7));
    if (!period) continue;
    const amount = Math.round(tx.amount * 100);
    period.count += 1;
    if (tx.direction === 'in') {
      period.income += amount;
    } else {
      period.outflow += amount;
      const label = tx.category_title || 'Без категории';
      period.categories.set(label, (period.categories.get(label) ?? 0) + amount);
    }
  }

  return months.map((entry) => ({
    key: entry.key,
    income: entry.income / 100,
    outflow: entry.outflow / 100,
    net: (entry.income - entry.outflow) / 100,
    count: entry.count,
    categories: [...entry.categories]
      .sort((a, b) => b[1] - a[1])
      .map(([label, amount]) => ({ label, amount: amount / 100 })),
  }));
}
