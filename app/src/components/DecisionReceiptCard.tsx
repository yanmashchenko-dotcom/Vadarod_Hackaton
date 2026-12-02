import { StyleSheet, Text, View } from 'react-native';

import type { DecisionReceipt } from '../api/types';
import { formatBYN, formatDateTime } from '../lib/format';
import { colors, typography } from '../theme';
import { ChamferCard } from './ChamferCard';
import { SectionLabel, Tag } from './Labels';

export function DecisionReceiptCard({ receipt }: { receipt: DecisionReceipt }) {
  return (
    <ChamferCard>
      <View style={styles.head}>
        <SectionLabel>{'Чек решения №' + receipt.payment_id}</SectionLabel>
        <Tag label="Исполнено" tone="success" />
      </View>
      <Text style={styles.amount}>{formatBYN(receipt.amount)}</Text>
      <Text style={styles.detail}>{receipt.counterparty} · {receipt.purpose}</Text>
      <Text style={styles.detail}>
        {receipt.transaction_ids && receipt.transaction_ids.length > 1
          ? 'Операции №' + receipt.transaction_ids.join(', ')
          : 'Операция №' + receipt.transaction_id} · {formatDateTime(receipt.executed_at)}
      </Text>
      <Text style={styles.label}>Что попросил пользователь</Text>
      <Text style={styles.detail}>{receipt.request}</Text>
      <Text style={styles.label}>Что сделал RISK</Text>
      {receipt.steps.map((step, index) => <Text style={styles.detail} key={index}>• {step}</Text>)}
      <Text style={styles.label}>Почему выбрано это решение</Text>
      <Text style={styles.detail}>{receipt.reason}</Text>
    </ChamferCard>
  );
}

const styles = StyleSheet.create({
  head: { flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'space-between', alignItems: 'center', gap: 8 },
  amount: { ...typography.number, color: colors.success },
  label: { ...typography.label, color: colors.text, marginTop: 8 },
  detail: { ...typography.small, color: colors.textMuted },
});
