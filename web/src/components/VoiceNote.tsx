import { useEffect, useRef, useState } from 'react';

import { runExclusive, sharedAudioContext } from '@/audio';
import { durationLabel } from '@/format';
import { useVisibleMedia } from '@/hooks/useAuthedBlob';

const SPEEDS = [1, 1.5, 2];

/** Голосовое: кнопка, волна, прогресс и скорость. */
export const VoiceNote = ({
  path,
  durationMs,
  wave,
}: {
  path: string;
  durationMs: number | null;
  wave?: string | null;
}) => {
  const media = useVisibleMedia(path);
  const src = media.src;
  const audio = useRef<HTMLAudioElement | null>(null);
  const [playing, setPlaying] = useState(false);
  const [progress, setProgress] = useState(0);
  const [speed, setSpeed] = useState(1);
  const [levels, setLevels] = useState<number[]>(() => {
    const parsed = levelsFromWave(wave);
    return waveHasShape(parsed) ? parsed : [];
  });

  const decoded = useRef('');
  useEffect(() => {
    if (!src || waveHasShape(levels) || decoded.current === src) {
      return;
    }
    decoded.current = src;
    let cancelled = false;
    runExclusive(async () => {
      const next = await decodeLevels(src);
      if (!cancelled && waveHasShape(next)) {
        setLevels(next);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [levels, src]);

  const toggle = (): void => {
    const node = audio.current;
    if (!node) {
      return;
    }
    if (node.paused) {
      node.playbackRate = speed;
      node.play().catch(() => undefined);
    } else {
      node.pause();
    }
  };

  const cycleSpeed = (): void => {
    const next = SPEEDS[(SPEEDS.indexOf(speed) + 1) % SPEEDS.length] ?? 1;
    setSpeed(next);
    if (audio.current) {
      audio.current.playbackRate = next;
    }
  };

  const shown =
    levels.length > 0 ? levels : Array.from({ length: 28 }, () => 0.25);
  const played = Math.round(progress * shown.length);

  return (
    <span
      ref={media.ref}
      className="voice"
      style={{ width: voiceBubbleWidth(durationMs) }}
    >
      <button
        type="button"
        className="voice-play"
        aria-label={playing ? 'пауза' : 'слушать'}
        onClick={toggle}
      >
        {playing ? <PauseGlyph /> : <PlayGlyph />}
      </button>
      <span className="voice-wave" aria-hidden="true">
        {shown.map((level, index) => (
          <i
            key={index}
            className={index < played ? 'on' : ''}
            style={{ height: `${8 + level * 18}px` }}
          />
        ))}
      </span>
      <button type="button" className="voice-speed" onClick={cycleSpeed}>
        {speed}×
      </button>
      <span className="voice-time">{durationLabel(durationMs)}</span>
      {src ? (
        <audio
          ref={audio}
          src={src}
          preload="none"
          onPlay={() => setPlaying(true)}
          onPause={() => setPlaying(false)}
          onEnded={() => {
            setPlaying(false);
            setProgress(0);
          }}
          onTimeUpdate={event => {
            const node = event.currentTarget;
            if (node.duration) {
              setProgress(node.currentTime / node.duration);
            }
          }}
        />
      ) : null}
    </span>
  );
};

/**
 * Ширина пузыря растёт с длительностью: от 200px до 75% экрана.
 *
 * @param durationMs - Длительность записи.
 * @returns Ширина в пикселях.
 */
const voiceBubbleWidth = (durationMs: number | null): number => {
  const seconds = Math.min(30, Math.max(0, (durationMs ?? 0) / 1000));
  const max = Math.round(Math.min(window.innerWidth * 0.75, 360));
  const min = Math.min(200, max);
  return Math.round(min + ((max - min) * seconds) / 30);
};

/**
 * Волна с различимым рельефом. Почти ровный ряд считается пустым.
 *
 * @param levels - Столбики от 0 до 1.
 * @returns true, если перепад больше порога.
 */
const waveHasShape = (levels: number[]): boolean => {
  if (levels.length < 8) {
    return false;
  }
  return Math.max(...levels) - Math.min(...levels) > 0.2;
};

/** Делит строку wave на столбики от 0 до 1. */
const levelsFromWave = (wave: string | null | undefined): number[] => {
  if (!wave) {
    return [];
  }
  if (wave.includes(',')) {
    const numbers = wave
      .split(',')
      .map(part => Number(part))
      .filter(value => Number.isFinite(value));
    return resample(numbers, 28);
  }
  try {
    const binary = atob(wave);
    const bytes = Array.from(binary, char => char.charCodeAt(0));
    return resample(bytes, 28);
  } catch {
    return [];
  }
};

/** Считает амплитуду по файлу, если MAX волну не прислал. */
const decodeLevels = async (src: string): Promise<number[]> => {
  try {
    const response = await fetch(src);
    const bytes = await response.arrayBuffer();
    const context = sharedAudioContext();
    if (!context) {
      return [];
    }
    const buffer = await context.decodeAudioData(bytes.slice(0));
    const channel = buffer.getChannelData(0);
    const step = Math.max(1, Math.floor(channel.length / 28));
    const peaks: number[] = [];
    for (let index = 0; index < 28; index += 1) {
      let energy = 0;
      let count = 0;
      const start = index * step;
      for (
        let offset = 0;
        offset < step && start + offset < channel.length;
        offset += 1
      ) {
        const sample = channel[start + offset] ?? 0;
        energy += sample * sample;
        count += 1;
      }
      peaks.push(Math.sqrt(energy / Math.max(count, 1)));
    }
    const top = Math.max(...peaks, 0.01);
    return peaks.map(value => value / top);
  } catch {
    return [];
  }
};

/** Треугольник. Сдвиг вправо в стилях совмещает оптический центр с кругом. */
const PlayGlyph = () => (
  <svg className="voice-glyph play" viewBox="0 0 24 24" aria-hidden="true">
    <path fill="currentColor" d="M9 7.2v9.6l7.4-4.8L9 7.2z" />
  </svg>
);

/** Две полоски паузы по центру круглой кнопки. */
const PauseGlyph = () => (
  <svg className="voice-glyph" viewBox="0 0 24 24" aria-hidden="true">
    <path fill="currentColor" d="M8 6.5h2.6v11H8zm5.4 0H16v11h-2.6z" />
  </svg>
);

/** Сжимает ряд чисел до нужного числа столбиков. */
const resample = (values: number[], count: number): number[] => {
  if (values.length === 0) {
    return [];
  }
  const top = Math.max(...values.map(value => Math.abs(value)), 1);
  const result: number[] = [];
  for (let index = 0; index < count; index += 1) {
    const at = Math.floor((index / count) * values.length);
    result.push(Math.min(1, Math.abs(values[at] ?? 0) / top));
  }
  return result;
};
