import { EditOutlined } from '@ant-design/icons';
import { Conversations } from '@ant-design/x';
import { useRef, type TouchEvent } from 'react';

import { Avatar } from '@/components/Avatar';
import { clockLabel } from '@/format';

import type { ChatSummaryInterface, FolderInterface } from '@/types';

/** Список чатов: поиск, папки, превью и кнопка нового диалога. */
export const ChatList = ({
  folders,
  folderId,
  chats,
  query,
  onQuery,
  onFolder,
  onOpen,
  onRefresh,
  onNew,
}: {
  folders: FolderInterface[];
  folderId: string;
  chats: ChatSummaryInterface[];
  query: string;
  onQuery: (value: string) => void;
  onFolder: (id: string) => void;
  onOpen: (id: string) => void;
  onRefresh: () => void;
  onNew: () => void;
}) => {
  const startY = useRef(0);
  const visible = filterChats(chats, folders, folderId, query);

  /** Тянем список вниз, чтобы запросить свежие имена и аватарки. */
  const onTouchStart = (event: TouchEvent<HTMLDivElement>): void => {
    startY.current = event.touches[0]?.clientY ?? 0;
  };

  const onTouchEnd = (event: TouchEvent<HTMLDivElement>): void => {
    const box = event.currentTarget;
    const end = event.changedTouches[0]?.clientY ?? 0;
    if (box.scrollTop <= 0 && end - startY.current > 70) {
      onRefresh();
    }
  };

  return (
    <section className="screen">
      <header className="topbar">
        <h1>Чаты</h1>
      </header>
      <label className="search">
        <input
          value={query}
          placeholder="Поиск"
          onChange={event => onQuery(event.target.value)}
        />
      </label>
      <div className="folders">
        {folders
          .filter(folder => folder.id !== 'all')
          .map(folder => (
            <button
              key={folder.id}
              type="button"
              className={folder.id === folderId ? 'folder active' : 'folder'}
              onClick={() => onFolder(folder.id)}
            >
              {folder.title}
            </button>
          ))}
      </div>
      <div className="list" onTouchStart={onTouchStart} onTouchEnd={onTouchEnd}>
        <Conversations
          className="chat-conversations"
          creation={{
            label: 'Новый чат',
            icon: <EditOutlined />,
            onClick: onNew,
          }}
          items={visible.map(chat => ({
            key: String(chat.id),
            icon: (
              <Avatar
                title={chat.title}
                chatId={chat.id}
                hasAvatar={chat.hasAvatar}
                version={chat.avatarVersion}
                size={44}
              />
            ),
            label: (
              <span className="chat-main">
                <span className="chat-line">
                  <span className="chat-title">{chat.title}</span>
                  <span className="chat-time">{clockLabel(chat.time)}</span>
                </span>
                <span className="chat-line">
                  <span
                    className={
                      chat.typing === true
                        ? 'chat-preview chat-preview-typing'
                        : 'chat-preview'
                    }
                  >
                    {chat.preview || 'Нет сообщений'}
                  </span>
                  {chat.unread > 0 ? (
                    <span className="badge">{chat.unread}</span>
                  ) : null}
                  {chat.muted ? <span className="muted">без звука</span> : null}
                </span>
              </span>
            ),
          }))}
          onActiveChange={key => onOpen(key)}
        />
        {visible.length === 0 ? (
          <p className="empty">{query ? 'Ничего не нашлось' : 'Нет чатов'}</p>
        ) : null}
      </div>
    </section>
  );
};

/** Оставляет чаты выбранной папки и строки поиска. */
const filterChats = (
  chats: ChatSummaryInterface[],
  folders: FolderInterface[],
  folderId: string,
  query: string,
): ChatSummaryInterface[] => {
  const folder = folders.find(item => item.id === folderId);
  const allowed = folder?.chatIds ? new Set(folder.chatIds) : null;
  const needle = query.trim().toLowerCase();
  return chats.filter(chat => {
    if (allowed && !allowed.has(chat.id)) {
      return false;
    }
    if (!needle) {
      return true;
    }
    return (
      chat.title.toLowerCase().includes(needle) ||
      chat.preview.toLowerCase().includes(needle)
    );
  });
};
