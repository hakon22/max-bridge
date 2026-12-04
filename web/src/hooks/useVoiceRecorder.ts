import {useRef, useState} from "react";

/** Кусок записи: blob и сколько он длился. */
export interface VoiceTake {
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
  const recorder = useRef<MediaRecorder | null>(null);
  const chunks = useRef<Blob[]>([]);
  const started = useRef(0);
  const timer = useRef(0);

  /** Просит микрофон и начинает запись. */
  async function start(): Promise<boolean> {
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") return false;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({audio: true});
      const mime = MediaRecorder.isTypeSupported("audio/ogg;codecs=opus")
        ? "audio/ogg;codecs=opus"
        : MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
          ? "audio/webm;codecs=opus"
          : "";
      const media = mime ? new MediaRecorder(stream, {mimeType: mime}) : new MediaRecorder(stream);
      chunks.current = [];
      media.ondataavailable = (event) => {
        if (event.data.size > 0) chunks.current.push(event.data);
      };
      media.start();
      recorder.current = media;
      started.current = Date.now();
      setElapsed(0);
      setRecording(true);
      timer.current = window.setInterval(() => setElapsed(Date.now() - started.current), 200);
      return true;
    } catch {
      return false;
    }
  }

  /** Останавливает запись и собирает blob. null, если писать было нечего. */
  function stop(): Promise<VoiceTake | null> {
    const media = recorder.current;
    window.clearInterval(timer.current);
    setRecording(false);
    if (!media) return Promise.resolve(null);
    return new Promise((resolve) => {
      media.onstop = () => {
        media.stream.getTracks().forEach((track) => track.stop());
        const blob = new Blob(chunks.current, {type: media.mimeType || "audio/webm"});
        recorder.current = null;
        if (blob.size === 0) {
          resolve(null);
          return;
        }
        resolve({blob, durationMs: Date.now() - started.current});
      };
      media.stop();
    });
  }

  /** Выбрасывает запись и отпускает микрофон. */
  function cancel(): void {
    const media = recorder.current;
    window.clearInterval(timer.current);
    setRecording(false);
    if (!media) return;
    media.onstop = () => media.stream.getTracks().forEach((track) => track.stop());
    media.stop();
    recorder.current = null;
  }

  return {recording, elapsed, start, stop, cancel};
}
