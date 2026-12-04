import {useAuthedBlob} from "../hooks/useAuthedBlob";
import type {Attachment} from "../types";

/** Полноэкранный просмотр фото или видео. Закрывается кнопкой и «назад». */
export function MediaViewer({attachment, onClose}: {attachment: Attachment; onClose: () => void}) {
  const image = useAuthedBlob(attachment.kind === "video" ? null : attachment.path);
  const video = attachment.kind === "video" ? attachment.path : null;
  return (
    <div className="viewer" onClick={onClose}>
      <button type="button" className="viewer-close" onClick={onClose}>
        закрыть
      </button>
      {video ? (
        <video src={video} controls autoPlay playsInline onClick={(event) => event.stopPropagation()} />
      ) : null}
      {image ? <img src={image} alt="" /> : null}
    </div>
  );
}
