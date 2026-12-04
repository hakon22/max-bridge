import { Lottie } from 'lottie-react';
import { useEffect, useState } from 'react';

import { authHeaders } from '@/api';
import { VoiceNote } from '@/components/VoiceNote';
import { durationLabel } from '@/format';
import { mediaMissed, rememberMediaMiss, useAuthedBlob } from '@/hooks/useAuthedBlob';

const missingLottie = new Set<string>();
const lottieLoads = new Map<string, Promise<object | null>>();

/**
 * Один запрос Lottie на адрес, даже если пузырь смонтировался дважды.
 *
 * @param path - Адрес роли lottie.
 * @returns JSON анимации или null, если файла нет.
 */
const loadLottie = (path: string): Promise<object | null> => {
  if (mediaMissed(path) || missingLottie.has(path)) {
    return Promise.resolve(null);
  }
  const pending = lottieLoads.get(path);
  if (pending) {
    return pending;
  }
  const request = fetch(path, { headers: authHeaders() })
    .then(async response => {
      if (response.status === 404) {
        rememberMediaMiss(path);
        missingLottie.add(path);
        return null;
      }
      if (!response.ok) {
        return null;
      }
      const json: unknown = await response.json();
      if (json && typeof json === 'object') {
        return json;
      }
      missingLottie.add(path);
      return null;
    })
    .catch(() => null);
  lottieLoads.set(path, request);
  return request;
};

/** Картинка, ролик, стикер или голосовое. Грузится с подписью Telegram. */
export const AuthedMedia = ({
  path,
  kind,
  durationMs,
  lottie,
  poster,
  wave,
  onOpen,
}: {
  path: string;
  kind: string;
  durationMs: number | null;
  lottie: boolean;
  poster: boolean;
  wave?: string | null;
  onOpen: () => void;
}) => {
  if (kind === 'voice' || kind === 'audio') {
    return <VoiceNote path={path} durationMs={durationMs} wave={wave} />;
  }
  if (kind === 'sticker') {
    return <Sticker path={path} lottie={lottie} />;
  }
  if (kind === 'video') {
    return (
      <VideoNote
        path={path}
        poster={poster}
        durationMs={durationMs}
        onOpen={onOpen}
      />
    );
  }
  return <Picture path={path} onOpen={onOpen} />;
};

/** Фото. Нажатие открывает просмотр. */
const Picture = ({ path, onOpen }: { path: string; onOpen: () => void; }) => {
  const src = useAuthedBlob(path);
  if (!src) {
    return <span className="media-pending">загрузка</span>;
  }
  return <img className="bubble-media" src={src} alt="" onClick={onOpen} />;
};

/**
 * Видео сначала показывает кадр и длительность.
 * Само видео берётся по адресу API: браузер шлёт Range, так ролик играет на iPhone.
 */
const VideoNote = ({
  path,
  poster,
  durationMs,
  onOpen,
}: {
  path: string;
  poster: boolean;
  durationMs: number | null;
  onOpen: () => void;
}) => {
  const posterSrc = useAuthedBlob(poster ? `${path}?role=poster` : null);
  return (
    <button type="button" className="video-card" onClick={onOpen}>
      {posterSrc ? (
        <img src={posterSrc} alt="" />
      ) : (
        <span className="video-fallback" />
      )}
      <span className="video-play">▶</span>
      {durationMs ? (
        <span className="video-time">{durationLabel(durationMs)}</span>
      ) : null}
    </button>
  );
};

/** Стикер: картинка или Lottie. Если анимация не пришла, остаётся статичный кадр. */
const Sticker = ({ path, lottie }: { path: string; lottie: boolean; }) => {
  const lottiePath = `${path}?role=lottie`;
  const alreadyMissing = missingLottie.has(lottiePath);
  const still = useAuthedBlob(lottie && !alreadyMissing ? null : path);
  const [data, setData] = useState<object | null>(null);
  const [failed, setFailed] = useState(alreadyMissing);
  useEffect(() => {
    if (!lottie || missingLottie.has(lottiePath)) {
      return;
    }
    let cancelled = false;
    loadLottie(lottiePath).then(json => {
      if (cancelled) {
        return;
      }
      if (json) {
        setData(json);
      } else {
        setFailed(true);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [lottie, lottiePath]);
  const fallback = useAuthedBlob(lottie && failed ? path : null);
  if (data) {
    return <Lottie className="sticker" src={data} loop autoplay />;
  }
  const src = still || fallback;
  if (!src) {
    return <span className="media-pending">стикер</span>;
  }
  return <img className="sticker" src={src} alt="" />;
};
