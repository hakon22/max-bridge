import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  chatOpened,
  chatsLoaded,
  deskReducer,
  projectChats,
  socketReceived,
  typingTicked,
} from '@/store/deskSlice';
import {
  TYPING_HOLD_MS,
  activeTypers,
  rememberTyper,
  typingHeaderLabel,
} from '../src/typing.ts';

import type { TypingPeerInterface } from '../src/typing.ts';
import type { ChatMessageInterface, ChatSummaryInterface } from '@/types';

/**
 * Одна запись набора для проверки подписи.
 *
 * @param userId - Человек.
 * @param name - Имя или null.
 * @param until - До какого момента запись жива.
 * @returns Запись набора.
 */
const peer = (
  userId: string,
  name: string | null,
  until: number,
): TypingPeerInterface => ({
  userId,
  name,
  until,
});

test('шапка диалога и группы собирает имена печатающих', () => {
  assert.equal(typingHeaderLabel([], true), null);
  assert.equal(typingHeaderLabel([peer('1', 'Вася', 1)], true), 'печатает…');
  assert.equal(typingHeaderLabel([peer('1', 'Вася', 1)], false), 'Вася печатает…');
  assert.equal(
    typingHeaderLabel([peer('1', 'Вася', 1), peer('2', 'Петя', 1)], false),
    'Вася и Петя печатают…',
  );
  assert.equal(
    typingHeaderLabel(
      [peer('1', 'Вася', 1), peer('2', 'Петя', 1), peer('3', 'Оля', 1)],
      false,
    ),
    'Несколько человек печатают…',
  );
});

test('набор истекает без нового события', () => {
  const started = rememberTyper(undefined, '8', 'Вася', 1_000);
  assert.equal(activeTypers(started, 1_000 + TYPING_HOLD_MS - 1).length, 1);
  assert.equal(activeTypers(started, 1_000 + TYPING_HOLD_MS).length, 0);
});

/**
 * Строка списка для проверки превью.
 *
 * @returns Чат без набора.
 */
const chat = (): ChatSummaryInterface => ({
  id: '9',
  title: 'Аня',
  type: 'DIALOG',
  preview: 'привет',
  time: 1,
  unread: 0,
  muted: false,
  hasAvatar: false,
  avatarVersion: '',
});

/**
 * Чужое сообщение, которое должно снять набор автора.
 *
 * @returns Сообщение Васи.
 */
const incoming = (): ChatMessageInterface => ({
  id: '4',
  chatId: '9',
  senderId: '8',
  senderName: 'Вася',
  text: 'тут',
  time: 2,
  own: false,
  read: null,
  edited: false,
  reply: null,
  forward: null,
  attachments: [],
  reactions: { chips: [], mine: null },
});

test('сообщение автора снимает набор, часы снимают просроченный', () => {
  let state = deskReducer(undefined, { type: 'init' });
  state = deskReducer(
    state,
    chatsLoaded({
      me: { id: '7', name: 'Я' },
      folders: [],
      chats: [chat()],
    }),
  );
  state = deskReducer(
    state,
    socketReceived({
      type: 'typing',
      chatId: '9',
      userId: '8',
      name: 'Вася',
    }),
  );
  assert.equal(projectChats(state)[0]?.preview, 'печатает…');
  assert.equal(projectChats(state)[0]?.typing, true);
  state = deskReducer(state, socketReceived({ type: 'message', message: incoming() }));
  assert.equal(projectChats(state)[0]?.preview === 'печатает…', false);

  state = deskReducer(
    state,
    socketReceived({
      type: 'typing',
      chatId: '9',
      userId: '8',
      name: 'Вася',
    }),
  );
  const later = Date.now() + TYPING_HOLD_MS + 10;
  state = deskReducer(state, typingTicked(later));
  assert.equal(projectChats(state)[0]?.typing === true, false);
  state = deskReducer(state, chatOpened('9'));
  assert.equal(state.openChatId, '9');
});
