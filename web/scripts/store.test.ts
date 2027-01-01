import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  chatOpened,
  chatsLoaded,
  deskReducer,
  messageAccepted,
  messageDropped,
  messagePatched,
  messageReconciled,
  messageSendState,
  pageArrived,
  projectChats,
  socketReceived,
  threadOf,
} from '@/store/deskSlice';

import type { ChatMessageInterface, ChatSummaryInterface } from '@/types';

const chat = (patch: Partial<ChatSummaryInterface> = {}): ChatSummaryInterface => ({
  id: '9',
  title: 'Леонид',
  type: 'DIALOG',
  preview: 'Вы: п',
  time: 1_000,
  unread: 0,
  muted: false,
  hasAvatar: false,
  avatarVersion: '',
  ...patch,
});

const message = (
  id: string,
  text: string,
  time: number,
  own = false,
): ChatMessageInterface => ({
  id,
  chatId: '9',
  senderId: own ? '7' : '8',
  senderName: own ? null : 'Леонид',
  text,
  time,
  own,
  read: null,
  edited: false,
  reply: null,
  forward: null,
  attachments: [],
});

const loaded = () =>
  deskReducer(
    undefined,
    chatsLoaded({
      me: { id: '7', name: 'Я' },
      folders: [],
      chats: [chat()],
    }),
  );

test('сообщение из топика обновляет и превью, и ленту', () => {
  let state = loaded();
  state = deskReducer(
    state,
    pageArrived({
      chatId: '9',
      messages: [message('1', 'п', 1_000, true)],
      hasMore: false,
    }),
  );
  state = deskReducer(state, messageAccepted(message('2', 'т', 2_000, true)));
  const rows = projectChats(state);
  const thread = threadOf(state, '9');
  assert.equal(rows[0]?.preview, 'Вы: т');
  assert.equal(rows[0]?.time, 2_000);
  assert.deepEqual(
    thread?.items.map(item => item.text),
    ['п', 'т'],
  );
});

test('повтор того же id не плодит пузырь и не затирает цитату', () => {
  let state = loaded();
  const first = message('2', 'т', 2_000, true);
  state = deskReducer(state, messageAccepted(first));
  const quoted = {
    ...first,
    reply: { messageId: '1', text: 'п', senderName: 'Леонид' },
  };
  state = deskReducer(state, messageAccepted(quoted));
  const bare = { ...first, reply: null };
  state = deskReducer(state, socketReceived({ type: 'message', message: bare }));
  const items = threadOf(state, '9')?.items ?? [];
  assert.equal(items.length, 1);
  assert.equal(items[0]?.reply?.text, 'п');
});

test('лента сортируется по времени, а не по порядку прихода', () => {
  let state = loaded();
  state = deskReducer(state, messageAccepted(message('2', 'т', 3_000)));
  state = deskReducer(state, messageAccepted(message('1', 'п', 1_000)));
  assert.deepEqual(
    threadOf(state, '9')?.items.map(item => item.id),
    ['1', '2'],
  );
});

test('страница без своего сообщения не стирает его из ленты', () => {
  let state = loaded();
  state = deskReducer(state, messageAccepted(message('2', 'т', 2_000, true)));
  state = deskReducer(
    state,
    pageArrived({
      chatId: '9',
      messages: [message('1', 'п', 1_000, true)],
      hasMore: false,
    }),
  );
  assert.deepEqual(
    threadOf(state, '9')?.items.map(item => item.text),
    ['п', 'т'],
  );
  assert.equal(projectChats(state)[0]?.preview, 'Вы: т');
});

test('старая страница не затирает более новое превью списка', () => {
  let state = loaded();
  state = deskReducer(
    state,
    pageArrived({
      chatId: '9',
      messages: [message('1', 'давно', 100)],
      hasMore: true,
    }),
  );
  assert.equal(projectChats(state)[0]?.preview, 'Вы: п');
  assert.equal(projectChats(state)[0]?.time, 1_000);
});

test('оптимистичное сообщение сверяется с серверным по id', () => {
  let state = loaded();
  state = deskReducer(state, messageAccepted(message('pending:1', 'т', 2_000, true)));
  assert.equal(projectChats(state)[0]?.preview, 'Вы: т');
  state = deskReducer(
    state,
    messageReconciled({
      pendingId: 'pending:1',
      message: message('41', 'т', 2_010, true),
    }),
  );
  const items = threadOf(state, '9')?.items ?? [];
  assert.deepEqual(items.map(item => item.id), ['41']);
  assert.equal(projectChats(state)[0]?.preview, 'Вы: т');
});

test('сокет с тем же текстом убирает заготовку до ответа HTTP', () => {
  let state = loaded();
  state = deskReducer(state, messageAccepted(message('pending:1', 'т', 2_000, true)));
  state = deskReducer(
    state,
    socketReceived({ type: 'message', message: message('41', 'т', 2_010, true) }),
  );
  state = deskReducer(
    state,
    messageReconciled({
      pendingId: 'pending:1',
      message: message('41', 'т', 2_010, true),
    }),
  );
  assert.deepEqual(
    threadOf(state, '9')?.items.map(item => item.id),
    ['41'],
  );
});

test('неудачная отправка убирает заготовку и возвращает прежнее превью', () => {
  let state = loaded();
  state = deskReducer(
    state,
    pageArrived({
      chatId: '9',
      messages: [message('1', 'п', 1_000, true)],
      hasMore: false,
    }),
  );
  state = deskReducer(state, messageAccepted(message('pending:1', 'у', 2_000, true)));
  assert.equal(projectChats(state)[0]?.preview, 'Вы: у');
  state = deskReducer(state, messageDropped({ messageId: 'pending:1' }));
  assert.deepEqual(
    threadOf(state, '9')?.items.map(item => item.text),
    ['п'],
  );
  assert.equal(projectChats(state)[0]?.preview, 'Вы: п');
});

test('неудачная отправка не подменяет новое превью старым сообщением', () => {
  let state = loaded();
  state = deskReducer(
    state,
    pageArrived({
      chatId: '9',
      messages: [message('1', 'давно', 100)],
      hasMore: true,
    }),
  );
  state = deskReducer(state, messageAccepted(message('pending:1', 'у', 2_000, true)));
  state = deskReducer(state, messageDropped({ messageId: 'pending:1' }));
  assert.equal(projectChats(state)[0]?.preview, 'Вы: п');
  assert.equal(projectChats(state)[0]?.time, 1_000);
});

test('сбой отправки оставляет пузырь с ошибкой и превью', () => {
  let state = loaded();
  state = deskReducer(
    state,
    pageArrived({
      chatId: '9',
      messages: [message('1', 'п', 1_000, true)],
      hasMore: false,
    }),
  );
  const pending = {
    ...message('pending:1', 'у', 2_000, true),
    sendState: 'PENDING',
  };
  state = deskReducer(state, messageAccepted(pending));
  state = deskReducer(
    state,
    messageSendState({
      messageId: 'pending:1',
      sendState: 'FAILED',
    }),
  );
  const items = threadOf(state, '9')?.items ?? [];
  assert.deepEqual(
    items.map(item => item.text),
    ['п', 'у'],
  );
  assert.equal(items[1]?.sendState, 'FAILED');
  assert.equal(projectChats(state)[0]?.preview, 'Вы: у');
});

test('правка в Избранном с chatId 0 меняет текст', () => {
  let state = deskReducer(undefined, { type: 'init' });
  state = deskReducer(
    state,
    chatsLoaded({
      me: { id: '7', name: 'Я' },
      folders: [],
      chats: [{
        ...chat(),
        id: '0',
        title: 'Избранное',
      }],
    }),
  );
  state = deskReducer(state, chatOpened('0'));
  const original = {
    ...message('4', 'Тест', 2_000, true),
    chatId: '0',
  };
  state = deskReducer(state, pageArrived({
    chatId: '0',
    messages: [original],
    hasMore: false,
  }));
  state = deskReducer(
    state,
    messagePatched({ ...original, text: 'Тест2', edited: true }),
  );
  assert.equal(threadOf(state, '0')?.items[0]?.text, 'Тест2');
  state = deskReducer(
    state,
    messagePatched({ ...original, chatId: null, text: 'Тест2', edited: true }),
  );
  assert.equal(threadOf(state, '0')?.items[0]?.text, 'Тест2');
});

test('правка меняет текст и откатывается к прежнему', () => {
  let state = loaded();
  const original = message('2', 'было', 2_000, true);
  state = deskReducer(state, messageAccepted(original));
  state = deskReducer(
    state,
    messagePatched({ ...original, text: 'стало', edited: true }),
  );
  assert.equal(threadOf(state, '9')?.items[0]?.text, 'стало');
  assert.equal(threadOf(state, '9')?.items[0]?.edited, true);
  assert.equal(projectChats(state)[0]?.preview, 'Вы: стало');
  state = deskReducer(state, messagePatched(original));
  assert.equal(threadOf(state, '9')?.items[0]?.text, 'было');
  assert.equal(threadOf(state, '9')?.items[0]?.edited, false);
});

test('удаление последнего сообщения возвращает превью к предыдущему', () => {
  let state = loaded();
  state = deskReducer(state, messageAccepted(message('1', 'п', 1_000, true)));
  state = deskReducer(state, messageAccepted(message('2', 'т', 2_000, true)));
  assert.equal(projectChats(state)[0]?.preview, 'Вы: т');
  state = deskReducer(
    state,
    socketReceived({ type: 'delete', chatId: '9', messageIds: ['2'] }),
  );
  assert.deepEqual(
    threadOf(state, '9')?.items.map(item => item.id),
    ['1'],
  );
  assert.equal(projectChats(state)[0]?.preview, 'Вы: п');
});

test('чужое копится в непрочитанных, своё и открытый чат — нет', () => {
  let state = loaded();
  state = deskReducer(state, messageAccepted(message('1', 'эй', 2_000, false)));
  assert.equal(projectChats(state)[0]?.unread, 1);
  state = deskReducer(state, chatOpened('9'));
  assert.equal(projectChats(state)[0]?.unread, 0);
  state = deskReducer(state, messageAccepted(message('2', 'ещё', 3_000, false)));
  state = deskReducer(state, messageAccepted(message('3', 'я', 4_000, true)));
  assert.equal(projectChats(state)[0]?.unread, 0);
  assert.equal(projectChats(state)[0]?.preview, 'Вы: я');
});
