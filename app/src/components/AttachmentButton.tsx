import { File, Paths } from 'expo-file-system';
import { isAvailableAsync, shareAsync } from 'expo-sharing';
import { useState } from 'react';
import { Platform, Text, View } from 'react-native';

import type { ChatAttachment } from '../api/types';
import { colors, typography } from '../theme';
import { Button } from './Button';

export function AttachmentButton({ file }: { file: ChatAttachment }) {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(false);

  const download = async () => {
    setLoading(true);
    setError(false);
    try {
      if (Platform.OS === 'web') {
        const link = document.createElement('a');
        link.download = file.filename;
        link.href = `data:${file.mime_type};base64,${file.base64}`;
        document.body.appendChild(link);
        link.click();
        link.remove();
        return;
      }

      if (!await isAvailableAsync()) throw new Error('Sharing unavailable');
      const output = new File(Paths.cache, file.filename);
      await output.write(file.base64, { encoding: 'base64' });
      await shareAsync(output.uri, { mimeType: file.mime_type, UTI: 'org.openxmlformats.wordprocessingml.document' });
    } catch {
      setError(true);
    } finally {
      setLoading(false);
    }
  };

  return (
    <View style={{ alignSelf: 'flex-start', gap: 6 }}>
      <Button label={file.title} icon="download-outline" variant="secondary" loading={loading} onPress={download} />
      {error && <Text style={[typography.small, { color: colors.danger }]} accessibilityRole="alert">Не удалось сохранить файл. Попробуй ещё раз.</Text>}
    </View>
  );
}
