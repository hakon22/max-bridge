import {Lottie} from "lottie-react";
import {useEffect, useState} from "react";

import {authHeaders} from "../api";
import {durationLabel} from "../format";
import {useAuthedBlob} from "../hooks/useAuthedBlob";

/** Картинка, ролик, стикер или голосовое. Грузится с подписью Telegram. */
export function AuthedMedia({
  path,
  kind,
  durationMs,
  lottie,
  poster,
  onOpen,
}: {
  path: string;
  kind: string;
  durationMs: number | null;
  lottie: boolean;
  poster: boolean;
  onOpen: () => void;
}) {
  if (kind === "voice" || kind === "audio") {
    return <VoiceNote path={path} durationMs={durationMs} />;
  }
  if (kind === "sticker") {
    return <Sticker path={path} lottie={lottie} />;
  }
  if (kind === "video") {
    return <VideoNote path={path} poster={poster} durationMs={durationMs} onOpen={onOpen} />;
  }
  return <Picture path={path} onOpen={onOpen} />;
}

/** Фото. Нажатие открывает просмотр. */
function Picture({path, onOpen}: {path: string; onOpen: () => void}) {
  const src = useAuthedBlob(path);
  if (!src) return <span className="media-pending">загрузка</span>;
  return <img className="bubble-media" src={src} alt="" onClick={onOpen} />;
}

/**
 * Видео сначала показывает кадр и длительность.
 * Само видео берётся по адресу API: браузер шлёт Range, так ролик играет на iPhone.
 */
function VideoNote({
  path,
  poster,
  durationMs,
  onOpen,
}: {
  path: string;
  poster: boolean;
  durationMs: number | null;
  onOpen: () => void;
}) {
  const posterSrc = useAuthedBlob(poster ? `${path}?role=poster` : null);
  return (
    <button type="button" className="video-card" onClick={onOpen}>
      {posterSrc ? <img src={posterSrc} alt="" /> : <span className="video-fallback" />}
      <span className="video-play">▶</span>
      {durationMs ? <span className="video-time">{durationLabel(durationMs)}</span> : null}
    </button>
  );
}

/** Стикер: картинка или Lottie. Если анимация не пришла, остаётся статичный кадр. */
function Sticker({path, lottie}: {path: string; lottie: boolean}) {
  const still = useAuthedBlob(lottie ? null : path);
  const [data, setData] = useState<object | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!lottie) return;
    let cancelled = false;
    fetch(`${path}?role=lottie`, {headers: authHeaders()})
      .then((response) => (response.ok ? response.json() : null))
      .then((json) => {
        if (cancelled) return;
        if (json) setData(json);
        else setFailed(true);
      })
      .catch(() => {
        if (!cancelled) setFailed(true);
      });
    return () => {
      cancelled = true;
    };
  }, [lottie, path]);
  const fallback = useAuthedBlob(lottie && failed ? path : null);
  if (data) return <Lottie className="sticker" src={data} loop autoplay />;
  const src = still || fallback;
  if (!src) return <span className="media-pending">стикер</span>;
  return <img className="sticker" src={src} alt="" />;
}

/** Голосовое: кнопка и длительность, без наведения. */
function VoiceNote({path, durationMs}: {path: string; durationMs: number | null}) {
  const src = useAuthedBlob(path);
  const [playing, setPlaying] = useState(false);
  if (!src) return <span className="media-pending">голосовое</span>;
  return (
    <span className="voice">
      <button
        type="button"
        className="voice-play"
        onClick={(event) => {
          const audio = event.currentTarget.nextElementSibling as HTMLAudioElement | null;
          if (!audio) return;
          if (audio.paused) void audio.play();
          else audio.pause();
        }}
      >
        {playing ? "пауза" : "слушать"}
      </button>
      <audio
        src={src}
        onPlay={() => setPlaying(true)}
        onPause={() => setPlaying(false)}
        onEnded={() => setPlaying(false)}
      />
      <span>{durationLabel(durationMs)}</span>
    </span>
  );
}
