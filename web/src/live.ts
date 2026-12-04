import type {ChatMessage, ChatSummary, LiveEvent, Thread} from "./types";

/** Лента и список, которые двигает сокет. */
export interface LiveState {
  chats: ChatSummary[];
  threads: Record<number, Thread>;
}

/**
 * Кладёт событие сокета в список и открытую ленту.
 * Непрочитанные растут, только если этот чат сейчас не на экране.
 */
export function applyLiveEvent(state: LiveState, event: LiveEvent, openId: number | null): LiveState {
  if (event.type === "message") return insertMessage(state, event.message, openId);
  if (event.type === "edit") return replaceMessage(state, event.message);
  if (event.type === "delete") return dropMessages(state, event.chatId, event.messageIds);
  if (event.type === "read") return markRead(state, event.chatId, event.userId, event.mark);
  if (event.type === "profile") return renameChat(state, event.chatId, event.title, event.hasAvatar, event.avatarVersion);
  return state;
}

function insertMessage(state: LiveState, message: ChatMessage, openId: number | null): LiveState {
  const chatId = message.chatId;
  if (chatId == null) return state;
  const chats = state.chats.map((chat) => {
    if (chat.id !== chatId) return chat;
    const unread = openId === chatId || message.own ? chat.unread : chat.unread + 1;
    return {...chat, preview: message.text || chat.preview, time: message.time, unread};
  });
  const thread = state.threads[chatId];
  if (!thread) return {...state, chats};
  if (thread.items.some((item) => item.id === message.id)) return {...state, chats};
  const items = [...thread.items, message].sort(byTime);
  return {...state, chats, threads: {...state.threads, [chatId]: {...thread, items}}};
}

function replaceMessage(state: LiveState, message: ChatMessage): LiveState {
  const chatId = message.chatId;
  if (chatId == null) return state;
  const thread = state.threads[chatId];
  if (!thread) return state;
  const items = thread.items.map((item) => (item.id === message.id ? message : item));
  const last = items.at(-1);
  const chats = state.chats.map((chat) =>
    chat.id === chatId && last?.id === message.id ? {...chat, preview: message.text} : chat,
  );
  return {...state, chats, threads: {...state.threads, [chatId]: {...thread, items}}};
}

function dropMessages(state: LiveState, chatId: number | null, ids: number[]): LiveState {
  if (chatId == null) return state;
  const thread = state.threads[chatId];
  if (!thread) return state;
  const gone = new Set(ids);
  const items = thread.items.filter((item) => !gone.has(item.id));
  return {...state, threads: {...state.threads, [chatId]: {...thread, items}}};
}

function markRead(state: LiveState, chatId: number | null, userId: number | null, mark: number | null): LiveState {
  if (chatId == null || mark == null) return state;
  const thread = state.threads[chatId];
  if (!thread) return state;
  const items = thread.items.map((item) => {
    if (!item.own || item.senderId === userId) return item;
    const stamp = item.time > 10_000_000_000 ? item.time : item.id;
    const comparable = mark > 10_000_000_000 ? item.time : stamp;
    return comparable <= mark ? {...item, read: true} : item;
  });
  return {...state, threads: {...state.threads, [chatId]: {...thread, items}}};
}

function renameChat(
  state: LiveState,
  chatId: number,
  title: string,
  hasAvatar: boolean,
  avatarVersion: string,
): LiveState {
  const chats = state.chats.map((chat) =>
    chat.id === chatId ? {...chat, title, hasAvatar, avatarVersion} : chat,
  );
  return {...state, chats};
}

function byTime(left: ChatMessage, right: ChatMessage): number {
  return left.time - right.time || left.id - right.id;
}

/** Склеивает страницу истории с тем, что уже на экране. */
export function mergePage(current: Thread | undefined, page: {messages: ChatMessage[]; hasMore: boolean}): Thread {
  const map = new Map<number, ChatMessage>();
  for (const item of current?.items ?? []) map.set(item.id, item);
  for (const item of page.messages) map.set(item.id, item);
  return {
    items: [...map.values()].sort(byTime),
    hasMore: page.hasMore,
    loading: false,
  };
}
