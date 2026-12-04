import {useAuthedBlob} from "../hooks/useAuthedBlob";
import type {Attachment} from "../types";

/** Полноэкранный просмотр фото или видео. Закрывается кнопкой и «назад». */
export function MediaViewer({attachment, onClose}: {attachment: Attachment; onClose: () => void}) {
  const src = useAuthedBlob(attachment.path);
  return (
    <div className="viewer" onClick={onClose}>
      <button type="button" className="viewer-close" onClick={onClose}>
        закрыть
      </button>
      {src && attachment.kind === "video" ? (
        <video src={src} controls autoPlay playsInline onClick={(event) => event.stopPropagation()} />
      ) : null}
      {src && attachment.kind !== "video" ? <img src={src} alt="" /> : null}
    </div>
  );
}
