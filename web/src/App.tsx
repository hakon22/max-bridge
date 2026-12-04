import {ConfigProvider, theme} from "antd";
import ruRU from "antd/locale/ru_RU";
import {useCallback, useEffect, useRef, useState} from "react";

import {api, gateText, setInitData} from "./api";
import {ChatList} from "./components/ChatList";
import {ChatScreen} from "./components/ChatScreen";
import {MediaViewer} from "./components/MediaViewer";
import {NewChat} from "./components/NewChat";
import {useSocket} from "./hooks/useSocket";
import {applyLiveEvent, mergePage, type LiveState} from "./live";
import {bindBack, bootTelegram, haptic, readTheme, type TelegramColors} from "./telegram";
import type {Attachment, ChatBundle, ChatMessage, ChatSummary, HistoryPage, LiveEvent, Thread} from "./types";

const emptyThread: Thread = {items: [], hasMore: true, loading: false};

/** Mini App: список чатов и переписка своего MAX. */
export function App() {
  const [phase, setPhase] = useState<"boot" | "gate" | "ready">("boot");
  const [gate, setGate] = useState("");
  const [bundle, setBundle] = useState<ChatBundle | null>(null);
  const [desk, setDesk] = useState<LiveState>({chats: [], threads: {}});
  const [openId, setOpenId] = useState<number | null>(null);
  const [query, setQuery] = useState("");
  const [folder, setFolder] = useState("all");
  const [reply, setReply] = useState<ChatMessage | null>(null);
  const [viewer, setViewer] = useState<Attachment | null>(null);
  const [drafting, setDrafting] = useState(false);
  const [colors, setColors] = useState<TelegramColors>(() => readTheme());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [preview, setPreview] = useState(false);
  const openRef = useRef<number | null>(null);
  const previewRef = useRef(false);
  openRef.current = openId;
  previewRef.current = preview;

  useEffect(() => {
      const initData = bootTelegram();
      setColors(readTheme());
    let cancel = false;
    void (async () => {
      if (import.meta.env.DEV) {
        const params = new URLSearchParams(location.search);
        if (params.has("preview")) {
          const mod = await import("./preview");
          if (cancel) return;
          const demo = mod.previewBundle();
          setPreview(true);
          setBundle(demo);
          setDesk({chats: demo.chats, threads: {}});
          setPhase("ready");
          return;
        }
      }
      if (!initData) {
        setGate("Откройте чаты из Telegram.");
        setPhase("gate");
        return;
      }
      setInitData(initData);
      try {
        const session = await api<{linked: boolean}>("/api/telegram/webapp/session", {
          method: "POST",
          body: JSON.stringify({init_data: initData}),
        });
        if (!session.linked) {
          setGate("Привяжите MAX командой /link в боте.");
          setPhase("gate");
          return;
        }
        const list = await api<ChatBundle>("/api/chats");
        if (cancel) return;
        setBundle(list);
        setDesk({chats: list.chats, threads: {}});
        setPhase("ready");
      } catch (reason) {
        if (cancel) return;
        setGate(gateText(reason));
        setPhase("gate");
      }
    })();
    return () => {
      cancel = true;
    };
  }, []);

  useEffect(() => {
    const fit = () => {
      const next = window.visualViewport?.height ?? window.innerHeight;
      document.documentElement.style.setProperty("--app-height", `${next}px`);
    };
    fit();
    window.visualViewport?.addEventListener("resize", fit);
    window.visualViewport?.addEventListener("scroll", fit);
    return () => {
      window.visualViewport?.removeEventListener("resize", fit);
      window.visualViewport?.removeEventListener("scroll", fit);
    };
  }, []);

  const refreshList = useCallback(async (force: boolean) => {
    if (previewRef.current) return;
    const list = await api<ChatBundle>(force ? "/api/chats?fresh=1" : "/api/chats");
    setBundle(list);
    setDesk((current) => ({...current, chats: list.chats}));
  }, []);

  const onEvent = useCallback(
    (event: LiveEvent) => {
      if (event.type === "ready") return;
      if (event.type === "message" && event.message.chatId === openRef.current) {
        void markRead(event.message.chatId, event.message.id);
      }
      setDesk((current) => {
        const chatId = event.type === "message" ? event.message.chatId : null;
        if (chatId != null && !current.chats.some((chat) => chat.id === chatId)) {
          queueMicrotask(() => void refreshList(false));
        }
        return applyLiveEvent(current, event, openRef.current);
      });
    },
    [refreshList],
  );

  useSocket(phase === "ready" && !preview, onEvent);

  useEffect(() => {
    if (openId == null && !viewer && !drafting) return;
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
  async function openChat(id: number): Promise<void> {
    haptic("light");
    setOpenId(id);
    setReply(null);
    setError("");
    setDesk((current) => ({
      ...current,
      chats: current.chats.map((chat) => (chat.id === id ? {...chat, unread: 0} : chat)),
    }));
    if (!desk.threads[id]) await loadOlder(id, null);
  }

  /** Просит предыдущую страницу. before=null — самая свежая. */
  async function loadOlder(id: number, before: number | null): Promise<void> {
    if (import.meta.env.DEV && previewRef.current) {
      const mod = await import("./preview");
      setDesk((current) => ({
        ...current,
        threads: {
          ...current.threads,
          [id]: mergePage(current.threads[id], {messages: mod.previewMessages(id), hasMore: false}),
        },
      }));
      return;
    }
    setDesk((current) => ({
      ...current,
      threads: {
        ...current.threads,
        [id]: {...(current.threads[id] ?? emptyThread), loading: true},
      },
    }));
    try {
      const query = before == null ? "" : `?before=${before}`;
      const page = await api<HistoryPage>(`/api/chats/${id}/messages${query}`);
      setDesk((current) => ({
        ...current,
        threads: {...current.threads, [id]: mergePage(current.threads[id], page)},
      }));
      const last = [...page.messages].sort((a, b) => a.time - b.time).at(-1);
      if (before == null && last) await markRead(id, last.id);
    } catch (reason) {
      setDesk((current) => ({
        ...current,
        threads: {
          ...current.threads,
          [id]: {...(current.threads[id] ?? emptyThread), loading: false},
        },
      }));
      setError(gateText(reason));
    }
  }

  /** Отправляет текст, файлы или голосовое и сразу показывает свой пузырь. */
  async function send(
    text: string,
    files: File[],
    voice: {blob: Blob; durationMs: number} | null,
  ): Promise<void> {
    if (openId == null) return;
    if (import.meta.env.DEV && previewRef.current) {
      const local = localMessage(openId, text, reply);
      setDesk((current) => applyLiveEvent(current, {type: "message", message: local}, openId));
      setReply(null);
      return;
    }
    setBusy(true);
    setError("");
    try {
      const message = await postMessage(openId, text, reply?.id ?? null, files, voice);
      setDesk((current) => applyLiveEvent(current, {type: "message", message}, openId));
      setReply(null);
      haptic("success");
    } catch (reason) {
      setError(gateText(reason));
    } finally {
      setBusy(false);
    }
  }

  /** Открывает диалог по номеру или контакту и сразу показывает его. */
  async function beginChat(body: {phone?: string; userId?: number}, title: string): Promise<void> {
    if (import.meta.env.DEV && previewRef.current) {
      const chat = previewChat(title);
      setDesk((current) => ({...current, chats: [chat, ...current.chats]}));
      setDrafting(false);
      await openChat(chat.id);
      return;
    }
    const opened = await api<{chat: ChatSummary}>("/api/chats/open", {
      method: "POST",
      body: JSON.stringify(body),
    });
    setDesk((current) => ({
      ...current,
      chats: [opened.chat, ...current.chats.filter((chat) => chat.id !== opened.chat.id)],
    }));
    setDrafting(false);
    await openChat(opened.chat.id);
  }

  const openChatRow = desk.chats.find((chat) => chat.id === openId) ?? null;

  if (phase === "boot") return <p className="gate">Открываю чаты…</p>;
  if (phase === "gate" || !bundle) return <p className="gate">{gate}</p>;

  return (
    <ConfigProvider locale={ruRU} theme={antdTheme(colors)}>
    <main className="app">
      {openChatRow ? (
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
            if (!oldest?.time) return;
            void loadOlder(openChatRow.id, oldest.time);
          }}
          onReply={(message) => {
            haptic("selection");
            setReply(message);
          }}
          onCancelReply={() => setReply(null)}
          onOpenMedia={(attachment) => {
            if (attachment.kind === "photo" || attachment.kind === "video") setViewer(attachment);
          }}
          onSend={(text, files, voice) => void send(text, files, voice)}
        />
      ) : drafting ? (
        <NewChat preview={preview} onBack={() => setDrafting(false)} onStart={beginChat} />
      ) : (
        <ChatList
          folders={bundle.folders}
          folderId={folder}
          chats={desk.chats}
          query={query}
          onQuery={setQuery}
          onFolder={setFolder}
          onOpen={(id) => void openChat(id)}
          onRefresh={() => void refreshList(true).catch((reason) => setError(gateText(reason)))}
          onNew={() => setDrafting(true)}
        />
      )}
      {viewer ? <MediaViewer attachment={viewer} onClose={() => setViewer(null)} /> : null}
      {error ? <p className="toast">{error}</p> : null}
    </main>
    </ConfigProvider>
  );
}

/** Токены Ant Design из цветов Telegram. */
function antdTheme(colors: TelegramColors) {
  return {
    algorithm: colors.scheme === "light" ? theme.defaultAlgorithm : theme.darkAlgorithm,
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
function previewChat(title: string): ChatSummary {
  return {
    id: Date.now(),
    title,
    type: "DIALOG",
    preview: "",
    time: Date.now(),
    unread: 0,
    muted: false,
    hasAvatar: false,
    avatarVersion: "",
  };
}

/** Ставит отметку прочтения. Ошибка не мешает читать чат. */
async function markRead(chatId: number | null, messageId: number): Promise<void> {
  if (chatId == null) return;
  try {
    await api(`/api/chats/${chatId}/read`, {
      method: "POST",
      body: JSON.stringify({messageId}),
    });
  } catch {
    return;
  }
}

/** Собирает JSON или форму и отдаёт сообщение, которое вернул сервер. */
async function postMessage(
  chatId: number,
  text: string,
  replyTo: number | null,
  files: File[],
  voice: {blob: Blob; durationMs: number} | null,
): Promise<ChatMessage> {
  if (files.length === 0 && !voice) {
    return api<ChatMessage>(`/api/chats/${chatId}/messages`, {
      method: "POST",
      body: JSON.stringify({text, replyTo}),
    });
  }
  const form = new FormData();
  form.set("text", text);
  if (replyTo != null) form.set("replyTo", String(replyTo));
  for (const file of files) form.append("files", file);
  if (voice) {
    const named = new File([voice.blob], "voice.webm", {type: voice.blob.type || "audio/webm"});
    form.set("voice", named);
    form.set("voiceDuration", String(voice.durationMs));
  }
  return api<ChatMessage>(`/api/chats/${chatId}/messages`, {method: "POST", body: form});
}

/** Пузырь для режима предпросмотра, когда сервера нет. */
function localMessage(chatId: number, text: string, reply: ChatMessage | null): ChatMessage {
  return {
    id: Date.now(),
    chatId,
    senderId: 1,
    senderName: "Я",
    text,
    time: Date.now(),
    own: true,
    read: false,
    edited: false,
    reply: reply
      ? {messageId: reply.id, text: reply.text || "вложение", senderName: reply.senderName}
      : null,
    attachments: [],
  };
}
