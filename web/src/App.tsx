import { ConfigProvider, theme } from 'antd';
import ruRU from 'antd/locale/ru_RU';
import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react';

import { ApiError, api, gateText, setInitData, toApiError } from '@/api';
import { failEditTap, flushClientLog, noteEditTap, succeedEditTap } from '@/clientLog';
import { DeleteConfirm } from '@/components/DeleteConfirm';
import { LoginScreen } from '@/components/LoginScreen';
import { MediaViewer } from '@/components/MediaViewer';
import { NewChat } from '@/components/NewChat';
import { useSocket } from '@/hooks/useSocket';
import { claimEditLock } from '@/messageEdit';
import { MessageSendStateEnum } from '@/MessageSendStateEnum';
import { emptyReactions } from '@/reactions';
import { quoteFrom, replyAfterSuccessfulRetry } from '@/replyGesture';
import { chatIdFromStartParam } from '@/startChat';
import { store } from '@/store';
import { bridgeApi } from '@/store/api';
import {
  chatClosed,
  chatOpened,
  chatUpserted,
  chatsLoaded,
  messageAccepted,
  messageDropped,
  messagePatched,
  messageReconciled,
  messageSendState,
  pageArrived,
  pageFailed,
  pageRequested,
  selectChatRows,
  selectFolders,
  selectHasTyping,
  selectOpenChatId,
  selectThread,
  socketReceived,
  typingTicked,
} from '@/store/deskSlice';
import { useAppDispatch, useAppSelector } from '@/store/hooks';
import {
  bindBack,
  bindViewportHeight,
  bootTelegram,
  haptic,
  readStartParam,
  readTheme,
  type TelegramColorsInterface,
} from '@/telegram';

import type {
  AttachmentInterface,
  ChatMessageInterface,
  ChatSummaryInterface,
  HistoryPageInterface,
  LiveEvent,
} from '@/types';

const ChatList = lazy(() =>
  import('@/components/ChatList').then(module => ({ default: module.ChatList })),
);
const ChatScreen = lazy(() =>
  import('@/components/ChatScreen').then(module => ({ default: module.ChatScreen })),
);

/** Результат одного входа: MAX уже привязан или ещё нет. */
interface BootResultInterface {
  linked: boolean;
}

let bootPromise: Promise<BootResultInterface> | null = null;
let bootToken = '';

/**
 * Один заход на подпись. Повторный вызов при двойном монтировании не шлёт второй запрос.
 *
 * @param initData - Подпись из клиента.
 * @returns Сессия.
 */
const loadSession = (initData: string): Promise<BootResultInterface> => {
  if (bootPromise && bootToken === initData) {
    return bootPromise;
  }
  bootToken = initData;
  bootPromise = openSession(initData).catch(error => {
    bootPromise = null;
    bootToken = '';
    throw error;
  });
  return bootPromise;
};

/**
 * Проверяет подпись Telegram.
 *
 * @param initData - Подпись из клиента.
 * @returns Признак привязки MAX.
 */
const openSession = async (initData: string): Promise<BootResultInterface> => {
  let data = initData;
  let session: { linked: boolean; };
  try {
    session = await postSession(data);
  } catch (error) {
    if (!(error instanceof ApiError) || error.status !== 401) {
      throw error;
    }
    const fresh = bootTelegram();
    if (!fresh || fresh === data) {
      throw error;
    }
    data = fresh;
    setInitData(fresh);
    session = await postSession(fresh);
  }
  return { linked: session.linked };
};

/**
 * Открывает сессию Mini App.
 *
 * @param initData - Подпись.
 * @returns Ответ с признаком привязки.
 */
const postSession = (initData: string): Promise<{ linked: boolean; }> =>
  api<{ linked: boolean; }>('/api/telegram/webapp/session', {
    method: 'POST',
    body: JSON.stringify({ init_data: initData }),
  });

/** Mini App: список чатов и переписка своего MAX. */
export const App = () => {
  const dispatch = useAppDispatch();
  const chats = useAppSelector(selectChatRows);
  const folders = useAppSelector(selectFolders);
  const openId = useAppSelector(selectOpenChatId);
  const thread = useAppSelector(state => selectThread(state, openId));
  const typingLive = useAppSelector(selectHasTyping);
  const [phase, setPhase] = useState<'boot' | 'gate' | 'login' | 'ready'>('boot');
  const [initialChats, setInitialChats] = useState<{ fresh: boolean; } | null>(null);
  const [gate, setGate] = useState('');
  const [query, setQuery] = useState('');
  const [focusMessageId, setFocusMessageId] = useState<string | null>(null);
  const [folder, setFolder] = useState('all');
  const [reply, setReply] = useState<ChatMessageInterface | null>(null);
  const [editing, setEditing] = useState<ChatMessageInterface | null>(null);
  const [deleting, setDeleting] = useState<ChatMessageInterface | null>(null);
  const [viewer, setViewer] = useState<AttachmentInterface | null>(null);
  const [drafting, setDrafting] = useState(false);
  const [colors, setColors] = useState<TelegramColorsInterface>(() =>
    readTheme(),
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [preview, setPreview] = useState(false);
  const previewRef = useRef(false);
  previewRef.current = preview;
  const sendDrafts = useRef(new Map<string, SendDraftInterface>());
  const sendingIds = useRef(new Set<string>());
  const editingIds = useRef(new Set<string>());

  const loadOlder = useCallback(async (id: string, before: number | null) => {
    if (import.meta.env.DEV && previewRef.current) {
      if (new URLSearchParams(window.location.search).has('loading')) {
        dispatch(pageRequested(id));
        return;
      }
      const mod = await import('@/preview');
      dispatch(pageArrived({
        chatId: id,
        messages: mod.previewMessages(id),
        hasMore: false,
      }));
      return;
    }
    dispatch(pageRequested(id));
    try {
      const page = await take(
        dispatch(
          bridgeApi.endpoints.getMessages.initiate(
            { chatId: id, before },
            { forceRefetch: true },
          ),
        ),
      );
      dispatch(pageArrived({
        chatId: id,
        messages: page.messages,
        hasMore: page.hasMore,
      }));
      if (before !== null && before !== undefined) {
        return;
      }
      const items = selectThread(store.getState(), id)?.items ?? [];
      const last = items.at(-1);
      if (last && !last.id.startsWith('pending:')) {
        rememberRead(dispatch, id, last.id);
      }
    } catch (reason) {
      dispatch(pageFailed(id));
      setError(gateText(reason));
    }
  }, [dispatch]);

  /**
   * Догружает окно истории вокруг сообщения из поиска.
   *
   * @param id - Чат.
   * @param messageId - Сообщение, которого нет в уже открытой ленте.
   */
  const loadAround = useCallback(async (id: string, messageId: string) => {
    dispatch(pageRequested(id));
    try {
      const page = await api<HistoryPageInterface>(
        `/api/chats/${id}/messages?around=${encodeURIComponent(messageId)}`,
      );
      const threadNow = selectThread(store.getState(), id);
      const oldest = threadNow?.items[0]?.time;
      const pageOldest = page.messages[0]?.time;
      const keepTail =
        oldest !== undefined &&
        pageOldest !== undefined &&
        pageOldest >= oldest;
      dispatch(pageArrived({
        chatId: id,
        messages: page.messages,
        hasMore: keepTail ? (threadNow?.hasMore ?? page.hasMore) : page.hasMore,
      }));
    } catch (reason) {
      dispatch(pageFailed(id));
      setError(gateText(reason));
    }
  }, [dispatch]);

  useEffect(() => {
    const initData = bootTelegram();
    setColors(readTheme());
    let cancel = false;
    (async () => {
      if (import.meta.env.DEV) {
        const params = new URLSearchParams(location.search);
        if (params.has('preview')) {
          const mod = await import('@/preview');
          if (cancel) {
            return;
          }
          dispatch(chatsLoaded(mod.previewBundle()));
          setPreview(true);
          setPhase('ready');
          return;
        }
      }
      if (!initData) {
        setGate('Откройте чаты из Telegram.');
        setPhase('gate');
        return;
      }
      setInitData(initData);
      flushClientLog().catch(() => undefined);
      try {
        const session = await loadSession(initData);
        if (cancel) {
          return;
        }
        if (!session.linked) {
          setPhase('login');
          return;
        }
        setInitialChats({ fresh: false });
      } catch (reason) {
        if (cancel) {
          return;
        }
        setGate(gateText(reason));
        setPhase('gate');
      }
    })();
    return () => {
      cancel = true;
    };
  }, [dispatch]);

  useEffect(() => {
    if (!initialChats) {
      return;
    }
    let cancelled = false;
    let retryTimer: number | undefined;

    /** Открывает чаты, когда мост закончит запуск. */
    const openChats = async () => {
      try {
        const list = await take(
          dispatch(bridgeApi.endpoints.getChats.initiate(initialChats, { forceRefetch: true })),
        );
        if (cancelled) {
          return;
        }
        dispatch(chatsLoaded(list));
        setPhase('ready');
        const startId = chatIdFromStartParam(readStartParam());
        if (startId) {
          dispatch(chatOpened(startId));
          await loadOlder(startId, null);
        }
      } catch (reason) {
        if (cancelled) {
          return;
        }
        const { status, detail } = toApiError(reason);
        if (status === 503 && detail === 'max_starting') {
          retryTimer = window.setTimeout(openChats, 2000);
          return;
        }
        if (status === 409 && detail === 'max_not_linked') {
          setPhase('login');
          return;
        }
        setGate(gateText(reason));
        setPhase('gate');
      }
    };

    openChats();
    return () => {
      cancelled = true;
      window.clearTimeout(retryTimer);
    };
  }, [dispatch, initialChats, loadOlder]);

  useEffect(
    () =>
      bindViewportHeight(height => {
        document.documentElement.style.setProperty('--app-height', `${height}px`);
      }),
    [],
  );

  /** После подтверждения входа переключает форму на загрузку чатов. */
  const finishLogin = useCallback(() => {
    dispatch(bridgeApi.util.invalidateTags(['Chats']));
    setPhase('boot');
    setInitialChats({ fresh: true });
  }, [dispatch]);

  const refreshList = useCallback(async (force: boolean) => {
    if (previewRef.current) {
      return;
    }
    const list = await take(
      dispatch(
        bridgeApi.endpoints.getChats.initiate(
          { fresh: force },
          { forceRefetch: true },
        ),
      ),
    );
    dispatch(chatsLoaded(list));
  }, [dispatch]);

  const onEvent = useCallback(
    (event: LiveEvent) => {
      if (event.type === 'ready') {
        return;
      }
      if (event.type === 'message') {
        const chatId = event.message.chatId;
        if (chatId) {
          const known = Boolean(store.getState().desk.chats.entities[chatId]);
          if (!known) {
            take(
              dispatch(
                bridgeApi.endpoints.getChats.initiate(
                  { fresh: false },
                  { forceRefetch: true },
                ),
              ),
            )
              .then(list => {
                dispatch(chatsLoaded(list));
              })
              .catch(() => undefined);
          }
          if (chatId === store.getState().desk.openChatId) {
            rememberRead(dispatch, chatId, event.message.id);
          }
        }
      }
      dispatch(socketReceived(event));
    },
    [dispatch],
  );

  useSocket(phase === 'ready' && !preview, onEvent);

  useEffect(() => {
    if (!typingLive) {
      return;
    }
    const timer = window.setInterval(() => {
      dispatch(typingTicked(Date.now()));
    }, 400);
    return () => window.clearInterval(timer);
  }, [dispatch, typingLive]);

  useEffect(() => {
    if (phase !== 'login') {
      return;
    }
    dispatch(chatClosed());
    setReply(null);
    setEditing(null);
    setDeleting(null);
    setDrafting(false);
    setViewer(null);
  }, [phase, dispatch]);

  useEffect(() => {
    if (phase !== 'ready' || (openId === null && !viewer && !drafting)) {
      return;
    }
    return bindBack(() => {
      if (viewer) {
        setViewer(null);
        return;
      }
      if (drafting) {
        setDrafting(false);
        return;
      }
      if (deleting) {
        setDeleting(null);
        return;
      }
      if (editing) {
        setEditing(null);
        return;
      }
      dispatch(chatClosed());
      setReply(null);
    });
  }, [dispatch, openId, viewer, drafting, phase, deleting, editing]);

  /** Открывает чат и забирает свежий хвост, даже если лента уже была на экране. */
  const openChat = async (id: string): Promise<void> => {
    haptic('light');
    dispatch(chatOpened(id));
    setReply(null);
    setEditing(null);
    setDeleting(null);
    setError('');
    setFocusMessageId(null);
    await loadOlder(id, null);
  };

  /**
   * Открывает чат и прокручивает ленту к найденному сообщению.
   *
   * @param chatId - Чат.
   * @param messageId - Сообщение из поиска.
   */
  const openChatMessage = async (
    chatId: string,
    messageId: string,
  ): Promise<void> => {
    haptic('light');
    dispatch(chatOpened(chatId));
    setReply(null);
    setEditing(null);
    setDeleting(null);
    setError('');
    setFocusMessageId(messageId);
    await loadOlder(chatId, null);
  };

  /**
   * Сохраняет правку: сначала новый текст в ленте, при ошибке возвращает старый.
   *
   * Пока PATCH того же сообщения не вернулся, повторное нажатие не шлёт второй кадр.
   *
   * @param text - Новый текст из поля ввода.
   * @returns Пусто, когда правка сохранена или её не стали слать.
   */
  const saveEdit = async (text: string): Promise<void> => {
    if (openId === null || openId === undefined || editing === null) {
      noteEditTap('save missing');
      failEditTap();
      setError('Не удалось изменить сообщение.');
      return;
    }
    const previous = editing;
    const cleaned = text.trim();
    if (!cleaned) {
      noteEditTap('save empty');
      failEditTap();
      setError('Пустой текст сохранить нельзя.');
      return;
    }
    if (previous.id.startsWith('pending:')) {
      noteEditTap('save pending');
      failEditTap();
      setError('Сообщение ещё отправляется.');
      return;
    }
    if (!claimEditLock(editingIds.current, previous.id)) {
      noteEditTap('save locked');
      failEditTap();
      setError('Правка уже сохраняется.');
      return;
    }
    try {
      if (import.meta.env.DEV && previewRef.current) {
        dispatch(messagePatched({
          ...previous,
          text: cleaned,
          edited: true,
        }));
        setEditing(null);
        succeedEditTap();
        return;
      }
      dispatch(messagePatched({
        ...previous,
        text: cleaned,
        edited: true,
      }));
      setBusy(true);
      setError('');
      try {
        const saved = await take(
          dispatch(
            bridgeApi.endpoints.editMessage.initiate({
              chatId: openId,
              messageId: previous.id,
              text: cleaned,
            }),
          ),
        );
        dispatch(messagePatched(saved));
        setEditing(null);
        haptic('success');
        succeedEditTap();
      } catch (reason) {
        dispatch(messagePatched(previous));
        noteEditTap('save error');
        failEditTap();
        setError(gateText(reason));
      } finally {
        setBusy(false);
      }
    } finally {
      editingIds.current.delete(previous.id);
    }
  };

  /**
   * Удаляет своё сообщение. Пузырь пропадает сразу и возвращается при ошибке.
   *
   * @param forMe - true — только у себя.
   * @returns Пусто, когда удаление закончилось или его не стали слать.
   */
  const confirmDelete = async (forMe: boolean): Promise<void> => {
    if (openId === null || openId === undefined || deleting === null) {
      return;
    }
    const previous = deleting;
    setDeleting(null);
    dispatch(messageDropped({ messageId: previous.id }));
    if (import.meta.env.DEV && previewRef.current) {
      if (editing?.id === previous.id) {
        setEditing(null);
      }
      return;
    }
    setBusy(true);
    setError('');
    try {
      await take(
        dispatch(
          bridgeApi.endpoints.deleteMessage.initiate({
            chatId: openId,
            messageId: previous.id,
            forMe,
          }),
        ),
      );
      setEditing(current => {
        if (current !== null && current.id === previous.id) {
          return null;
        }
        return current;
      });
      haptic('success');
    } catch (reason) {
      dispatch(messageAccepted(previous));
      setError(gateText(reason));
    } finally {
      setBusy(false);
    }
  };

  /** Отправляет текст, файлы или голосовое и сразу показывает свой пузырь. */
  const send = async (
    text: string,
    files: File[],
    voice: { blob: Blob; durationMs: number; } | null,
  ): Promise<void> => {
    if (openId === null || openId === undefined) {
      return;
    }
    if (import.meta.env.DEV && previewRef.current) {
      const local = localMessage(openId, text, reply);
      dispatch(messageAccepted(local));
      setReply(null);
      return;
    }
    const pendingId = nextPendingId();
    const cleaned = text.trim();
    const replyTo = reply?.id ?? null;
    sendDrafts.current.set(pendingId, {
      chatId: openId,
      text: cleaned,
      replyTo,
      files,
      voice,
    });
    dispatch(messageAccepted(pendingMessage(openId, pendingId, cleaned, reply)));
    sendingIds.current.add(pendingId);
    setBusy(true);
    setError('');
    try {
      await deliverDraft(dispatch, pendingId, sendDrafts.current.get(pendingId));
      sendDrafts.current.delete(pendingId);
      setReply(null);
      haptic('success');
    } catch (reason) {
      dispatch(messageSendState({
        messageId: pendingId,
        sendState: MessageSendStateEnum.FAILED,
      }));
      setError(gateText(reason));
    } finally {
      sendingIds.current.delete(pendingId);
      setBusy(false);
    }
  };

  /**
   * Повторяет неотправленный пузырь с тем же текстом и вложениями.
   *
   * Пока сервер не ответил, повтор того же pendingId не уходит второй раз.
   * После успеха снимает полосу ответа, если она всё ещё на том же сообщении.
   *
   * @param pendingId - Временный id пузыря.
   * @returns Пусто, когда повтор закончился или его не стали слать.
   */
  const retrySend = async (pendingId: string): Promise<void> => {
    if (sendingIds.current.has(pendingId)) {
      return;
    }
    const draft = sendDrafts.current.get(pendingId);
    if (draft === undefined) {
      return;
    }
    sendingIds.current.add(pendingId);
    dispatch(messageSendState({
      messageId: pendingId,
      sendState: MessageSendStateEnum.PENDING,
    }));
    setBusy(true);
    setError('');
    try {
      await deliverDraft(dispatch, pendingId, draft);
      sendDrafts.current.delete(pendingId);
      setReply(current => replyAfterSuccessfulRetry(current, draft.replyTo));
      haptic('success');
    } catch (reason) {
      dispatch(messageSendState({
        messageId: pendingId,
        sendState: MessageSendStateEnum.FAILED,
      }));
      setError(gateText(reason));
    } finally {
      sendingIds.current.delete(pendingId);
      setBusy(false);
    }
  };

  /** Открывает диалог по номеру или контакту и сразу показывает его. */
  const beginChat = async (
    body: { phone?: string; userId?: string; },
    title: string,
  ): Promise<void> => {
    if (import.meta.env.DEV && previewRef.current) {
      const chat = previewChat(title);
      dispatch(chatUpserted(chat));
      setDrafting(false);
      await openChat(chat.id);
      return;
    }
    try {
      const opened = await take(
        dispatch(bridgeApi.endpoints.openDialog.initiate(body)),
      );
      dispatch(chatUpserted(opened.chat));
      setDrafting(false);
      await openChat(opened.chat.id);
    } catch (reason) {
      throw toApiError(reason);
    }
  };

  const openChatRow = chats.find(chat => chat.id === openId) ?? null;

  if (phase === 'boot') {
    return <p className="gate" role="status">Открываю чаты…</p>;
  }
  if (phase === 'gate') {
    return <p className="gate">{gate}</p>;
  }
  if (phase === 'login') {
    return (
      <ConfigProvider locale={ruRU} theme={antdTheme(colors)}>
        <LoginScreen onLinked={finishLogin} />
      </ConfigProvider>
    );
  }

  return (
    <ConfigProvider locale={ruRU} theme={antdTheme(colors)}>
      <main className="app">
        {!openChatRow && !drafting ? (
        <div className="app-pane">
          <Suspense fallback={<p className="older">загрузка</p>}>
          <ChatList
            folders={folders}
            folderId={folder}
            chats={chats}
            query={query}
            preview={preview}
            onQuery={setQuery}
            onFolder={setFolder}
            onOpen={id => {
              openChat(id).catch(() => undefined);
            }}
            onOpenMessage={(chatId, messageId) => {
              openChatMessage(chatId, messageId).catch(() => undefined);
            }}
            onRefresh={() => {
              refreshList(true).catch(reason => setError(gateText(reason)));
            }}
            onNew={() => setDrafting(true)}
          />
          </Suspense>
        </div>
        ) : null}
        {openChatRow ? (
          <div className="app-overlay">
          <Suspense fallback={<p className="gate">Открываю чат…</p>}>
          <ChatScreen
            chat={openChatRow}
            thread={thread}
            reply={reply}
            editing={editing}
            busy={busy}
            onLoadOlder={() => {
              const oldest = thread?.items[0];
              if (!oldest?.time) {
                return;
              }
              loadOlder(openChatRow.id, oldest.time).catch(() => undefined);
            }}
            onLoadAround={messageId => {
              loadAround(openChatRow.id, messageId).catch(() => undefined);
            }}
            onJumpMissed={() => {
              setError('Сообщение не нашлось в истории.');
            }}
            onReply={message => {
              haptic('selection');
              setEditing(null);
              setReply(message);
            }}
            onCancelReply={() => setReply(null)}
            onEdit={message => {
              haptic('selection');
              setReply(null);
              setEditing(message);
            }}
            onCancelEdit={() => setEditing(null)}
            onEditBlocked={message => setError(message)}
            onDelete={message => {
              setDeleting(message);
            }}
            onOpenMedia={attachment => {
              if (attachment.kind === 'photo' || attachment.kind === 'video') {
                setViewer(attachment);
              }
            }}
            onSend={(text, files, voice) => {
              if (editing) {
                saveEdit(text).catch(() => {
                  noteEditTap('save throw');
                  failEditTap();
                  setError('Не удалось изменить сообщение.');
                });
                return;
              }
              send(text, files, voice).catch(() => undefined);
            }}
            onRetry={pendingId => {
              retrySend(pendingId).catch(() => undefined);
            }}
            focusMessageId={focusMessageId}
          />
          </Suspense>
          </div>
        ) : null}
        {drafting && !openChatRow ? (
          <NewChat preview={preview} onStart={beginChat} />
        ) : null}
        {viewer ? (
          <MediaViewer attachment={viewer} onClose={() => setViewer(null)} />
        ) : null}
        {deleting ? (
          <DeleteConfirm
            onDeleteAll={() => {
              confirmDelete(false).catch(() => undefined);
            }}
            onDeleteMine={() => {
              confirmDelete(true).catch(() => undefined);
            }}
            onClose={() => setDeleting(null)}
          />
        ) : null}
        {error ? <p className="toast">{error}</p> : null}
      </main>
    </ConfigProvider>
  );
};

/** Токены Ant Design из цветов Telegram. */
const antdTheme = (colors: TelegramColorsInterface) => {
  return {
    algorithm:
      colors.scheme === 'light' ? theme.defaultAlgorithm : theme.darkAlgorithm,
    token: {
      colorPrimary: colors.button,
      colorBgBase: colors.bg,
      colorText: colors.text,
      colorTextSecondary: colors.hint,
      colorBgContainer: colors.secondary,
      colorBgElevated: colors.secondary,
      borderRadius: 16,
      fontSize: 16,
    },
  };
};

/** Разовый запрос RTK Query, который надо дождаться и отпустить. */
interface TakenRequestInterface<T> {
  unwrap: () => Promise<T>;
  unsubscribe?: () => void;
}

/**
 * Ждёт разовый запрос и сразу снимает подписку кэша, если она есть.
 *
 * @param request - Результат initiate.
 * @returns Данные ответа.
 */
const take = async <T,>(request: TakenRequestInterface<T>): Promise<T> => {
  try {
    return await request.unwrap();
  } finally {
    if (request.unsubscribe) {
      request.unsubscribe();
    }
  }
};

/**
 * Ставит отметку прочтения. Ошибка не мешает читать чат.
 *
 * @param dispatch - Диспетчер.
 * @param chatId - Чат.
 * @param messageId - До какого сообщения.
 */
const rememberRead = (
  dispatch: ReturnType<typeof useAppDispatch>,
  chatId: string,
  messageId: string,
): void => {
  take(
    dispatch(bridgeApi.endpoints.markRead.initiate({ chatId, messageId })),
  ).catch(() => undefined);
};

/** Строка чата, которого ещё нет на сервере: только предпросмотр. */
const previewChat = (title: string): ChatSummaryInterface => {
  return {
    id: String(Date.now()),
    title,
    type: 'DIALOG',
    preview: '',
    time: Date.now(),
    unread: 0,
    muted: false,
    hasAvatar: false,
    avatarVersion: '',
  };
};

/** Черновик исходящего, чтобы повтор не собирал файлы заново. */
interface SendDraftInterface {
  chatId: string;
  text: string;
  replyTo: string | null;
  files: File[];
  voice: { blob: Blob; durationMs: number; } | null;
}

/**
 * Шлёт черновик и подменяет заготовку ответом сервера.
 *
 * @param dispatch - Диспетчер стора.
 * @param pendingId - Временный id пузыря.
 * @param draft - Текст, ответ и файлы. Пусто, если черновик уже сняли.
 * @returns Пусто после сверки пузыря с ответом сервера.
 */
const deliverDraft = async (
  dispatch: ReturnType<typeof useAppDispatch>,
  pendingId: string,
  draft: SendDraftInterface | undefined,
): Promise<void> => {
  if (draft === undefined) {
    throw new ApiError(0, 'send_failed');
  }
  const sent = await take(
    dispatch(
      bridgeApi.endpoints.sendMessage.initiate({
        chatId: draft.chatId,
        pendingId,
        text: draft.text,
        replyTo: draft.replyTo,
        files: draft.files,
        voice: draft.voice,
      }),
    ),
  );
  dispatch(messageReconciled({ pendingId, message: sent }));
};

/** Временный id оптимистичного пузыря. */
const nextPendingId = (): string => {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `pending:${crypto.randomUUID()}`;
  }
  return `pending:${Date.now()}:${Math.random().toString(16).slice(2)}`;
};

/**
 * Пузырь, который виден сразу. Серверный id потом занимает его место.
 *
 * @param chatId - Чат.
 * @param pendingId - Временный id.
 * @param text - Текст, тот же, что уйдёт на сервер.
 * @param reply - Сообщение, на которое отвечают.
 * @returns Сообщение для стора.
 */
const pendingMessage = (
  chatId: string,
  pendingId: string,
  text: string,
  reply: ChatMessageInterface | null,
): ChatMessageInterface => {
  return {
    id: pendingId,
    chatId,
    senderId: null,
    senderName: null,
    text,
    time: Date.now(),
    own: true,
    read: false,
    edited: false,
    reply: reply
      ? quoteFrom(
          reply.id,
          reply.text,
          reply.own,
          reply.senderName,
          reply.attachments[0] ? reply.attachments[0].kind : null,
          reply.attachments[0] ? reply.attachments[0].name : null,
        )
      : null,
    forward: null,
    attachments: [],
    reactions: emptyReactions(),
    sendState: MessageSendStateEnum.PENDING,
  };
};

/** Пузырь для режима предпросмотра, когда сервера нет. */
const localMessage = (
  chatId: string,
  text: string,
  reply: ChatMessageInterface | null,
): ChatMessageInterface => {
  return pendingMessage(chatId, String(Date.now()), text, reply);
};
