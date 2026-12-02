import { router } from 'expo-router';
import { Ionicons } from '@expo/vector-icons';
import { useEffect, useState } from 'react';
import { KeyboardAvoidingView, Platform, Pressable, StyleSheet, Text, TextInput, View } from 'react-native';

import { api } from '../api/client';
import { Button } from '../components/Button';
import { ChamferCard } from '../components/ChamferCard';
import { OutlineTitle } from '../components/OutlineTitle';
import { Screen } from '../components/Screen';
import { CURRENCIES, exchangeRateLabel } from '../lib/displayCurrency';
import { DEFAULT_PROFILE, loadProfile, saveProfile } from '../store/profile';
import { useApi } from '../lib/useApi';
import { colors, fonts, radii, spacing, typography } from '../theme';

export default function ProfileScreen() {
  const meta = useApi(() => api.meta(), []);
  const [profile, setProfile] = useState(DEFAULT_PROFILE);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [feedback, setFeedback] = useState<{ text: string; error: boolean } | null>(null);

  useEffect(() => {
    let active = true;
    void loadProfile().then((saved) => {
      if (active) setProfile(saved);
    }).catch(() => {
      if (active) setFeedback({ text: 'Не удалось загрузить сохранённые настройки.', error: true });
    }).finally(() => {
      if (active) setLoading(false);
    });
    return () => { active = false; };
  }, []);

  const update = (patch: Partial<typeof DEFAULT_PROFILE>) => {
    setFeedback(null);
    setProfile((current) => ({ ...current, ...patch }));
  };

  const save = async () => {
    const phone = profile.phone.replace(/[\s()-]/g, '');
    const email = profile.email.trim();
    if (phone && !/^\+[1-9][0-9]{7,14}$/.test(phone)) {
      setFeedback({ text: 'Введи номер с кодом страны, например +375 29 123 45 67.', error: true });
      return;
    }
    if (email && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
      setFeedback({ text: 'Проверь адрес электронной почты.', error: true });
      return;
    }
    setSaving(true);
    const next = { ...profile, phone, email };
    try {
      await saveProfile(next);
      setProfile(next);
      setFeedback({ text: 'Настройки сохранены на этом устройстве.', error: false });
    } catch {
      setFeedback({ text: 'Не удалось сохранить настройки. Попробуй ещё раз.', error: true });
    } finally {
      setSaving(false);
    }
  };

  const editable = !loading && !saving;
  const channels = meta.data?.otp_channels.map((channel) => (
    channel === 'email' ? 'Почта' : channel === 'telegram' ? 'Telegram' : channel === 'sms' ? 'SMS' : channel
  ));

  return (
    <KeyboardAvoidingView style={styles.screen} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
      <Screen maxWidth={640}>
        <Button
          label="Назад"
          icon="arrow-back-outline"
          variant="secondary"
          style={styles.back}
          onPress={() => router.canGoBack() ? router.back() : router.replace('/chat')}
        />
        <OutlineTitle solid="Личный" outline="кабинет" />
        <ChamferCard hatch={false}>
          <View style={styles.identity}>
            <View style={styles.avatar}>
              <Ionicons name="person-outline" size={24} color={colors.petalRouge} />
            </View>
            <View style={styles.identityText}>
              <Text style={styles.name}>{meta.data?.owner_name || 'Профиль RISK'}</Text>
              <Text style={styles.muted}>Индивидуальный предприниматель</Text>
            </View>
          </View>
          {meta.data && (
            <View style={styles.details}>
              <Detail label="Налоговый режим" value={meta.data.tax.regime_title} />
              <Detail label="Валюта счёта" value={meta.data.currency} />
              <Detail label="Подтверждение платежей" value={channels?.join(', ') || 'Не настроено'} />
            </View>
          )}
          {meta.error && <Text style={styles.muted} onPress={meta.reload}>Данные банка недоступны. Повторить</Text>}
        </ChamferCard>

        <View style={styles.card}>
          <Text style={styles.sectionTitle} accessibilityRole="header">Контакты</Text>
          <View style={styles.field}>
            <Text style={styles.label}>Номер телефона</Text>
            <TextInput
              style={styles.input} value={profile.phone} editable={editable}
              onChangeText={(phone) => update({ phone })} accessibilityLabel="Номер телефона"
              placeholder="+375 29 123 45 67" placeholderTextColor={colors.textFaint}
              keyboardType="phone-pad" autoComplete="tel" maxLength={24}
            />
          </View>
          <View style={styles.field}>
            <Text style={styles.label}>Электронная почта</Text>
            <TextInput
              style={styles.input} value={profile.email} editable={editable}
              onChangeText={(email) => update({ email })} accessibilityLabel="Электронная почта"
              placeholder="name@example.com" placeholderTextColor={colors.textFaint}
              keyboardType="email-address" autoComplete="email" autoCapitalize="none" autoCorrect={false} maxLength={254}
            />
          </View>
          <Text style={styles.muted}>Контакты хранятся на этом устройстве. Каналы подтверждения настраиваются отдельно.</Text>
        </View>

        <View style={styles.card}>
          <Text style={styles.sectionTitle} accessibilityRole="header">Предпочитаемая валюта</Text>
          <View style={styles.currencies} accessibilityRole="radiogroup">
            {CURRENCIES.map((currency) => {
              const selected = profile.currency === currency;
              return (
                <Pressable
                  key={currency} disabled={!editable} onPress={() => update({ currency })}
                  style={[styles.option, selected && styles.selected]} accessibilityRole="radio"
                  accessibilityState={{ checked: selected, disabled: !editable }}
                >
                  <Text style={[styles.optionText, selected && styles.selectedText]}>{currency}</Text>
                </Pressable>
              );
            })}
          </View>
          <Text style={styles.muted}>{exchangeRateLabel(profile.currency) ?? 'Суммы отображаются в белорусских рублях.'}</Text>
        </View>

        <Button label="Сохранить настройки" icon="checkmark-outline" disabled={!editable} loading={saving} onPress={save} />
        {feedback && (
          <Text style={[styles.muted, { color: feedback.error ? colors.danger : colors.success }]} accessibilityLiveRegion="polite">
            {feedback.text}
          </Text>
        )}
      </Screen>
    </KeyboardAvoidingView>
  );
}

function Detail({ label, value }: { label: string; value: string }) {
  return (
    <View style={styles.detail}>
      <Text style={styles.muted}>{label}</Text>
      <Text style={styles.label}>{value}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1 },
  back: { alignSelf: 'flex-start' },
  identity: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  identityText: { flex: 1 },
  avatar: { width: 48, height: 48, alignItems: 'center', justifyContent: 'center', borderRadius: radii.lg, backgroundColor: colors.surfaceRaised, borderWidth: 1, borderColor: colors.borderStrong },
  name: { ...typography.title, color: colors.text },
  muted: { ...typography.small, color: colors.textMuted },
  details: { marginTop: spacing.md, gap: spacing.sm },
  detail: { borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: colors.border, paddingTop: spacing.xs, gap: 2 },
  card: { backgroundColor: colors.surface, borderRadius: radii.md, borderWidth: 1, borderColor: colors.border, padding: spacing.md, gap: spacing.sm },
  sectionTitle: { ...typography.bodyStrong, color: colors.text, fontSize: 17 },
  field: { gap: 5 },
  label: { ...typography.bodyStrong, color: colors.text },
  input: { ...typography.body, minHeight: 46, borderWidth: 1, borderColor: colors.border, borderRadius: radii.sm, paddingHorizontal: spacing.sm, color: colors.text, backgroundColor: colors.bgDeep },
  currencies: { flexDirection: 'row', flexWrap: 'wrap', gap: 6 },
  option: { flex: 1, minWidth: 58, minHeight: 42, borderRadius: radii.pill, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: colors.border, backgroundColor: colors.bgDeep },
  selected: { backgroundColor: colors.vintageGrape, borderColor: colors.petalRouge },
  optionText: { ...typography.small, color: colors.textMuted },
  selectedText: { color: colors.text, fontFamily: fonts.bold },
});
