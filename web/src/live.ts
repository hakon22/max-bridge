import { fillReply } from '@/replyGesture';

import type {
  ChatMessageInterface,
  ChatSummaryInterface,
  LiveEvent,
  ThreadInterface,
} from '@/types';

/** Лента и список, которые двигает сокет. */
export interface LiveStateInterface {
  chats: ChatSummaryInterface[];
  threads: Record<number, ThreadInterface>;
}

/**
 * Кладёт событие сокета в список и открытую ленту.
 * Непрочитанные растут, только если этот чат сейчас не на экране.
 */
export function applyLiveEvent(
  state: LiveStateInterface,
  event: LiveEvent,
  openId: number | null,
): LiveStateInterface {
  if (event.type === 'message') {
    return insertMessage(state, event.message, openId);
  }
  if (event.type === 'edit') {
    return replaceMessage(state, event.message);
  }
  if (event.type === 'delete') {
    return dropMessages(state, event.chatId, event.messageIds);
  }
  if (event.type === 'read') {
    return markRead(state, event.chatId, event.userId, event.mark);
  }
  if (event.type === 'profile') {
    return renameChat(
      state,
      event.chatId,
      event.title,
      event.hasAvatar,
      event.avatarVersion,
    );
  }
  return state;
}

function insertMessage(
  state: LiveStateInterface,
  message: ChatMessageInterface,
  openId: number | null,
): LiveStateInterface {
  const chatId = message.chatId;
  if (chatId === null || chatId === undefined) {
    return state;
  }
  const chats = state.chats.map(chat => {
    if (chat.id !== chatId) {
      return chat;
    }
    const unread =
      openId === chatId || message.own ? chat.unread : chat.unread + 1;
    return {
      ...chat,
      preview: message.text || chat.preview,
      time: message.time,
      unread,
    };
  });
  const thread = state.threads[chatId];
  if (!thread) {
    return { ...state, chats };
  }
  if (thread.items.some(item => item.id === message.id)) {
    let changed = false;
    const items = thread.items.map(item => {
      if (item.id !== message.id) {
        return item;
      }
      const next = fillReply(item, message);
      if (next !== item) {
        changed = true;
      }
      return next;
    });
    if (!changed) {
      return { ...state, chats };
    }
    return {
      ...state,
      chats,
      threads: { ...state.threads, [chatId]: { ...thread, items } },
    };
  }
  const items = [...thread.items, message].sort(byTime);
  return {
    ...state,
    chats,
    threads: { ...state.threads, [chatId]: { ...thread, items } },
  };
}

function replaceMessage(
  state: LiveStateInterface,
  message: ChatMessageInterface,
): LiveStateInterface {
  const chatId = message.chatId;
  if (chatId === null || chatId === undefined) {
    return state;
  }
  const thread = state.threads[chatId];
  if (!thread) {
    return state;
  }
  const items = thread.items.map(item =>
    item.id === message.id ? message : item,
  );
  const last = items.at(-1);
  const chats = state.chats.map(chat =>
    chat.id === chatId && last?.id === message.id
      ? { ...chat, preview: message.text }
      : chat,
  );
  return {
    ...state,
    chats,
    threads: { ...state.threads, [chatId]: { ...thread, items } },
  };
}

function dropMessages(
  state: LiveStateInterface,
  chatId: number | null,
  ids: number[],
): LiveStateInterface {
  if (chatId === null || chatId === undefined) {
    return state;
  }
  const thread = state.threads[chatId];
  if (!thread) {
    return state;
  }
  const gone = new Set(ids);
  const items = thread.items.filter(item => !gone.has(item.id));
  return {
    ...state,
    threads: { ...state.threads, [chatId]: { ...thread, items } },
  };
}

function markRead(
  state: LiveStateInterface,
  chatId: number | null,
  userId: number | null,
  mark: number | null,
): LiveStateInterface {
  if (
    chatId === null ||
    chatId === undefined ||
    mark === null ||
    mark === undefined
  ) {
    return state;
  }
  const thread = state.threads[chatId];
  if (!thread) {
    return state;
  }
  const items = thread.items.map(item => {
    if (!item.own || item.senderId === userId) {
      return item;
    }
    const stamp = item.time > 10_000_000_000 ? item.time : item.id;
    const comparable = mark > 10_000_000_000 ? item.time : stamp;
    return comparable <= mark ? { ...item, read: true } : item;
  });
  return {
    ...state,
    threads: { ...state.threads, [chatId]: { ...thread, items } },
  };
}

function renameChat(
  state: LiveStateInterface,
  chatId: number,
  title: string,
  hasAvatar: boolean,
  avatarVersion: string,
): LiveStateInterface {
  const chats = state.chats.map(chat =>
    chat.id === chatId ? { ...chat, title, hasAvatar, avatarVersion } : chat,
  );
  return { ...state, chats };
}

function byTime(
  left: ChatMessageInterface,
  right: ChatMessageInterface,
): number {
  return left.time - right.time || left.id - right.id;
}

/** Склеивает страницу истории с тем, что уже на экране. */
export function mergePage(
  current: ThreadInterface | undefined,
  page: { messages: ChatMessageInterface[]; hasMore: boolean; },
): ThreadInterface {
  const map = new Map<number, ChatMessageInterface>();
  for (const item of current?.items ?? []) {
    map.set(item.id, item);
  }
  for (const item of page.messages) {
    map.set(item.id, item);
  }
  return {
    items: [...map.values()].sort(byTime),
    hasMore: page.hasMore,
    loading: false,
  };
}
