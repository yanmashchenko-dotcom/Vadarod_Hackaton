import { Ionicons } from '@expo/vector-icons';
import { StyleSheet, Text, View } from 'react-native';

import type { Transaction } from '../../api/types';
import { formatDisplayAmount } from '../../lib/displayCurrency';
import { useDisplayCurrency } from '../../store/profile';
import { formatBYN, formatDate } from '../../lib/format';
import { colors, fonts, typography } from '../../theme';

export function TransactionSummary({ tx }: { tx: Transaction }) {
  const currency = useDisplayCurrency();
  const incoming = tx.direction === 'in';
  const amount = incoming ? tx.amount : -tx.amount;
  const accent = incoming ? colors.success : colors.petalRouge;

  return (
    <View style={styles.row}>
      <View style={[styles.icon, { backgroundColor: incoming ? 'rgba(91,214,155,0.12)' : 'rgba(255,112,153,0.12)' }]}>
        <Ionicons name={incoming ? 'arrow-down' : 'arrow-up'} size={16} color={accent} />
      </View>
      <View style={{ flex: 1 }}>
        <Text style={styles.name} numberOfLines={1}>{tx.counterparty_name}</Text>
        <Text style={styles.detail} numberOfLines={2}>{tx.purpose}</Text>
        <Text style={styles.detail}>{tx.source}</Text>
      </View>
      <View style={{ alignItems: 'flex-end' }}>
        <Text style={[styles.amount, { color: incoming ? colors.success : colors.text }]}>
          {formatDisplayAmount(amount, currency, { sign: true })}
        </Text>
        {currency !== 'BYN' && <Text style={styles.detail}>{formatBYN(amount, { sign: true })}</Text>}
        <Text style={styles.detail}>{formatDate(tx.booked_at)}</Text>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', gap: 12, alignItems: 'flex-start' },
  icon: { width: 32, height: 32, borderRadius: 16, alignItems: 'center', justifyContent: 'center' },
  name: { fontFamily: fonts.bold, fontSize: 15, color: colors.text },
  detail: { ...typography.small, color: colors.textMuted },
  amount: { fontFamily: fonts.extrabold, fontSize: 15 },
});
