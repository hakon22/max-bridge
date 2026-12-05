import { useCallback, useEffect, useRef, useState, type RefCallback } from 'react';

import { openMicrophone, releaseMicrophone, sharedAudioContext, suspendAudio } from '@/audio';

/** Кусок записи: blob и сколько он длился. */
export interface VoiceTakeInterface {
  blob: Blob;
  durationMs: number;
}

/**
 * Пишет голосовое через MediaRecorder.
 * Если браузер не даёт микрофон, record() возвращает false.
 * Уровень рисуется на canvas, без перерисовки React на каждый кадр.
 */
export const useVoiceRecorder = () => {
  const [recording, setRecording] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const recorder = useRef<MediaRecorder | null>(null);
  const chunks = useRef<Blob[]>([]);
  const started = useRef(0);
  const timer = useRef(0);
  const meter = useRef(0);
  const sourceNode = useRef<MediaStreamAudioSourceNode | null>(null);
  const wave = useRef<HTMLCanvasElement | null>(null);
  const levels = useRef<number[]>([]);

  useEffect(() => {
    return () => {
      window.clearInterval(timer.current);
      window.clearInterval(meter.current);
      releaseMeter();
      const media = recorder.current;
      recorder.current = null;
      if (media && media.state !== 'inactive') {
        try {
          media.onstop = null;
          media.stop();
        } catch (error) {
          console.info('[voice] stop', error);
        }
      }
      releaseMicrophone(media?.stream ?? null);
    };
  }, []);

  const bindWave = useCallback<RefCallback<HTMLCanvasElement>>(node => {
    wave.current = node;
    paint(levels.current);
  }, []);

  /** Просит микрофон и начинает запись. Повторный вызов не создаёт второй рекордер. */
  const start = async (): Promise<boolean> => {
    if (recorder.current) {
      return true;
    }
    if (
      !navigator.mediaDevices?.getUserMedia ||
      typeof MediaRecorder === 'undefined'
    ) {
      return false;
    }
    let stream: MediaStream | null = null;
    try {
      stream = await openMicrophone();
      const mime = MediaRecorder.isTypeSupported('audio/ogg;codecs=opus')
        ? 'audio/ogg;codecs=opus'
        : MediaRecorder.isTypeSupported('audio/webm;codecs=opus')
          ? 'audio/webm;codecs=opus'
          : '';
      const media = mime
        ? new MediaRecorder(stream, { mimeType: mime })
        : new MediaRecorder(stream);
      chunks.current = [];
      media.ondataavailable = event => {
        if (event.data.size > 0) {
          chunks.current.push(event.data);
        }
      };
      media.start();
      recorder.current = media;
      started.current = Date.now();
      levels.current = [];
      setElapsed(0);
      setRecording(true);
      listen(stream);
      timer.current = window.setInterval(
        () => setElapsed(Date.now() - started.current),
        250,
      );
      return true;
    } catch {
      releaseMicrophone(stream);
      return false;
    }
  };

  /** Рисует уровень на canvas, пока идёт запись. */
  const listen = (stream: MediaStream): void => {
    const context = sharedAudioContext();
    if (!context) {
      return;
    }
    if (context.state === 'suspended') {
      context.resume().catch(() => undefined);
    }
    sourceNode.current?.disconnect();
    const source = context.createMediaStreamSource(stream);
    sourceNode.current = source;
    const analyser = context.createAnalyser();
    analyser.fftSize = 256;
    source.connect(analyser);
    const samples = new Uint8Array(analyser.fftSize);
    meter.current = window.setInterval(() => {
      if (!recorder.current) {
        return;
      }
      analyser.getByteTimeDomainData(samples);
      let peak = 0;
      for (const sample of samples) {
        peak = Math.max(peak, Math.abs(sample - 128));
      }
      const level = Math.min(1, peak / 64);
      levels.current = [...levels.current, level].slice(-48);
      paint(levels.current);
    }, 80);
  };

  /**
   * Столбики уровня справа налево. Пустой ряд рисует одну точку.
   *
   * @param bars - Уровни от 0 до 1.
   */
  const paint = (bars: number[]): void => {
    const canvas = wave.current;
    if (!canvas) {
      return;
    }
    const width = canvas.clientWidth;
    const height = canvas.clientHeight || 24;
    if (width === 0) {
      return;
    }
    const ratio = window.devicePixelRatio || 1;
    const pixelWidth = Math.floor(width * ratio);
    const pixelHeight = Math.floor(height * ratio);
    if (canvas.width !== pixelWidth || canvas.height !== pixelHeight) {
      canvas.width = pixelWidth;
      canvas.height = pixelHeight;
    }
    const ctx = canvas.getContext('2d');
    if (!ctx) {
      return;
    }
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, width, height);
    const shown = bars.length > 0 ? bars : [0.2];
    const gap = 2;
    const barWidth = 3;
    let x = Math.max(0, width - shown.length * (barWidth + gap));
    ctx.fillStyle = getComputedStyle(canvas).color || '#888';
    for (const level of shown) {
      const bar = 4 + level * 16;
      ctx.fillRect(x, (height - bar) / 2, barWidth, bar);
      x += barWidth + gap;
    }
  };

  const releaseMeter = (): void => {
    window.clearInterval(meter.current);
    sourceNode.current?.disconnect();
    sourceNode.current = null;
    suspendAudio();
  };

  /** Останавливает запись и собирает blob. null, если писать было нечего. */
  const stop = (): Promise<VoiceTakeInterface | null> => {
    const media = recorder.current;
    window.clearInterval(timer.current);
    releaseMeter();
    setRecording(false);
    if (!media || media.state === 'inactive') {
      releaseMicrophone(media?.stream ?? null);
      recorder.current = null;
      return Promise.resolve(null);
    }
    return new Promise(resolve => {
      media.onstop = () => {
        releaseMicrophone(media.stream);
        const blob = new Blob(chunks.current, {
          type: media.mimeType || 'audio/webm',
        });
        recorder.current = null;
        if (blob.size === 0) {
          resolve(null);
          return;
        }
        resolve({ blob, durationMs: Date.now() - started.current });
      };
      try {
        media.stop();
      } catch (error) {
        console.info('[voice] stop', error);
        releaseMicrophone(media.stream);
        recorder.current = null;
        resolve(null);
      }
    });
  };

  /** Выбрасывает запись и отпускает микрофон. */
  const cancel = (): void => {
    const media = recorder.current;
    window.clearInterval(timer.current);
    releaseMeter();
    levels.current = [];
    paint([]);
    setRecording(false);
    setElapsed(0);
    if (!media || media.state === 'inactive') {
      releaseMicrophone(media?.stream ?? null);
      recorder.current = null;
      return;
    }
    try {
      media.onstop = () => {
        releaseMicrophone(media.stream);
      };
      media.stop();
    } catch (error) {
      console.info('[voice] cancel', error);
      releaseMicrophone(media.stream);
    }
    recorder.current = null;
  };

  return { recording, elapsed, bindWave, start, stop, cancel };
};
