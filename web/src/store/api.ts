import { createApi, fakeBaseQuery } from '@reduxjs/toolkit/query/react';

import { ApiError, api } from '@/api';
import {
  deskCleared,
  pageArrived,
  pageFailed,
  peerPresenceUpdated,
} from '@/store/deskSlice';

import type {
  ChatBundleInterface,
  ChatMessageInterface,
  ChatSummaryInterface,
  HistoryPageInterface,
  LinkStatusInterface,
  PeerPresenceInterface,
} from '@/types';

/** Ошибка запроса в том виде, в каком её ждёт экран. */
interface QueryErrorInterface {
  status: number;
  detail: string;
}

/** Аргумент списка чатов. */
interface ChatListArgInterface {
  fresh: boolean;
}

/** Аргумент страницы истории. */
interface HistoryArgInterface {
  chatId: string;
  before: number | null;
}

/** Отправка из поля ввода. */
interface SendArgInterface {
  chatId: string;
  pendingId: string;
  text: string;
  replyTo: string | null;
  files: File[];
  voice: { blob: Blob; durationMs: number; } | null;
}

/** Отметка прочтения. */
interface ReadArgInterface {
  chatId: string;
  messageId: string;
}

/** Новый диалог. */
interface OpenArgInterface {
  phone?: string;
  userId?: string;
}

/**
 * Запрос через общий api(). Подпись Telegram остаётся в одном месте.
 *
 * @param path - Путь.
 * @param init - Метод и тело.
 * @returns Данные или ошибка с кодом.
 */
const request = async <T>(
  path: string,
  init: RequestInit = {},
): Promise<{ data: T; } | { error: QueryErrorInterface; }> => {
  try {
    const data = await api<T>(path, init);
    return { data };
  } catch (reason) {
    if (reason instanceof ApiError) {
      return { error: { status: reason.status, detail: reason.detail } };
    }
    return { error: { status: 0, detail: '' } };
  }
};

export const bridgeApi = createApi({
  reducerPath: 'bridgeApi',
  baseQuery: fakeBaseQuery<QueryErrorInterface>(),
  tagTypes: ['Chats', 'MaxAuth'],
  endpoints: build => ({
    getChats: build.query<ChatBundleInterface, ChatListArgInterface>({
      queryFn: ({ fresh }) =>
        request<ChatBundleInterface>(fresh ? '/api/chats?fresh=1' : '/api/chats'),
      providesTags: ['Chats'],
    }),
    getMaxAuthStatus: build.query<LinkStatusInterface, void>({
      queryFn: () => request<LinkStatusInterface>('/api/auth/max/status'),
      providesTags: ['MaxAuth'],
    }),
    startMaxAuth: build.mutation<{ step: string; phoneMasked: string | null; }, { phone: string; }>({
      queryFn: ({ phone }) =>
        request<{ step: string; phoneMasked: string | null; }>('/api/auth/max/start', {
          method: 'POST',
          body: JSON.stringify({ phone }),
        }),
      invalidatesTags: ['MaxAuth'],
    }),
    submitMaxCode: build.mutation<{ ok: boolean; }, { code: string; }>({
      queryFn: ({ code }) =>
        request<{ ok: boolean; }>('/api/auth/max/code', {
          method: 'POST',
          body: JSON.stringify({ code }),
        }),
      invalidatesTags: ['MaxAuth'],
    }),
    submitMaxPassword: build.mutation<{ ok: boolean; }, { password: string; }>({
      queryFn: ({ password }) =>
        request<{ ok: boolean; }>('/api/auth/max/password', {
          method: 'POST',
          body: JSON.stringify({ password }),
        }),
      invalidatesTags: ['MaxAuth'],
    }),
    cancelMaxAuth: build.mutation<{ ok: boolean; }, void>({
      queryFn: () =>
        request<{ ok: boolean; }>('/api/auth/max/cancel', { method: 'POST' }),
      invalidatesTags: ['MaxAuth'],
    }),
    unlinkMax: build.mutation<{ ok: boolean; }, void>({
      queryFn: () =>
        request<{ ok: boolean; }>('/api/auth/max/unlink', { method: 'POST' }),
      async onQueryStarted(_arg, { dispatch, queryFulfilled }) {
        try {
          await queryFulfilled;
          dispatch(deskCleared());
          dispatch(bridgeApi.util.invalidateTags(['Chats', 'MaxAuth']));
        } catch {
          return;
        }
      },
    }),
    getChatPresence: build.query<
      PeerPresenceInterface & { chatId: string; },
      { chatId: string; }
    >({
      queryFn: ({ chatId }) =>
        request<PeerPresenceInterface & { chatId: string; }>(
          `/api/chats/${chatId}/presence`,
        ),
      async onQueryStarted(arg, { dispatch, queryFulfilled }) {
        try {
          const { data } = await queryFulfilled;
          dispatch(
            peerPresenceUpdated({
              chatId: arg.chatId,
              row: {
                userId: data.userId,
                online: data.online,
                seenMs: data.seenMs,
                hidden: data.hidden,
              },
            }),
          );
        } catch {
          return;
        }
      },
    }),
    getMessages: build.query<HistoryPageInterface, HistoryArgInterface>({
      queryFn: ({ chatId, before }) => {
        const query =
          before === null || before === undefined ? '' : `?before=${before}`;
        return request<HistoryPageInterface>(
          `/api/chats/${chatId}/messages${query}`,
        );
      },
      async onQueryStarted(arg, { dispatch, queryFulfilled }) {
        try {
          const { data } = await queryFulfilled;
          dispatch(
            pageArrived({
              chatId: arg.chatId,
              messages: data.messages,
              hasMore: data.hasMore,
            }),
          );
        } catch {
          dispatch(pageFailed(arg.chatId));
        }
      },
    }),
    sendMessage: build.mutation<ChatMessageInterface, SendArgInterface>({
      queryFn: arg => request<ChatMessageInterface>(
        `/api/chats/${arg.chatId}/messages`,
        { method: 'POST', body: sendBody(arg) },
      ),
    }),
    editMessage: build.mutation<
      ChatMessageInterface,
      { chatId: string; messageId: string; text: string; }
    >({
      queryFn: ({ chatId, messageId, text }) =>
        request<ChatMessageInterface>(`/api/chats/${chatId}/messages/${messageId}`, {
          method: 'PATCH',
          body: JSON.stringify({ text }),
        }),
    }),
    deleteMessage: build.mutation<
      { ok: boolean; },
      { chatId: string; messageId: string; forMe: boolean; }
    >({
      queryFn: ({ chatId, messageId, forMe }) =>
        request<{ ok: boolean; }>(`/api/chats/${chatId}/messages/${messageId}`, {
          method: 'DELETE',
          body: JSON.stringify({ forMe }),
        }),
    }),
    markRead: build.mutation<{ ok: boolean; }, ReadArgInterface>({
      queryFn: ({ chatId, messageId }) =>
        request<{ ok: boolean; }>(`/api/chats/${chatId}/read`, {
          method: 'POST',
          body: JSON.stringify({ messageId }),
        }),
    }),
    getAllowedReactions: build.query<{ emoji: string[]; }, { chatId: string; }>({
      queryFn: ({ chatId }) =>
        request<{ emoji: string[]; }>(`/api/chats/${chatId}/reactions/allowed`),
    }),
    setReaction: build.mutation<
      { reactions: ChatMessageInterface['reactions']; },
      {
        chatId: string;
        messageId: string;
        emoji: string;
        currentMine: string | null;
      }
    >({
      queryFn: ({ chatId, messageId, emoji, currentMine }) =>
        request<{ reactions: ChatMessageInterface['reactions']; }>(
          `/api/chats/${chatId}/messages/${messageId}/reactions`,
          {
            method: 'POST',
            body: JSON.stringify({ emoji, currentMine }),
          },
        ),
    }),
    openDialog: build.mutation<{ chat: ChatSummaryInterface; }, OpenArgInterface>({
      queryFn: body =>
        request<{ chat: ChatSummaryInterface; }>('/api/chats/open', {
          method: 'POST',
          body: JSON.stringify(body),
        }),
    }),
  }),
});

/**
 * JSON для текста и FormData, если есть файл или голосовое.
 *
 * @param arg - Что человек отправил.
 * @returns Тело запроса.
 */
const sendBody = (arg: SendArgInterface): BodyInit => {
  if (arg.files.length === 0 && !arg.voice) {
    return JSON.stringify({ text: arg.text, replyTo: arg.replyTo });
  }
  const form = new FormData();
  form.set('text', arg.text);
  if (arg.replyTo !== null && arg.replyTo !== undefined) {
    form.set('replyTo', arg.replyTo);
  }
  for (const file of arg.files) {
    form.append('files', file);
  }
  if (arg.voice) {
    const named = new File([arg.voice.blob], 'voice.webm', {
      type: arg.voice.blob.type || 'audio/webm',
    });
    form.set('voice', named);
    form.set('voiceDuration', String(arg.voice.durationMs));
  }
  return form;
};

export const {
  useGetChatsQuery,
  useLazyGetMaxAuthStatusQuery,
  useStartMaxAuthMutation,
  useSubmitMaxCodeMutation,
  useSubmitMaxPasswordMutation,
  useCancelMaxAuthMutation,
  useUnlinkMaxMutation,
} = bridgeApi;
