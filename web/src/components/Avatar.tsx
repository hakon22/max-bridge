import { avatarColor, initials } from '@/format';
import { useAuthedBlob } from '@/hooks/useAuthedBlob';

/** Кружок чата: фото через прокси или буквы на цветном фоне. */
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
  const src = useAuthedBlob(path);
  const style = { width: size, height: size, background: avatarColor(title) };
  if (src) {
    return <img className="avatar" src={src} alt="" style={style} />;
  }
  return (
    <span className="avatar avatar-fallback" style={style}>
      {initials(title)}
    </span>
  );
};
