import { avatarColor, initials } from '@/format';
import { useVisibleMedia } from '@/hooks/useAuthedBlob';

/** Кружок чата: фото по cookie сессии или буквы на цветном фоне. Вне экрана адрес снимается. */
export const Avatar = ({
  title,
  chatId,
  hasAvatar,
  version,
  size = 52,
}: {
  title: string;
  chatId: number;
  hasAvatar: boolean;
  version: string;
  size?: number;
}) => {
  const path = hasAvatar
    ? `/api/avatars/chat/${chatId}?v=${encodeURIComponent(version)}`
    : null;
  const media = useVisibleMedia(path);
  const style = { width: size, height: size, background: avatarColor(title) };
  return (
    <span ref={media.ref} className="avatar" style={style}>
      {media.src ? (
        <img src={media.src} alt="" decoding="async" onError={media.failed} />
      ) : (
        initials(title)
      )}
    </span>
  );
};
