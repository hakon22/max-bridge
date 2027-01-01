import { EditOutlined } from '@ant-design/icons';
import { Conversations } from '@ant-design/x';
import { useEffect, useRef, useState, type TouchEvent } from 'react';

import { api } from '@/api';
import { Avatar } from '@/components/Avatar';
import { SearchHighlight } from '@/components/SearchHighlight';
import { clockLabel } from '@/format';
import { SEARCH_DEBOUNCE_MS, foldSearch, isCurrentSearch } from '@/search';

import type { SearchHitInterface, SearchPageInterface } from '@/search';
import type { ChatSummaryInterface, FolderInterface } from '@/types';

/**
 * Список чатов: поиск, папки, превью и кнопка нового диалога.
 *
 * @param props - Чаты, поиск и обработчики.
 * @returns Экран списка.
 */
export const ChatList = ({
  folders,
  folderId,
  chats,
  query,
  preview,
  onQuery,
  onFolder,
  onOpen,
  onOpenMessage,
  onRefresh,
  onNew,
}: {
  folders: FolderInterface[];
  folderId: string;
  chats: ChatSummaryInterface[];
  query: string;
  preview: boolean;
  onQuery: (value: string) => void;
  onFolder: (id: string) => void;
  onOpen: (id: string) => void;
  onOpenMessage: (chatId: string, messageId: string) => void;
  onRefresh: () => void;
  onNew: () => void;
}) => {
  const startY = useRef(0);
  const searchSeq = useRef(0);
  const visible = filterChats(chats, folders, folderId, query);
  const [hits, setHits] = useState<SearchHitInterface[]>([]);
  const [hitsMore, setHitsMore] = useState(false);
  const [hitsBusy, setHitsBusy] = useState(false);

  /** Тянем список вниз, чтобы запросить свежие имена и аватарки. */
  const onTouchStart = (event: TouchEvent<HTMLDivElement>): void => {
    startY.current = event.touches[0]?.clientY ?? 0;
  };

  /**
   * Отпускание пальца после жеста вниз обновляет список.
   *
   * @param event - Касание.
   */
  const onTouchEnd = (event: TouchEvent<HTMLDivElement>): void => {
    const box = event.currentTarget;
    const end = event.changedTouches[0]?.clientY ?? 0;
    if (box.scrollTop <= 0 && end - startY.current > 70) {
      onRefresh();
    }
  };

  useEffect(() => {
    const needle = query.trim();
    const seq = searchSeq.current + 1;
    searchSeq.current = seq;
    if (!needle) {
      setHits([]);
      setHitsMore(false);
      setHitsBusy(false);
      return;
    }
    const timer = window.setTimeout(() => {
      if (preview) {
        setHits([]);
        setHitsMore(false);
        return;
      }
      setHitsBusy(true);
      api<SearchPageInterface>(`/api/search?q=${encodeURIComponent(needle)}`)
        .then(page => {
          if (!isCurrentSearch(seq, searchSeq.current)) {
            return;
          }
          setHits(page.hits);
          setHitsMore(page.hasMore);
        })
        .catch(() => {
          if (!isCurrentSearch(seq, searchSeq.current)) {
            return;
          }
          setHits([]);
          setHitsMore(false);
        })
        .finally(() => {
          if (!isCurrentSearch(seq, searchSeq.current)) {
            return;
          }
          setHitsBusy(false);
        });
    }, SEARCH_DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [preview, query]);

  /**
   * Догружает следующую страницу совпадений.
   */
  const loadMoreHits = (): void => {
    const last = hits.at(-1);
    const needle = query.trim();
    if (!last || !needle || hitsBusy) {
      return;
    }
    setHitsBusy(true);
    const seq = searchSeq.current;
    const path =
      `/api/search?q=${encodeURIComponent(needle)}` +
      `&beforeMs=${last.time}&beforeId=${last.messageId}`;
    api<SearchPageInterface>(path)
      .then(page => {
        if (!isCurrentSearch(seq, searchSeq.current)) {
          return;
        }
        setHits(current => [...current, ...page.hits]);
        setHitsMore(page.hasMore);
      })
      .catch(() => undefined)
      .finally(() => {
        if (!isCurrentSearch(seq, searchSeq.current)) {
          return;
        }
        setHitsBusy(false);
      });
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
        {visible.length === 0 && hits.length === 0 ? (
          <p className="empty">{query ? 'Ничего не нашлось' : 'Нет чатов'}</p>
        ) : null}
        {query.trim() && (hits.length > 0 || hitsBusy) ? (
          <section className="search-messages">
            <h2>Сообщения</h2>
            {hits.map(hit => (
              <button
                key={`${hit.chatId}-${hit.messageId}`}
                type="button"
                className="search-message"
                onClick={() => onOpenMessage(hit.chatId, hit.messageId)}
              >
                <Avatar
                  title={hit.chatTitle}
                  chatId={hit.chatId}
                  hasAvatar={hit.hasAvatar}
                  version={hit.avatarVersion}
                  size={44}
                />
                <span className="search-message-main">
                  <span className="chat-line">
                    <span className="chat-title">{hit.chatTitle}</span>
                    <span className="chat-time">{clockLabel(hit.time)}</span>
                  </span>
                  <span className="chat-preview">
                    <SearchHighlight text={hit.snippet} query={query} />
                  </span>
                </span>
              </button>
            ))}
            {hitsMore ? (
              <button
                type="button"
                className="search-more"
                onClick={loadMoreHits}
              >
                Ещё
              </button>
            ) : null}
          </section>
        ) : null}
      </div>
    </section>
  );
};

/**
 * Оставляет чаты выбранной папки и строки поиска.
 *
 * Имя и превью сравниваются без регистра и без различия ё/е.
 *
 * @param chats - Все чаты.
 * @param folders - Папки.
 * @param folderId - Выбранная папка.
 * @param query - Строка поиска.
 * @returns Чаты для списка.
 */
const filterChats = (
  chats: ChatSummaryInterface[],
  folders: FolderInterface[],
  folderId: string,
  query: string,
): ChatSummaryInterface[] => {
  const folder = folders.find(item => item.id === folderId);
  const allowed = folder?.chatIds ? new Set(folder.chatIds) : null;
  const needle = foldSearch(query.trim());
  return chats.filter(chat => {
    if (allowed && !allowed.has(chat.id)) {
      return false;
    }
    if (!needle) {
      return true;
    }
    return (
      foldSearch(chat.title).includes(needle) ||
      foldSearch(chat.preview).includes(needle)
    );
  });
};
