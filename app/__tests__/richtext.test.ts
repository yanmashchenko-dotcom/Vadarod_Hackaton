import { splitInline } from '../src/components/RichText';

describe('splitInline', () => {
  it('разбирает жирный и код, убирая разметку', () => {
    expect(splitInline('Вызвал `get_balance` и **проверил** остаток')).toEqual([
      { kind: 'text', text: 'Вызвал ' },
      { kind: 'code', text: 'get_balance' },
      { kind: 'text', text: ' и ' },
      { kind: 'bold', text: 'проверил' },
      { kind: 'text', text: ' остаток' },
    ]);
  });
  it('оставляет одиночные символы как текст', () => {
    expect(splitInline('a * b ` c')).toEqual([{ kind: 'text', text: 'a * b ` c' }]);
  });
});
