import { lazy, Suspense, useCallback, useEffect, useState } from 'react';

import { authHeaders } from '@/api';
import { VoiceNote } from '@/components/VoiceNote';
import { durationLabel } from '@/format';
import { mediaMissed, rememberMediaMiss, useVisibleMedia } from '@/hooks/useAuthedBlob';
import { useInView } from '@/hooks/useInView';
import { frameBounds, frameRatio } from '@/mediaFrame';

const LottiePlayer = lazy(() =>
  import('lottie-react').then(module => ({ default: module.Lottie })),
);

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

/** Картинка, ролик, стикер или голосовое. Файл грузится, только когда пузырь на экране. */
export const AuthedMedia = ({
  path,
  kind,
  durationMs,
  lottie,
  poster,
  wave,
  width,
  height,
  onOpen,
}: {
  path: string;
  kind: string;
  durationMs: number | null;
  lottie: boolean;
  poster: boolean;
  wave?: string | null;
  width: number | null;
  height: number | null;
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
  return (
    <Picture
      path={path}
      width={width}
      height={height}
      onOpen={onOpen}
    />
  );
};

/** Фото. Нажатие открывает просмотр. Вне экрана адрес снимается. */
const Picture = ({
  path,
  width,
  height,
  onOpen,
}: {
  path: string;
  width: number | null;
  height: number | null;
  onOpen: () => void;
}) => {
  const media = useVisibleMedia(path);
  const bounds = frameBounds(width, height);
  const ratio = frameRatio(width, height);
  const slotStyle = bounds
    ? { width: `${bounds.width}px`, height: `${bounds.height}px` }
    : ratio
      ? {
        aspectRatio: ratio,
        minWidth: '96px',
        maxWidth: '100%',
        maxHeight: '320px',
      }
      : { minWidth: '96px', minHeight: '96px' };
  return (
    <span
      ref={media.ref}
      className="media-slot"
      style={slotStyle}
    >
      {media.src ? (
        <img
          className="bubble-media"
          src={media.src}
          alt=""
          decoding="async"
          width={bounds?.width}
          height={bounds?.height}
          onClick={onOpen}
          onError={media.failed}
        />
      ) : media.broken ? (
        <span className="media-pending media-error">не загрузилось</span>
      ) : (
        <span className="media-pending">загрузка</span>
      )}
    </span>
  );
};

/**
 * Видео в ленте — только кадр. Сам ролик один, в просмотре, и не буферизуется заранее.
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
  const media = useVisibleMedia(poster ? `${path}?role=poster` : null);
  return (
    <button
      ref={media.ref}
      type="button"
      className="video-card"
      onClick={onOpen}
    >
      {media.src ? (
        <img src={media.src} alt="" decoding="async" onError={media.failed} />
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

/** Стикер: картинка или Lottie. Вне экрана плеер уничтожается, JSON остаётся. */
const Sticker = ({ path, lottie }: { path: string; lottie: boolean; }) => {
  const { ref: viewRef, visible } = useInView<HTMLSpanElement>();
  const lottiePath = `${path}?role=lottie`;
  const alreadyMissing = missingLottie.has(lottiePath);
  const [data, setData] = useState<object | null>(null);
  const [failed, setFailed] = useState(alreadyMissing);
  const { ref: stillRef, src: stillSrc, failed: stillFailed } = useVisibleMedia(
    !lottie || failed ? path : null,
  );
  const setNode = useCallback(
    (node: HTMLSpanElement | null) => {
      viewRef(node);
      stillRef(node);
    },
    [stillRef, viewRef],
  );

  useEffect(() => {
    if (!lottie || !visible || failed || missingLottie.has(lottiePath)) {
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
  }, [failed, lottie, lottiePath, visible]);

  const showLottie = data !== null && visible && !failed;
  return (
    <span ref={setNode} className="sticker-slot">
      {showLottie ? (
        <Suspense fallback={<span className="sticker" />}>
          <span data-lottie="">
            <LottiePlayer className="sticker" src={data} loop autoplay />
          </span>
        </Suspense>
      ) : null}
      {!showLottie && stillSrc ? (
        <img
          className="sticker"
          src={stillSrc}
          alt=""
          decoding="async"
          onError={stillFailed}
        />
      ) : null}
      {!showLottie && !stillSrc ? <span className="media-pending">стикер</span> : null}
    </span>
  );
};
