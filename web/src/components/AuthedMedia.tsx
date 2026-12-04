import {useEffect, useState} from "react";
import Lottie from "lottie-react";

import {authHeaders} from "../api";
import {durationLabel} from "../format";
import {useAuthedBlob} from "../hooks/useAuthedBlob";

/** Картинка, ролик или голосовое. Грузится с подписью Telegram. */
export function AuthedMedia({
  path,
  kind,
  durationMs,
  lottie,
  onOpen,
}: {
  path: string;
  kind: string;
  durationMs: number | null;
  lottie: boolean;
  onOpen: () => void;
}) {
  if (kind === "voice" || kind === "audio") {
    return <VoiceNote path={path} durationMs={durationMs} />;
  }
  if (kind === "sticker" && lottie) return <Sticker path={`${path}?role=lottie`} />;
  return <Picture path={path} kind={kind} onOpen={onOpen} />;
}

/** Фото или видео. Нажатие открывает просмотр. */
function Picture({path, kind, onOpen}: {path: string; kind: string; onOpen: () => void}) {
  const src = useAuthedBlob(path);
  if (!src) return <span className="media-pending">загрузка</span>;
  if (kind === "video") {
    return <video className="bubble-media" src={src} playsInline onClick={onOpen} />;
  }
  return <img className="bubble-media" src={src} alt="" onClick={onOpen} />;
}

/** Стикер Lottie. JSON тоже идёт через прокси. */
function Sticker({path}: {path: string}) {
  const [data, setData] = useState<object | null>(null);
  useEffect(() => {
    let cancelled = false;
    if (path.startsWith("data:")) return;
    fetch(path, {headers: authHeaders()})
      .then((response) => (response.ok ? response.json() : null))
      .then((json) => {
        if (!cancelled) setData(json);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [path]);
  if (!data) return <span className="media-pending">стикер</span>;
  return <Lottie className="sticker" animationData={data} loop />;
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

