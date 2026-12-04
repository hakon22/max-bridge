import type { AttachmentInterface } from '@/types';

/** Полноэкранный просмотр фото или одного видео. Ролик не буферизуется, пока его не открыли. */
export const MediaViewer = ({
  attachment,
  onClose,
}: {
  attachment: AttachmentInterface;
  onClose: () => void;
}) => {
  const image = attachment.kind === 'video' ? null : attachment.path;
  const video = attachment.kind === 'video' ? attachment.path : null;
  return (
    <div className="viewer" onClick={onClose}>
      <button type="button" className="viewer-close" onClick={onClose}>
        закрыть
      </button>
      {video ? (
        <video
          src={video}
          controls
          autoPlay
          playsInline
          preload="none"
          onClick={event => event.stopPropagation()}
        />
      ) : null}
      {image ? <img src={image} alt="" decoding="async" /> : null}
    </div>
  );
};
