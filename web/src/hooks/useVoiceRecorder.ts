import { useRef, useState } from 'react';

/** Кусок записи: blob и сколько он длился. */
export interface VoiceTakeInterface {
  blob: Blob;
  durationMs: number;
}

/**
 * Пишет голосовое через MediaRecorder.
 * Если браузер не даёт микрофон, record() возвращает false.
 */
export function useVoiceRecorder() {
  const [recording, setRecording] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const [bars, setBars] = useState<number[]>([]);
  const recorder = useRef<MediaRecorder | null>(null);
  const chunks = useRef<Blob[]>([]);
  const started = useRef(0);
  const timer = useRef(0);
  const meter = useRef(0);
  const audioContext = useRef<AudioContext | null>(null);
  const sourceNode = useRef<MediaStreamAudioSourceNode | null>(null);

  /** Просит микрофон и начинает запись. Повторный вызов не создаёт второй рекордер. */
  async function start(): Promise<boolean> {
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
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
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
      setElapsed(0);
      setBars([]);
      setRecording(true);
      listen(stream);
      timer.current = window.setInterval(
        () => setElapsed(Date.now() - started.current),
        200,
      );
      return true;
    } catch {
      stopTracks(stream);
      return false;
    }
  }

  /** Один контекст на все удержания. Новый на каждое нажатие на iPhone быстро убивает страницу. */
  function sharedContext(): AudioContext | null {
    const current = audioContext.current;
    if (current && current.state !== 'closed') {
      if (current.state === 'suspended') {
        current.resume().catch(() => undefined);
      }
      return current;
    }
    const Context =
      window.AudioContext ||
      (window as Window & { webkitAudioContext?: typeof AudioContext; })
        .webkitAudioContext;
    if (!Context) {
      return null;
    }
    const created = new Context();
    audioContext.current = created;
    return created;
  }

  /** Рисует уровень микрофона, пока идёт запись. */
  function listen(stream: MediaStream): void {
    const context = sharedContext();
    if (!context) {
      return;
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
      setBars(current => [...current, level].slice(-48));
    }, 80);
  }

  function releaseMeter(): void {
    window.clearInterval(meter.current);
    sourceNode.current?.disconnect();
    sourceNode.current = null;
    const context = audioContext.current;
    if (context && context.state === 'running') {
      context.suspend().catch(() => undefined);
    }
  }

  /** Отпускает микрофон, даже если запись уже остановлена. */
  function stopTracks(stream: MediaStream | null): void {
    stream?.getTracks().forEach(track => {
      try {
        track.stop();
      } catch (error) {
        console.info('[voice] дорожка не остановилась', error);
      }
    });
  }

  /** Останавливает запись и собирает blob. null, если писать было нечего. */
  function stop(): Promise<VoiceTakeInterface | null> {
    const media = recorder.current;
    window.clearInterval(timer.current);
    releaseMeter();
    setRecording(false);
    if (!media || media.state === 'inactive') {
      stopTracks(media?.stream ?? null);
      recorder.current = null;
      return Promise.resolve(null);
    }
    return new Promise(resolve => {
      media.onstop = () => {
        stopTracks(media.stream);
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
        stopTracks(media.stream);
        recorder.current = null;
        resolve(null);
      }
    });
  }

  /** Выбрасывает запись и отпускает микрофон. */
  function cancel(): void {
    const media = recorder.current;
    window.clearInterval(timer.current);
    releaseMeter();
    setRecording(false);
    setBars([]);
    if (!media || media.state === 'inactive') {
      stopTracks(media?.stream ?? null);
      recorder.current = null;
      return;
    }
    try {
      media.onstop = () => {
        stopTracks(media.stream);
      };
      media.stop();
    } catch (error) {
      console.info('[voice] cancel', error);
      stopTracks(media.stream);
    }
    recorder.current = null;
  }

  return { recording, elapsed, bars, start, stop, cancel };
}
