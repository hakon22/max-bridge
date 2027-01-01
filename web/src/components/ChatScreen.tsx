import {
  ArrowDownOutlined,
  CloseOutlined,
  DownOutlined,
  SearchOutlined,
  UpOutlined,
} from '@ant-design/icons';
import { Badge, Spin } from 'antd';
import { useCallback, useEffect, useRef, useState } from 'react';

import { api } from '@/api';
import { Avatar } from '@/components/Avatar';
import { Composer } from '@/components/Composer';
import { MessageList } from '@/components/MessageList';
import { chatHeaderStatus, dialogPresenceLabel } from '@/format';
import { optimisticPick } from '@/reactions';
import {
  SEARCH_DEBOUNCE_MS,
  loadedMatchIds,
  matchCountLabel,
  nextMatchIndex,
  shouldLoadMoreMatches,
} from '@/search';
import { bridgeApi } from '@/store/api';
import {
  messageReactionsPatched,
  selectChatTypers,
  selectPeerPresence,
} from '@/store/deskSlice';
import { useAppDispatch, useAppSelector } from '@/store/hooks';
import { haptic } from '@/telegram';
import { typingHeaderLabel } from '@/typing';

import type { SearchHitInterface, SearchPageInterface } from '@/search';
import type {
  AttachmentInterface,
  ChatMessageInterface,
  ChatSummaryInterface,
  ThreadInterface,
} from '@/types';

const CHAT_FLOAT_AVATAR_PX = 40;
const PRESENCE_TICK_MS = 45_000;

/** Экран одного чата: плавающая шапка, лента и поле ввода. */
export const ChatScreen = ({
  chat,
  thread,
  reply,
  editing,
  busy,
  onLoadOlder,
  onLoadAround,
  onJumpMissed,
  onReply,
  onCancelReply,
  onEdit,
  onCancelEdit,
  onEditBlocked,
  onDelete,
  onOpenMedia,
  onSend,
  onRetry,
  focusMessageId,
}: {
  chat: ChatSummaryInterface;
  thread: ThreadInterface | undefined;
  reply: ChatMessageInterface | null;
  editing: ChatMessageInterface | null;
  busy: boolean;
  onLoadOlder: () => void;
  onLoadAround: (messageId: string) => void;
  onJumpMissed: () => void;
  onReply: (message: ChatMessageInterface) => void;
  onCancelReply: () => void;
  onEdit: (message: ChatMessageInterface) => void;
  onCancelEdit: () => void;
  onEditBlocked: (message: string) => void;
  onDelete: (message: ChatMessageInterface) => void;
  onOpenMedia: (attachment: AttachmentInterface) => void;
  onSend: (
    text: string,
    files: File[],
    voice: { blob: Blob; durationMs: number; } | null,
  ) => void;
  onRetry: (pendingId: string) => void;
  /** Сообщение из общего поиска, к которому открыли чат. */
  focusMessageId?: string | null;
}) => {
  const items = thread?.items ?? [];
  const screen = useRef<HTMLElement>(null);
  const floatHead = useRef<HTMLElement>(null);
  const focusComposer = useRef<() => void>(() => undefined);
  const jumpDown = useRef<() => void>(() => undefined);
  const [jumpAway, setJumpAway] = useState(false);
  const [jumpBelow, setJumpBelow] = useState(0);
  const rememberFocus = useCallback((focus: () => void) => {
    focusComposer.current = focus;
  }, []);
  const bindJumpDown = useCallback((jump: () => void) => {
    jumpDown.current = jump;
  }, []);
  const onJumpVisibility = useCallback((away: boolean, below: number) => {
    setJumpAway(away);
    setJumpBelow(below);
  }, []);
  const dispatch = useAppDispatch();
  const presence = useAppSelector(state => selectPeerPresence(state, chat.id));
  const typers = useAppSelector(state => selectChatTypers(state, chat.id));
  const { data: allowedData } = bridgeApi.useGetAllowedReactionsQuery(
    { chatId: chat.id },
    { refetchOnMountOrArgChange: true },
  );
  const [setReaction] = bridgeApi.useSetReactionMutation();
  const allowedReactions = allowedData?.emoji ?? [];
  const [, setPresenceTick] = useState(0);
  useEffect(() => {
    if (chat.type !== 'DIALOG') {
      return;
    }
    dispatch(
      bridgeApi.endpoints.getChatPresence.initiate(
        { chatId: chat.id },
        { forceRefetch: true },
      ),
    );
  }, [chat.id, chat.type, dispatch]);
  useEffect(() => {
    if (chat.type !== 'DIALOG') {
      return;
    }
    const timer = window.setInterval(() => {
      setPresenceTick(value => value + 1);
    }, PRESENCE_TICK_MS);
    return () => {
      window.clearInterval(timer);
    };
  }, [chat.id, chat.type]);
  const [searchOpen, setSearchOpen] = useState(false);
  const [searchDraft, setSearchDraft] = useState('');
  const [searchQuery, setSearchQuery] = useState('');
  const [matchIds, setMatchIds] = useState<string[]>([]);
  const [matchIndex, setMatchIndex] = useState(-1);
  const [matchTotal, setMatchTotal] = useState(0);
  const [matchHasMore, setMatchHasMore] = useState(false);
  const matchCursor = useRef<SearchHitInterface | null>(null);
  const matchLoading = useRef(false);
  const matchSeq = useRef(0);
  const [searchFocusId, setSearchFocusId] = useState<string | null>(
    focusMessageId ?? null,
  );
  const itemsRef = useRef(items);
  itemsRef.current = items;
  useEffect(() => {
    setSearchFocusId(focusMessageId ?? null);
  }, [focusMessageId, chat.id]);
  useEffect(() => {
    if (!searchOpen) {
      return;
    }
    const timer = window.setTimeout(() => {
      setSearchQuery(searchDraft.trim());
    }, SEARCH_DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [searchDraft, searchOpen]);
  useEffect(() => {
    if (!searchOpen || !searchQuery) {
      setMatchIds([]);
      setMatchIndex(-1);
      setMatchTotal(0);
      setMatchHasMore(false);
      matchCursor.current = null;
      return;
    }
    const local = loadedMatchIds(itemsRef.current, searchQuery);
    setMatchIds(local);
    setMatchTotal(local.length);
    setMatchIndex(local.length > 0 ? 0 : -1);
    setMatchHasMore(false);
    matchCursor.current = null;
    if (local[0]) {
      setSearchFocusId(local[0]);
    }
    let cancel = false;
    const seq = matchSeq.current + 1;
    matchSeq.current = seq;
    api<SearchPageInterface>(
      `/api/search?q=${encodeURIComponent(searchQuery)}&chatId=${chat.id}&limit=50`,
    )
      .then(page => {
        if (cancel) {
          return;
        }
        const ids = page.hits.map(({ messageId }) => messageId);
        setMatchIds(ids);
        setMatchTotal(page.total);
        setMatchHasMore(page.hasMore);
        matchCursor.current = page.hits.at(-1) ?? null;
        setMatchIndex(ids.length > 0 ? 0 : -1);
        if (ids[0]) {
          setSearchFocusId(ids[0]);
        }
      })
      .catch(() => undefined);
    return () => {
      cancel = true;
    };
  }, [chat.id, searchOpen, searchQuery]);
  /**
   * Листает совпадения поиска и прокручивает ленту к выбранному.
   *
   * @param older - true — к более старому сообщению.
   */
  const stepMatch = (older: boolean): void => {
    const next = nextMatchIndex(matchIndex, matchIds.length, older);
    if (next < 0) {
      return;
    }
    setMatchIndex(next);
    const id = matchIds[next];
    if (id) {
      setSearchFocusId(id);
    }
    if (!shouldLoadMoreMatches(next, matchIds.length, matchHasMore)) {
      return;
    }
    const cursor = matchCursor.current;
    if (!cursor || matchLoading.current) {
      return;
    }
    matchLoading.current = true;
    const seq = matchSeq.current;
    const path =
      `/api/search?q=${encodeURIComponent(searchQuery)}` +
      `&chatId=${chat.id}&limit=50` +
      `&beforeMs=${cursor.time}&beforeId=${cursor.messageId}`;
    api<SearchPageInterface>(path)
      .then(page => {
        if (seq !== matchSeq.current) {
          return;
        }
        const ids = page.hits.map(({ messageId }) => messageId);
        setMatchIds(current => [...current, ...ids]);
        setMatchHasMore(page.hasMore);
        matchCursor.current = page.hits.at(-1) ?? cursor;
      })
      .catch(() => undefined)
      .finally(() => {
        matchLoading.current = false;
      });
  };
  /**
   * Закрывает поиск в шапке и снимает подсветку.
   */
  const closeSearch = (): void => {
    setSearchOpen(false);
    setSearchDraft('');
    setSearchQuery('');
    setMatchIds([]);
    setMatchIndex(-1);
    setMatchTotal(0);
    setMatchHasMore(false);
    matchCursor.current = null;
  };
  const typingLine = typingHeaderLabel(typers, chat.type === 'DIALOG');
  const statusLine =
    typingLine ??
    (chat.type === 'DIALOG'
      ? dialogPresenceLabel(presence, Date.now())
      : chatHeaderStatus(chat));

  /**
   * Ставит или снимает реакцию с откатом при ошибке API.
   *
   * @param message - Строка ленты.
   * @param emoji - Выбранный emoji.
   */
  const pickReaction = useCallback(
    async (message: ChatMessageInterface, emoji: string): Promise<void> => {
      const previous = message.reactions;
      const next = optimisticPick(previous, emoji);
      dispatch(
        messageReactionsPatched({ messageId: message.id, reactions: next }),
      );
      haptic('selection');
      try {
        const result = await setReaction({
          chatId: chat.id,
          messageId: message.id,
          emoji,
          currentMine: previous.mine,
        }).unwrap();
        dispatch(
          messageReactionsPatched({
            messageId: message.id,
            reactions: result.reactions,
          }),
        );
      } catch {
        dispatch(
          messageReactionsPatched({
            messageId: message.id,
            reactions: previous,
          }),
        );
        haptic('error');
      }
    },
    [chat.id, dispatch, setReaction],
  );

  useEffect(() => {
    const root = screen.current;
    const head = floatHead.current;
    if (!root) {
      return;
    }
    const syncHeadInset = (): void => {
      const height = head?.offsetHeight ?? 0;
      if (height > 0) {
        root.style.setProperty('--chat-float-head-inset', `${height}px`);
      }
    };
    syncHeadInset();
    if (!head || typeof ResizeObserver === 'undefined') {
      return;
    }
    const observer = new ResizeObserver(syncHeadInset);
    observer.observe(head);
    return () => observer.disconnect();
  }, [statusLine, chat.title]);

  return (
    <section ref={screen} className="screen chat-screen">
      <header ref={floatHead} className="chat-float-head">
        {searchOpen ? (
          <div className="chat-search-bar">
            <button
              type="button"
              className="chat-search-icon"
              aria-label="закрыть поиск"
              onClick={closeSearch}
            >
              <CloseOutlined />
            </button>
            <input
              value={searchDraft}
              placeholder="Поиск"
              autoFocus
              onChange={event => setSearchDraft(event.target.value)}
            />
            <span className="chat-search-count">
              {matchCountLabel(matchIndex, matchTotal)}
            </span>
            <button
              type="button"
              className="chat-search-icon"
              aria-label="старше"
              onClick={() => stepMatch(true)}
            >
              <UpOutlined />
            </button>
            <button
              type="button"
              className="chat-search-icon"
              aria-label="новее"
              onClick={() => stepMatch(false)}
            >
              <DownOutlined />
            </button>
          </div>
        ) : (
          <>
            <div className="chat-float-head-side">
              <button
                type="button"
                className="chat-search-icon"
                aria-label="поиск"
                onClick={() => setSearchOpen(true)}
              >
                <SearchOutlined />
              </button>
            </div>
            <div className="chat-float-head-pill">
              <h1>{chat.title}</h1>
              {statusLine ? (
                <p
                  className={
                    typingLine
                      ? 'chat-float-head-status chat-typing'
                      : 'chat-float-head-status'
                  }
                >
                  {typingLine ? (
                    <>
                      {typingLine.replace(/…$/, '')}
                      <span className="typing-dots" aria-hidden="true">
                        <i />
                        <i />
                        <i />
                      </span>
                    </>
                  ) : (
                    statusLine
                  )}
                </p>
              ) : null}
            </div>
            <div className="chat-float-head-trail">
              <div className="chat-float-head-avatar">
                <Avatar
                  title={chat.title}
                  chatId={chat.id}
                  hasAvatar={chat.hasAvatar}
                  version={chat.avatarVersion}
                  size={CHAT_FLOAT_AVATAR_PX}
                />
              </div>
            </div>
          </>
        )}
      </header>
      <div className="chat-feed">
        {!thread || (thread.loading && items.length === 0) ? (
          <div className="thread thread-loading">
            <Spin />
          </div>
        ) : null}
        {thread && !thread.loading && items.length === 0 ? (
          <p className="empty">Пока пусто</p>
        ) : null}
        {thread && items.length > 0 ? (
          <MessageList
            items={items}
            hasMore={thread.hasMore}
            loading={thread.loading}
            group={chat.type !== 'DIALOG'}
            allowedReactions={allowedReactions}
            onLoadOlder={onLoadOlder}
            onLoadAround={onLoadAround}
            onJumpMissed={onJumpMissed}
            bindJumpDown={bindJumpDown}
            onJumpVisibility={onJumpVisibility}
            onReply={message => {
              onReply(message);
              focusComposer.current();
            }}
            onEdit={message => {
              onEdit(message);
              focusComposer.current();
            }}
            onDelete={onDelete}
            onPickReaction={(message, emoji) => {
              pickReaction(message, emoji).catch(() => undefined);
            }}
            onOpenMedia={(_message, attachment) => onOpenMedia(attachment)}
            onRetry={onRetry}
            busy={busy}
            searchQuery={searchOpen ? searchQuery : ''}
            focusMessageId={searchFocusId}
          />
        ) : null}
      </div>
      <Composer
        reply={reply}
        editing={editing}
        busy={busy}
        bindFocus={rememberFocus}
        onCancelReply={onCancelReply}
        onCancelEdit={onCancelEdit}
        onEditBlocked={onEditBlocked}
        onSend={onSend}
        jumpControl={jumpAway ? (
          <Badge
            count={jumpBelow}
            size="small"
            offset={[-4, 4]}
            className="chat-jump-float"
          >
            <button
              type="button"
              className="jump"
              aria-label="вниз"
              onClick={() => {
                jumpDown.current();
              }}
            >
              <ArrowDownOutlined />
            </button>
          </Badge>
        ) : null}
      />
    </section>
  );
};
