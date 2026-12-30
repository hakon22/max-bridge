import { avatarColor, initials } from '@/format';
import { useVisibleMedia } from '@/hooks/useAuthedBlob';

/** Аватар пользователя или чата по прокси /api/avatars. */
export const EntityAvatar = ({
  kind,
  entityId,
  title,
  hasAvatar,
  version,
  size = 52,
}: {
  kind: 'user' | 'chat';
  entityId: string;
  title: string;
  hasAvatar: boolean;
  version: string;
  size?: number;
}) => {
  const path = hasAvatar
    ? `/api/avatars/${kind}/${entityId}?v=${encodeURIComponent(version)}`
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

/** Кружок чата: фото по cookie сессии или буквы на цветном фоне. Вне экрана адрес снимается. */
export const Avatar = ({
  title,
  chatId,
  hasAvatar,
  version,
  size = 52,
}: {
  title: string;
  chatId: string;
  hasAvatar: boolean;
  version: string;
  size?: number;
}) => {
  return (
    <EntityAvatar
      kind="chat"
      entityId={chatId}
      title={title}
      hasAvatar={hasAvatar}
      version={version}
      size={size}
    />
  );
};
