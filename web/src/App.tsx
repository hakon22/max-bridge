import { ConfigProvider, theme } from 'antd';
import ruRU from 'antd/locale/ru_RU';
import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react';

import { ApiError, api, gateText, setInitData } from '@/api';
import { flushClientLog } from '@/clientLog';
import { MediaViewer } from '@/components/MediaViewer';
import { NewChat } from '@/components/NewChat';
import { useSocket } from '@/hooks/useSocket';
import { applyLiveEvent, mergePage, type LiveStateInterface } from '@/live';
import { quoteFrom } from '@/replyGesture';
import { chatIdFromStartParam } from '@/startChat';
import {
  bindBack,
  bootTelegram,
  haptic,
  readStartParam,
  readTheme,
  type TelegramColorsInterface,
} from '@/telegram';

import type {
  AttachmentInterface,
  ChatBundleInterface,
  ChatMessageInterface,
  ChatSummaryInterface,
  HistoryPageInterface,
  LiveEvent,
  ThreadInterface,
} from '@/types';

const ChatList = lazy(() =>
  import('@/components/ChatList').then(module => ({ default: module.ChatList })),
);
const ChatScreen = lazy(() =>
  import('@/components/ChatScreen').then(module => ({ default: module.ChatScreen })),
);

const emptyThread: ThreadInterface = {
  items: [],
  hasMore: true,
  loading: false,
};

/** Результат одного входа: сессия и список чатов. */
interface BootResultInterface {
  linked: boolean;
  list: ChatBundleInterface | null;
}

let bootPromise: Promise<BootResultInterface> | null = null;
let bootToken = '';

/**
 * Один заход на подпись. Повторный вызов при двойном монтировании не шлёт второй запрос.
 * Если подпись ещё не принята, читает её ещё раз.
 *
 * @param initData - Подпись из клиента.
 * @returns Сессия и список, если MAX уже привязан.
 */
const loadDesk = (initData: string): Promise<BootResultInterface> => {
  if (bootPromise && bootToken === initData) {
    return bootPromise;
  }
  bootToken = initData;
  bootPromise = openDesk(initData).catch(error => {
    bootPromise = null;
    bootToken = '';
    throw error;
  });
  return bootPromise;
};

/**
 * Проверяет подпись и забирает список чатов.
 *
 * @param initData - Подпись из клиента.
 * @returns Сессия и список.
 */
const openDesk = async (initData: string): Promise<BootResultInterface> => {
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
  if (!session.linked) {
    return { linked: false, list: null };
  }
  const list = await api<ChatBundleInterface>('/api/chats');
  return { linked: true, list };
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
  const [phase, setPhase] = useState<'boot' | 'gate' | 'ready'>('boot');
  const [gate, setGate] = useState('');
  const [bundle, setBundle] = useState<ChatBundleInterface | null>(null);
  const [desk, setDesk] = useState<LiveStateInterface>({
    chats: [],
    threads: {},
  });
  const [openId, setOpenId] = useState<string | null>(null);
  const [query, setQuery] = useState('');
  const [folder, setFolder] = useState('all');
  const [reply, setReply] = useState<ChatMessageInterface | null>(null);
  const [viewer, setViewer] = useState<AttachmentInterface | null>(null);
  const [drafting, setDrafting] = useState(false);
  const [colors, setColors] = useState<TelegramColorsInterface>(() =>
    readTheme(),
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [preview, setPreview] = useState(false);
  const openRef = useRef<string | null>(null);
  const previewRef = useRef(false);
  openRef.current = openId;
  previewRef.current = preview;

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
          const demo = mod.previewBundle();
          setPreview(true);
          setBundle(demo);
          setDesk({ chats: demo.chats, threads: {} });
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
        const session = await loadDesk(initData);
        if (cancel) {
          return;
        }
        if (!session.linked || !session.list) {
          setGate('Привяжите MAX командой /link в боте.');
          setPhase('gate');
          return;
        }
        setBundle(session.list);
        setDesk({ chats: session.list.chats, threads: {} });
        setPhase('ready');
        const startId = chatIdFromStartParam(readStartParam());
        if (startId && !cancel) {
          setOpenId(startId);
          setReply(null);
          const page = await api<HistoryPageInterface>(
            `/api/chats/${startId}/messages`,
          );
          if (cancel) {
            return;
          }
          setDesk(current => ({
            ...current,
            chats: current.chats.map(chat =>
              chat.id === startId ? { ...chat, unread: 0 } : chat,
            ),
            threads: {
              ...current.threads,
              [startId]: mergePage(undefined, page),
            },
          }));
          const last = [...page.messages].sort((a, b) => a.time - b.time).at(-1);
          if (last) {
            await markRead(startId, last.id);
          }
        }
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
  }, []);

  useEffect(() => {
    const fit = () => {
      const next = window.visualViewport?.height ?? window.innerHeight;
      document.documentElement.style.setProperty('--app-height', `${next}px`);
    };
    fit();
    window.visualViewport?.addEventListener('resize', fit);
    window.visualViewport?.addEventListener('scroll', fit);
    return () => {
      window.visualViewport?.removeEventListener('resize', fit);
      window.visualViewport?.removeEventListener('scroll', fit);
    };
  }, []);

  const refreshList = useCallback(async (force: boolean) => {
    if (previewRef.current) {
      return;
    }
    const list = await api<ChatBundleInterface>(
      force ? '/api/chats?fresh=1' : '/api/chats',
    );
    setBundle(list);
    setDesk(current => ({ ...current, chats: list.chats }));
  }, []);

  const onEvent = useCallback(
    (event: LiveEvent) => {
      if (event.type === 'ready') {
        return;
      }
      if (
        event.type === 'message' &&
        event.message.chatId === openRef.current
      ) {
        markRead(event.message.chatId, event.message.id).catch(() => undefined);
      }
      setDesk(current => {
        const chatId = event.type === 'message' ? event.message.chatId : null;
        if (
          chatId !== null &&
          chatId !== undefined &&
          !current.chats.some(chat => chat.id === chatId)
        ) {
          queueMicrotask(() => {
            refreshList(false).catch(() => undefined);
          });
        }
        return applyLiveEvent(current, event, openRef.current);
      });
    },
    [refreshList],
  );

  useSocket(phase === 'ready' && !preview, onEvent);

  useEffect(() => {
    if ((openId === null || openId === undefined) && !viewer && !drafting) {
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
      setOpenId(null);
      setReply(null);
    });
  }, [openId, viewer, drafting]);

  /** Открывает чат и подгружает последнюю страницу, если её ещё нет. */
  async function openChat(id: string): Promise<void> {
    haptic('light');
    setOpenId(id);
    setReply(null);
    setError('');
    setDesk(current => ({
      ...current,
      chats: current.chats.map(chat =>
        chat.id === id ? { ...chat, unread: 0 } : chat,
      ),
    }));
    if (!desk.threads[id]) {
      await loadOlder(id, null);
    }
  }

  /** Просит предыдущую страницу. before=null — самая свежая. */
  async function loadOlder(id: string, before: number | null): Promise<void> {
    if (import.meta.env.DEV && previewRef.current) {
      if (new URLSearchParams(window.location.search).has('loading')) {
        setDesk(current => ({
          ...current,
          threads: {
            ...current.threads,
            [id]: {
              ...(current.threads[id] ?? emptyThread),
              loading: true,
            },
          },
        }));
        return;
      }
      const mod = await import('@/preview');
      setDesk(current => ({
        ...current,
        threads: {
          ...current.threads,
          [id]: mergePage(current.threads[id], {
            messages: mod.previewMessages(id),
            hasMore: false,
          }),
        },
      }));
      return;
    }
    setDesk(current => ({
      ...current,
      threads: {
        ...current.threads,
        [id]: { ...(current.threads[id] ?? emptyThread), loading: true },
      },
    }));
    try {
      const query =
        before === null || before === undefined ? '' : `?before=${before}`;
      const page = await api<HistoryPageInterface>(
        `/api/chats/${id}/messages${query}`,
      );
      setDesk(current => ({
        ...current,
        threads: {
          ...current.threads,
          [id]: mergePage(current.threads[id], page),
        },
      }));
      const last = [...page.messages].sort((a, b) => a.time - b.time).at(-1);
      if ((before === null || before === undefined) && last) {
        await markRead(id, last.id);
      }
    } catch (reason) {
      setDesk(current => ({
        ...current,
        threads: {
          ...current.threads,
          [id]: { ...(current.threads[id] ?? emptyThread), loading: false },
        },
      }));
      setError(gateText(reason));
    }
  }

  /** Отправляет текст, файлы или голосовое и сразу показывает свой пузырь. */
  async function send(
    text: string,
    files: File[],
    voice: { blob: Blob; durationMs: number; } | null,
  ): Promise<void> {
    if (openId === null || openId === undefined) {
      return;
    }
    if (import.meta.env.DEV && previewRef.current) {
      const local = localMessage(openId, text, reply);
      setDesk(current =>
        applyLiveEvent(current, { type: 'message', message: local }, openId),
      );
      setReply(null);
      return;
    }
    setBusy(true);
    setError('');
    try {
      const sent = await postMessage(
        openId,
        text,
        reply?.id ?? null,
        files,
        voice,
      );
      setDesk(current =>
        applyLiveEvent(current, { type: 'message', message: sent }, openId),
      );
      setReply(null);
      haptic('success');
    } catch (reason) {
      setError(gateText(reason));
    } finally {
      setBusy(false);
    }
  }

  /** Открывает диалог по номеру или контакту и сразу показывает его. */
  async function beginChat(
    body: { phone?: string; userId?: string; },
    title: string,
  ): Promise<void> {
    if (import.meta.env.DEV && previewRef.current) {
      const chat = previewChat(title);
      setDesk(current => ({ ...current, chats: [chat, ...current.chats] }));
      setDrafting(false);
      await openChat(chat.id);
      return;
    }
    const opened = await api<{ chat: ChatSummaryInterface; }>(
      '/api/chats/open',
      {
        method: 'POST',
        body: JSON.stringify(body),
      },
    );
    setDesk(current => ({
      ...current,
      chats: [
        opened.chat,
        ...current.chats.filter(chat => chat.id !== opened.chat.id),
      ],
    }));
    setDrafting(false);
    await openChat(opened.chat.id);
  }

  const openChatRow = desk.chats.find(chat => chat.id === openId) ?? null;

  if (phase === 'boot') {
    return <p className="gate">Открываю чаты…</p>;
  }
  if (phase === 'gate' || !bundle) {
    return <p className="gate">{gate}</p>;
  }

  return (
    <ConfigProvider locale={ruRU} theme={antdTheme(colors)}>
      <main className="app">
        <div hidden={Boolean(openChatRow) || drafting}>
          <Suspense fallback={<p className="older">загрузка</p>}>
          <ChatList
            folders={bundle.folders}
            folderId={folder}
            chats={desk.chats}
            query={query}
            onQuery={setQuery}
            onFolder={setFolder}
            onOpen={id => {
              openChat(id).catch(() => undefined);
            }}
            onRefresh={() => {
              refreshList(true).catch(reason => setError(gateText(reason)));
            }}
            onNew={() => setDrafting(true)}
          />
          </Suspense>
        </div>
        {openChatRow ? (
          <Suspense fallback={<p className="gate">Открываю чат…</p>}>
          <ChatScreen
            chat={openChatRow}
            thread={desk.threads[openChatRow.id]}
            reply={reply}
            busy={busy}
            onBack={() => {
              setOpenId(null);
              setReply(null);
            }}
            onLoadOlder={() => {
              const thread = desk.threads[openChatRow.id];
              const oldest = thread?.items[0];
              if (!oldest?.time) {
                return;
              }
              loadOlder(openChatRow.id, oldest.time).catch(() => undefined);
            }}
            onReply={message => {
              haptic('selection');
              setReply(message);
            }}
            onCancelReply={() => setReply(null)}
            onOpenMedia={attachment => {
              if (attachment.kind === 'photo' || attachment.kind === 'video') {
                setViewer(attachment);
              }
            }}
            onSend={(text, files, voice) => {
              send(text, files, voice).catch(() => undefined);
            }}
          />
          </Suspense>
        ) : null}
        {drafting && !openChatRow ? (
          <NewChat
            preview={preview}
            onBack={() => setDrafting(false)}
            onStart={beginChat}
          />
        ) : null}
        {viewer ? (
          <MediaViewer attachment={viewer} onClose={() => setViewer(null)} />
        ) : null}
        {error ? <p className="toast">{error}</p> : null}
      </main>
    </ConfigProvider>
  );
};

/** Токены Ant Design из цветов Telegram. */
function antdTheme(colors: TelegramColorsInterface) {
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
}

/** Строка чата, которого ещё нет на сервере: только предпросмотр. */
function previewChat(title: string): ChatSummaryInterface {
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
}

/** Ставит отметку прочтения. Ошибка не мешает читать чат. */
async function markRead(
  chatId: string | null,
  messageId: string,
): Promise<void> {
  if (chatId === null || chatId === undefined) {
    return;
  }
  try {
    await api(`/api/chats/${chatId}/read`, {
      method: 'POST',
      body: JSON.stringify({ messageId }),
    });
  } catch {
    return;
  }
}

/** Собирает JSON или форму и отдаёт сообщение, которое вернул сервер. */
async function postMessage(
  chatId: string,
  text: string,
  replyTo: string | null,
  files: File[],
  voice: { blob: Blob; durationMs: number; } | null,
): Promise<ChatMessageInterface> {
  if (files.length === 0 && !voice) {
    return api<ChatMessageInterface>(`/api/chats/${chatId}/messages`, {
      method: 'POST',
      body: JSON.stringify({ text, replyTo }),
    });
  }
  const form = new FormData();
  form.set('text', text);
  if (replyTo !== null && replyTo !== undefined) {
    form.set('replyTo', String(replyTo));
  }
  for (const file of files) {
    form.append('files', file);
  }
  if (voice) {
    const named = new File([voice.blob], 'voice.webm', {
      type: voice.blob.type || 'audio/webm',
    });
    form.set('voice', named);
    form.set('voiceDuration', String(voice.durationMs));
  }
  return api<ChatMessageInterface>(`/api/chats/${chatId}/messages`, {
    method: 'POST',
    body: form,
  });
}

/** Пузырь для режима предпросмотра, когда сервера нет. */
function localMessage(
  chatId: string,
  text: string,
  reply: ChatMessageInterface | null,
): ChatMessageInterface {
  return {
    id: String(Date.now()),
    chatId,
    senderId: '1',
    senderName: 'Я',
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
        )
      : null,
    attachments: [],
  };
}
