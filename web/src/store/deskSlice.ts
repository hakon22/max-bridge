import { createEntityAdapter, createSelector, createSlice } from '@reduxjs/toolkit';

import { chatRowPreview } from '@/chatPreview';
import { emptyReactions } from '@/reactions';
import { mergeLiveMessage } from '@/replyGesture';
import { activeTypers, dropTyper, rememberTyper } from '@/typing';

import type { MessageSendStateEnum } from '@/MessageSendStateEnum';
import type {
  ChatBundleInterface,
  ChatMessageInterface,
  ChatSummaryInterface,
  LiveEvent,
  MessageReactionsInterface,
  PeerPresenceInterface,
  ThreadInterface,
} from '@/types';
import type { TypingPeerInterface } from '@/typing';
import type { EntityState, PayloadAction } from '@reduxjs/toolkit';

/** Служебные поля ленты одного чата. Сами сообщения лежат в адаптере. */
interface ThreadMetaInterface {
  hasMore: boolean;
  loading: boolean;
}

/** Страница истории, которую надо склеить с тем, что уже на экране. */
interface PagePayloadInterface {
  chatId: string;
  messages: ChatMessageInterface[];
  hasMore: boolean;
}

/** Серверное сообщение вместо оптимистичной заготовки. */
interface ReconcilePayloadInterface {
  pendingId: string;
  message: ChatMessageInterface;
}

/** Какое сообщение убрать из ленты. */
interface DropPayloadInterface {
  messageId: string;
}

/** Какая заготовка сменила состояние отправки. */
interface SendStatePayloadInterface {
  messageId: string;
  sendState: MessageSendStateEnum;
}

/** Локальное или серверное обновление реакций. */
interface ReactionPatchPayloadInterface {
  messageId: string;
  reactions: MessageReactionsInterface;
}

/** Чаты, сообщения и открытый чат. Один источник для списка и ленты. */
interface DeskStateInterface {
  chats: EntityState<ChatSummaryInterface, string>;
  messages: EntityState<ChatMessageInterface, string>;
  threads: Record<string, ThreadMetaInterface>;
  folders: ChatBundleInterface['folders'];
  me: ChatBundleInterface['me'] | null;
  openChatId: string | null;
  /** Превью с сервера или с подтверждённого сообщения. Заготовка его не переписывает. */
  listPreview: Record<string, string>;
  listTime: Record<string, number | null>;
  /** id сообщения, из которого взято превью. null — превью пришло списком чатов. */
  listMessageId: Record<string, string | null>;
  /** Присутствие собеседника по id чата (только DIALOG). */
  peerPresence: Record<string, PeerPresenceInterface>;
  /** Кто печатает в чате. */
  typing: Record<string, TypingPeerInterface[]>;
  /** Часы для истечения набора. */
  typingClock: number;
}

const chatsAdapter = createEntityAdapter<ChatSummaryInterface, string>({
  selectId: chat => chat.id,
  sortComparer: (left, right) =>
    (right.time ?? 0) - (left.time ?? 0) || compareId(right.id, left.id),
});

const messagesAdapter = createEntityAdapter<ChatMessageInterface, string>({
  selectId: message => message.id,
  sortComparer: (left, right) =>
    left.time - right.time || compareId(left.id, right.id),
});

const initialState: DeskStateInterface = {
  chats: chatsAdapter.getInitialState(),
  messages: messagesAdapter.getInitialState(),
  threads: {},
  folders: [],
  me: null,
  openChatId: null,
  listPreview: {},
  listTime: {},
  listMessageId: {},
  peerPresence: {},
  typing: {},
  typingClock: 0,
};

/**
 * Кладёт список чатов с сервера. Сообщения ленты не трогает.
 *
 * @param state - Стол.
 * @param action - Ответ /api/chats.
 */
/**
 * Сбрасывает чаты и ленты, когда MAX отвязан.
 *
 * @param state - Стол.
 */
const applyDeskCleared = (state: DeskStateInterface): void => {
  chatsAdapter.removeAll(state.chats);
  messagesAdapter.removeAll(state.messages);
  state.threads = {};
  state.folders = [];
  state.me = null;
  state.openChatId = null;
  state.listPreview = {};
  state.listTime = {};
  state.listMessageId = {};
  state.peerPresence = {};
  state.typing = {};
  state.typingClock = 0;
};

const applyChatsLoaded = (
  state: DeskStateInterface,
  action: PayloadAction<ChatBundleInterface>,
): void => {
  chatsAdapter.setAll(state.chats, action.payload.chats);
  state.folders = action.payload.folders;
  state.me = action.payload.me;
  for (const item of action.payload.chats) {
    noteList(state, item);
  }
};

/**
 * Добавляет или обновляет одну строку списка.
 *
 * @param state - Стол.
 * @param action - Чат, который только что открыли.
 */
const applyChatUpserted = (
  state: DeskStateInterface,
  action: PayloadAction<ChatSummaryInterface>,
): void => {
  chatsAdapter.upsertOne(state.chats, action.payload);
  noteList(state, action.payload);
};

/**
 * Запоминает открытый чат и гасит непрочитанные.
 *
 * @param state - Стол.
 * @param action - id чата.
 */
const applyChatOpened = (
  state: DeskStateInterface,
  action: PayloadAction<string>,
): void => {
  state.openChatId = action.payload;
  const chat = state.chats.entities[action.payload];
  if (!chat) {
    return;
  }
  chatsAdapter.updateOne(state.chats, {
    id: action.payload,
    changes: { unread: 0 },
  });
};

/**
 * Закрывает чат. Лента остаётся в сторе.
 *
 * @param state - Стол.
 */
const applyChatClosed = (state: DeskStateInterface): void => {
  state.openChatId = null;
};

/**
 * Показывает, что страница истории запрашивается.
 *
 * @param state - Стол.
 * @param action - id чата.
 */
const applyPageRequested = (
  state: DeskStateInterface,
  action: PayloadAction<string>,
): void => {
  const current = state.threads[action.payload];
  state.threads[action.payload] = {
    hasMore: current?.hasMore ?? true,
    loading: true,
  };
};

/**
 * Склеивает страницу с лентой по id. Уже лежащее сообщение не затирается.
 *
 * @param state - Стол.
 * @param action - Страница и id чата.
 */
const applyPageArrived = (
  state: DeskStateInterface,
  action: PayloadAction<PagePayloadInterface>,
): void => {
  const { chatId, messages, hasMore } = action.payload;
  for (const message of messages) {
    keepMessage(state, message);
  }
  state.threads[chatId] = { hasMore, loading: false };
  syncPreview(state, chatId, false);
};

/**
 * Снимает индикатор загрузки, если страница не пришла.
 *
 * @param state - Стол.
 * @param action - id чата.
 */
const applyPageFailed = (
  state: DeskStateInterface,
  action: PayloadAction<string>,
): void => {
  const current = state.threads[action.payload];
  state.threads[action.payload] = {
    hasMore: current?.hasMore ?? true,
    loading: false,
  };
};

/**
 * Кладёт сообщение в ленту и в превью списка.
 *
 * @param state - Стол.
 * @param action - Сообщение с сервера, из сокета или оптимистичное.
 */
const applyMessageAccepted = (
  state: DeskStateInterface,
  action: PayloadAction<ChatMessageInterface>,
): void => {
  acceptMessage(state, action.payload);
};

/**
 * Меняет заготовку на серверное сообщение с тем же смыслом, но другим id.
 *
 * @param state - Стол.
 * @param action - Временный id и ответ сервера.
 */
const applyMessageReconciled = (
  state: DeskStateInterface,
  action: PayloadAction<ReconcilePayloadInterface>,
): void => {
  messagesAdapter.removeOne(state.messages, action.payload.pendingId);
  const message = action.payload.message;
  const chatId = message.chatId;
  if (chatId === null || chatId === undefined) {
    return;
  }
  keepMessage(state, message);
  syncPreview(state, chatId, true);
};

/**
 * Кладёт новую версию уже лежащего сообщения: правка или откат.
 *
 * @param state - Стол.
 * @param action - Сообщение с тем же id.
 */
const applyMessagePatched = (
  state: DeskStateInterface,
  action: PayloadAction<ChatMessageInterface>,
): void => {
  const message = action.payload;
  const existing = state.messages.entities[message.id];
  const chatId = message.chatId ?? existing?.chatId ?? null;
  if (chatId === null || chatId === undefined) {
    return;
  }
  messagesAdapter.upsertOne(
    state.messages,
    normalizeMessage({ ...message, chatId }),
  );
  syncPreview(state, chatId, true);
};

/**
 * Убирает заготовку, если отправка не удалась.
 *
 * @param state - Стол.
 * @param action - id заготовки.
 */
const applyMessageDropped = (
  state: DeskStateInterface,
  action: PayloadAction<DropPayloadInterface>,
): void => {
  const existing = state.messages.entities[action.payload.messageId];
  messagesAdapter.removeOne(state.messages, action.payload.messageId);
  const chatId = existing?.chatId;
  if (chatId === null || chatId === undefined) {
    return;
  }
  syncPreview(state, chatId, true);
};

/**
 * Ставит часы ожидания или ошибку на ещё не подтверждённый пузырь.
 *
 * @param state - Стол.
 * @param action - id заготовки и новое состояние.
 */
const applyMessageSendState = (
  state: DeskStateInterface,
  action: PayloadAction<SendStatePayloadInterface>,
): void => {
  const existing = state.messages.entities[action.payload.messageId];
  if (existing === undefined) {
    return;
  }
  messagesAdapter.updateOne(state.messages, {
    id: action.payload.messageId,
    changes: { sendState: action.payload.sendState },
  });
};

/**
 * Применяет событие сокета к тем же сущностям, что и запросы.
 *
 * @param state - Стол.
 * @param action - Событие.
 */
const applySocketReceived = (
  state: DeskStateInterface,
  action: PayloadAction<LiveEvent>,
): void => {
  const event = action.payload;
  if (event.type === 'message') {
    acceptMessage(state, event.message);
    return;
  }
  if (event.type === 'edit') {
    const chatId = event.message.chatId;
    if (chatId === null || chatId === undefined) {
      return;
    }
    messagesAdapter.upsertOne(state.messages, event.message);
    syncPreview(state, chatId, false);
    return;
  }
  if (event.type === 'delete') {
    if (event.chatId === null || event.chatId === undefined) {
      return;
    }
    messagesAdapter.removeMany(state.messages, event.messageIds);
    syncPreview(state, event.chatId, true);
    return;
  }
  if (event.type === 'read') {
    markRead(state, event.chatId, event.userId, event.mark);
    return;
  }
  if (event.type === 'profile') {
    chatsAdapter.updateOne(state.chats, {
      id: event.chatId,
      changes: {
        title: event.title,
        hasAvatar: event.hasAvatar,
        avatarVersion: event.avatarVersion,
      },
    });
    return;
  }
  if (event.type === 'presence') {
    state.peerPresence[event.chatId] = {
      userId: event.userId,
      online: event.online,
      seenMs: event.seenMs,
      hidden: event.hidden,
    };
    return;
  }
  if (event.type === 'typing') {
    const nowMs = Date.now();
    state.typingClock = nowMs;
    state.typing[event.chatId] = rememberTyper(
      state.typing[event.chatId],
      event.userId,
      event.name,
      nowMs,
    );
    return;
  }
  if (event.type === 'reaction') {
    if (event.messageId === null || event.messageId === undefined) {
      return;
    }
    const row = state.messages.entities[event.messageId];
    if (!row) {
      return;
    }
    messagesAdapter.updateOne(state.messages, {
      id: event.messageId,
      changes: { reactions: event.reactions },
    });
  }
};

/**
 * Меняет реакции одного сообщения без остальной ленты.
 *
 * @param state - Стол.
 * @param action - id и новые счётчики.
 */
const applyMessageReactionsPatched = (
  state: DeskStateInterface,
  action: PayloadAction<ReactionPatchPayloadInterface>,
): void => {
  const row = state.messages.entities[action.payload.messageId];
  if (!row) {
    return;
  }
  messagesAdapter.updateOne(state.messages, {
    id: action.payload.messageId,
    changes: { reactions: action.payload.reactions },
  });
};

/**
 * Сдвигает часы набора и убирает истёкшие записи.
 *
 * @param state - Стол.
 * @param action - Текущее время.
 */
const applyTypingTicked = (
  state: DeskStateInterface,
  action: PayloadAction<number>,
): void => {
  state.typingClock = action.payload;
  for (const chatId of Object.keys(state.typing)) {
    const left = activeTypers(state.typing[chatId], action.payload);
    if (left.length === 0) {
      delete state.typing[chatId];
    } else {
      state.typing[chatId] = left;
    }
  }
};

/**
 * Кладёт ответ GET /presence в стол.
 *
 * @param state - Стол.
 * @param action - Данные с сервера и id чата.
 */
const applyPeerPresenceUpdated = (
  state: DeskStateInterface,
  action: PayloadAction<{ chatId: string; row: PeerPresenceInterface; }>,
): void => {
  state.peerPresence[action.payload.chatId] = action.payload.row;
};

const deskSlice = createSlice({
  name: 'desk',
  initialState,
  reducers: {
    chatsLoaded: applyChatsLoaded,
    chatUpserted: applyChatUpserted,
    chatOpened: applyChatOpened,
    chatClosed: applyChatClosed,
    pageRequested: applyPageRequested,
    pageArrived: applyPageArrived,
    pageFailed: applyPageFailed,
    messageAccepted: applyMessageAccepted,
    messageReconciled: applyMessageReconciled,
    messagePatched: applyMessagePatched,
    messageDropped: applyMessageDropped,
    messageSendState: applyMessageSendState,
    messageReactionsPatched: applyMessageReactionsPatched,
    socketReceived: applySocketReceived,
    peerPresenceUpdated: applyPeerPresenceUpdated,
    typingTicked: applyTypingTicked,
    deskCleared: applyDeskCleared,
  },
});

export const {
  chatsLoaded,
  chatUpserted,
  chatOpened,
  chatClosed,
  pageRequested,
  pageArrived,
  pageFailed,
  messageAccepted,
  messageReconciled,
  messagePatched,
  messageDropped,
  messageSendState,
  messageReactionsPatched,
  socketReceived,
  peerPresenceUpdated,
  typingTicked,
  deskCleared,
} = deskSlice.actions;

export const deskReducer = deskSlice.reducer;

/**
 * Строки списка. Превью берётся из того же сообщения, что лежит в ленте,
 * если оно не старше времени, которое прислал список чатов.
 *
 * @param desk - Состояние стола.
 * @returns Чаты от новых к старым.
 */
export const projectChats = (
  desk: DeskStateInterface,
): ChatSummaryInterface[] => {
  const chats = chatsAdapter.getSelectors().selectAll(desk.chats);
  const messages = messagesAdapter.getSelectors().selectAll(desk.messages);
  const newest = new Map<string, ChatMessageInterface>();
  for (const message of messages) {
    if (message.chatId === null || message.chatId === undefined) {
      continue;
    }
    newest.set(message.chatId, message);
  }
  const rows = chats.map(chat => {
    const row = overlayPreview(chat, newest.get(chat.id));
    if (activeTypers(desk.typing[chat.id], desk.typingClock).length === 0) {
      return row;
    }
    return {
      ...row,
      preview: 'печатает…',
      typing: true,
    };
  });
  return rows.sort(
    (left, right) =>
      (right.time ?? 0) - (left.time ?? 0) || compareId(right.id, left.id),
  );
};

/**
 * Лента одного чата в порядке времени.
 *
 * @param desk - Состояние стола.
 * @param chatId - Открытый чат или null.
 * @returns Лента или undefined, если её ещё не запрашивали.
 */
export const threadOf = (
  desk: DeskStateInterface,
  chatId: string | null,
): ThreadInterface | undefined => {
  if (chatId === null || chatId === undefined) {
    return undefined;
  }
  const meta = desk.threads[chatId];
  const items = messagesAdapter
    .getSelectors()
    .selectAll(desk.messages)
    .filter(item => item.chatId === chatId);
  if (!meta && items.length === 0) {
    return undefined;
  }
  return {
    items,
    hasMore: meta ? meta.hasMore : false,
    loading: meta ? meta.loading : false,
  };
};

/** Список чатов для экрана. */
export const selectChatRows = createSelector(
  [(state: { desk: DeskStateInterface; }) => state.desk],
  projectChats,
);

/** Лента открытого чата. */
export const selectThread = createSelector(
  [
    (state: { desk: DeskStateInterface; }) => state.desk,
    (_state: { desk: DeskStateInterface; }, chatId: string | null) => chatId,
  ],
  threadOf,
);

/** Папки из последнего списка. */
export const selectFolders = (state: { desk: DeskStateInterface; }): ChatBundleInterface['folders'] =>
  state.desk.folders;

/** id чата, который сейчас на экране. */
export const selectOpenChatId = (state: {
  desk: DeskStateInterface;
}): string | null => state.desk.openChatId;

/** Присутствие собеседника для шапки диалога. */
export const selectPeerPresence = (
  state: { desk: DeskStateInterface; },
  chatId: string,
): PeerPresenceInterface | undefined => state.desk.peerPresence[chatId];

/**
 * Кто ещё печатает в этом чате.
 *
 * Истёкшие записи уже отброшены часами стола.
 *
 * @param state - Стол.
 * @param chatId - Чат.
 * @returns Живые записи набора.
 */
export const selectChatTypers = (
  state: { desk: DeskStateInterface; },
  chatId: string,
): TypingPeerInterface[] =>
  activeTypers(state.desk.typing[chatId], state.desk.typingClock);

/**
 * Есть ли сейчас хоть один живой набор.
 *
 * @param state - Стол.
 * @returns true, если в каком-то чате ещё печатают.
 */
export const selectHasTyping = (state: { desk: DeskStateInterface; }): boolean =>
  Object.values(state.desk.typing).some(
    peers => activeTypers(peers, state.desk.typingClock).length > 0,
  );

/**
 * Кладёт новое сообщение или дописывает цитату к уже лежащему.
 * Непрочитанные растут, только если чат закрыт и сообщение чужое.
 *
 * @param state - Стол.
 * @param message - Сообщение.
 */
const acceptMessage = (
  state: DeskStateInterface,
  message: ChatMessageInterface,
): void => {
  message = normalizeMessage(message);
  const chatId = message.chatId;
  if (chatId === null || chatId === undefined || chatId === '') {
    return;
  }
  const existing = state.messages.entities[message.id];
  if (existing) {
    messagesAdapter.upsertOne(state.messages, mergeLiveMessage(existing, message));
    return;
  }
  if (!message.id.startsWith('pending:')) {
    dropPendingTwin(state, message);
  }
  messagesAdapter.addOne(state.messages, message);
  const left = dropTyper(state.typing[chatId], message.senderId);
  if (left === undefined) {
    delete state.typing[chatId];
  } else {
    state.typing[chatId] = left;
  }
  const chat = state.chats.entities[chatId];
  if (chat && state.openChatId !== chatId && !message.own) {
    chatsAdapter.updateOne(state.chats, {
      id: chatId,
      changes: { unread: chat.unread + 1 },
    });
  }
  syncPreview(state, chatId, false);
};

/**
 * Оставляет уже показанное сообщение и только дописывает цитату.
 *
 * @param state - Стол.
 * @param message - Копия с тем же id.
 */
/**
 * Подставляет пустые реакции, если бэкенд их не прислал.
 *
 * @param message - Строка ленты.
 * @returns Копия с reactions.
 */
const normalizeMessage = (message: ChatMessageInterface): ChatMessageInterface => {
  if (message.reactions) {
    return message;
  }
  return { ...message, reactions: emptyReactions() };
};

const keepMessage = (
  state: DeskStateInterface,
  message: ChatMessageInterface,
): void => {
  message = normalizeMessage(message);
  const existing = state.messages.entities[message.id];
  messagesAdapter.upsertOne(
    state.messages,
    existing ? mergeLiveMessage(existing, message) : message,
  );
};

/**
 * Убирает одну заготовку с тем же текстом, когда пришёл серверный id.
 *
 * @param state - Стол.
 * @param message - Сообщение с настоящим id.
 */
const dropPendingTwin = (
  state: DeskStateInterface,
  message: ChatMessageInterface,
): void => {
  if (!message.own) {
    return;
  }
  const items = messagesAdapter.getSelectors().selectAll(state.messages);
  for (const item of items) {
    if (item.chatId !== message.chatId) {
      continue;
    }
    if (!item.id.startsWith('pending:')) {
      continue;
    }
    if (item.text !== message.text) {
      continue;
    }
    messagesAdapter.removeOne(state.messages, item.id);
    return;
  }
};

/**
 * Ставит превью и время чата по самому новому сообщению этого чата.
 *
 * @param state - Стол.
 * @param chatId - Чат.
 * @param force - Обновить даже если сообщение старше текущего превью.
 */
const syncPreview = (
  state: DeskStateInterface,
  chatId: string,
  force: boolean,
): void => {
  const chat = state.chats.entities[chatId];
  if (!chat) {
    return;
  }
  const last = newestMessage(state, chatId);
  const knownTime = state.listTime[chatId] ?? chat.time ?? 0;
  const stale = snapshotMissing(state, chatId);
  if (!last) {
    if (force) {
      if (stale) {
        clearPreview(state, chatId);
      } else {
        restoreList(state, chatId);
      }
    }
    return;
  }
  if (last.time > 0 && last.time < knownTime && !stale) {
    if (force) {
      restoreList(state, chatId);
    }
    return;
  }
  const chatTime = chat.time ?? 0;
  if (!force && !stale && last.time < chatTime) {
    return;
  }
  const line = listPreview(last);
  const time = last.time > 0 ? last.time : chat.time;
  const preview = line || chat.preview;
  chatsAdapter.updateOne(state.chats, {
    id: chatId,
    changes: { preview, time },
  });
  if (!last.id.startsWith('pending:')) {
    state.listPreview[chatId] = preview;
    state.listTime[chatId] = time;
    state.listMessageId[chatId] = last.id;
  }
};

/**
 * Запоминает превью, которое пришло списком, а не заготовкой.
 *
 * @param state - Стол.
 * @param chat - Строка списка.
 */
const noteList = (state: DeskStateInterface, chat: ChatSummaryInterface): void => {
  state.listPreview[chat.id] = chat.preview;
  state.listTime[chat.id] = chat.time;
  state.listMessageId[chat.id] = null;
};

/**
 * Возвращает превью к последнему подтверждённому, если лента опустела.
 *
 * @param state - Стол.
 * @param chatId - Чат.
 */
const restoreList = (state: DeskStateInterface, chatId: string): void => {
  if (!(chatId in state.listPreview)) {
    return;
  }
  chatsAdapter.updateOne(state.chats, {
    id: chatId,
    changes: {
      preview: state.listPreview[chatId],
      time: state.listTime[chatId] ?? null,
    },
  });
};

/**
 * Превью держалось на сообщении, которого в ленте уже нет.
 *
 * @param state - Стол.
 * @param chatId - Чат.
 * @returns true, если запомненный id исчез.
 */
const snapshotMissing = (state: DeskStateInterface, chatId: string): boolean => {
  const messageId = state.listMessageId[chatId];
  if (messageId === null || messageId === undefined || messageId === '') {
    return false;
  }
  return state.messages.entities[messageId] === undefined;
};

/**
 * Сбрасывает превью, когда удалили единственное известное сообщение.
 *
 * @param state - Стол.
 * @param chatId - Чат.
 */
const clearPreview = (state: DeskStateInterface, chatId: string): void => {
  chatsAdapter.updateOne(state.chats, {
    id: chatId,
    changes: { preview: '', time: null },
  });
  state.listPreview[chatId] = '';
  state.listTime[chatId] = null;
  state.listMessageId[chatId] = null;
};

/**
 * Самое позднее сообщение чата. Адаптер уже отсортирован по времени.
 *
 * @param state - Стол.
 * @param chatId - Чат.
 * @returns Сообщение или undefined.
 */
const newestMessage = (
  state: DeskStateInterface,
  chatId: string,
): ChatMessageInterface | undefined => {
  const items = messagesAdapter.getSelectors().selectAll(state.messages);
  let found: ChatMessageInterface | undefined;
  for (const item of items) {
    if (item.chatId === chatId) {
      found = item;
    }
  }
  return found;
};

/**
 * Подпись строки списка из сообщения. Своё помечается так же, как на сервере.
 *
 * @param message - Последнее сообщение чата.
 * @returns Короткая строка или пустая, если показывать нечего.
 */
const listPreview = (message: ChatMessageInterface): string => chatRowPreview(message);

/**
 * Накладывает превью сообщения на строку чата, если сообщение не старее списка.
 *
 * @param chat - Строка списка.
 * @param last - Самое новое загруженное сообщение или undefined.
 * @returns Строка для экрана.
 */
const overlayPreview = (
  chat: ChatSummaryInterface,
  last: ChatMessageInterface | undefined,
): ChatSummaryInterface => {
  if (!last) {
    return chat;
  }
  if (chat.time !== null && last.time < chat.time) {
    return chat;
  }
  const line = listPreview(last);
  return {
    ...chat,
    preview: line || chat.preview,
    time: last.time > 0 ? last.time : chat.time,
  };
};

/**
 * Отмечает свои сообщения прочитанными до отметки собеседника.
 *
 * @param state - Стол.
 * @param chatId - Чат.
 * @param userId - Кто прочитал.
 * @param mark - Время или id.
 */
const markRead = (
  state: DeskStateInterface,
  chatId: string | null,
  userId: string | null,
  mark: number | null,
): void => {
  if (
    chatId === null ||
    chatId === undefined ||
    mark === null ||
    mark === undefined
  ) {
    return;
  }
  const items = messagesAdapter.getSelectors().selectAll(state.messages);
  for (const item of items) {
    if (item.chatId !== chatId) {
      continue;
    }
    if (!item.own || item.senderId === userId) {
      continue;
    }
    if (!readCovers(item, mark)) {
      continue;
    }
    messagesAdapter.updateOne(state.messages, {
      id: item.id,
      changes: { read: true },
    });
  }
};

/**
 * Сравнивает десятичные id без Number: длинная строка больше короткой.
 *
 * @param left - id.
 * @param right - id.
 * @returns Отрицательное, ноль или положительное.
 */
const compareId = (left: string, right: string): number => {
  const a = left.replace(/^0+/, '') || '0';
  const b = right.replace(/^0+/, '') || '0';
  if (a.length !== b.length) {
    return a.length - b.length;
  }
  if (a < b) {
    return -1;
  }
  if (a > b) {
    return 1;
  }
  return 0;
};

/**
 * Отметка прочтения — время в миллисекундах или короткий id.
 *
 * @param item - Своё сообщение.
 * @param mark - Отметка MAX.
 * @returns true, если отметка покрывает сообщение.
 */
const readCovers = (item: ChatMessageInterface, mark: number): boolean => {
  if (mark > 10_000_000_000) {
    return item.time <= mark;
  }
  return compareId(item.id, String(mark)) <= 0;
};
