import {
  AudioModule, RecordingPresets, setAudioModeAsync, useAudioRecorder,
} from 'expo-audio';
import { fetch } from 'expo/fetch';
import { File } from 'expo-file-system';
import { useEffect, useRef, useState } from 'react';

import { API_URL } from '../api/config';

export function useNativeDictation(onText: (text: string) => void, onStatus: (message: string) => void) {
  const recorder = useAudioRecorder(RecordingPresets.HIGH_QUALITY);
  const phase = useRef<'idle' | 'starting' | 'recording' | 'transcribing'>('idle');
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const upload = useRef<AbortController | null>(null);
  const [listening, setListening] = useState(false);
  const [working, setWorking] = useState(false);

  useEffect(() => () => {
    if (timer.current) clearTimeout(timer.current);
    upload.current?.abort();
  }, []);

  const finish = async () => {
    if (phase.current !== 'recording') return;
    phase.current = 'transcribing';
    if (timer.current) clearTimeout(timer.current);
    setListening(false);
    setWorking(true);
    onStatus('Распознаю речь…');
    let file: File | undefined;
    const controller = new AbortController();
    upload.current = controller;
    const deadline = setTimeout(() => controller.abort(), 45_000);
    try {
      await recorder.stop();
      if (!recorder.uri) throw new Error('Запись не сохранилась. Попробуй ещё раз.');
      file = new File(recorder.uri);
      await setAudioModeAsync({ allowsRecording: false });
      const response = await fetch(`${API_URL}/api/dictation`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/octet-stream' },
        body: file,
        signal: controller.signal,
      });
      const result = await response.json();
      if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'Ошибка распознавания.');
      if (result.text?.trim()) {
        onText(result.text.trim());
        onStatus('');
      } else {
        onStatus('Речь не распознана. Попробуй ещё раз.');
      }
    } catch (error) {
      onStatus(error instanceof Error && !controller.signal.aborted
        ? error.message
        : 'Не удалось распознать речь. Попробуй ещё раз.');
    } finally {
      clearTimeout(deadline);
      upload.current = null;
      phase.current = 'idle';
      setWorking(false);
      try {
        if (file?.exists) file.delete();
      } catch {
        // Expo хранит эту запись во временном кеше.
      }
    }
  };

  const toggle = async () => {
    if (phase.current === 'recording') return finish();
    if (phase.current !== 'idle') return;
    phase.current = 'starting';
    setWorking(true);
    try {
      if (!(await AudioModule.requestRecordingPermissionsAsync()).granted) {
        onStatus('Разреши Expo Go доступ к микрофону в настройках телефона.');
        return;
      }
      await setAudioModeAsync({ allowsRecording: true, playsInSilentMode: true });
      await recorder.prepareToRecordAsync();
      recorder.record();
      phase.current = 'recording';
      setListening(true);
      onStatus('Слушаю… Нажми «Готово», когда закончишь.');
      timer.current = setTimeout(() => void finish(), 30_000);
    } catch {
      onStatus('Не удалось начать запись. Проверь доступ к микрофону.');
    } finally {
      if (phase.current === 'starting') phase.current = 'idle';
      setWorking(false);
    }
  };

  return { listening, working, toggle };
}
