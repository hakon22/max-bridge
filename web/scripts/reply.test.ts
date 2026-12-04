import assert from 'node:assert/strict';
import { test } from 'node:test';

import { hideAfterHeartbeat } from '../src/pageLife.ts';
import { chatIdFromStartParam } from '../src/startChat.ts';
import {
  fillReply,
  isDoubleTap,
  quoteFrom,
  replyAuthor,
  snippetOf,
  SWIPE_EDGE_PX,
  SWIPE_MAX_PX,
  SWIPE_REPLY_PX,
  swipeArmed,
  swipeBlockedByEdge,
  swipeLock,
  swipeShift,
} from '../src/replyGesture.ts';

test('свайп влево отвечает, вертикаль и вправо не перехватываются', () => {
  assert.equal(swipeLock(-2, 1), 'wait');
  assert.equal(swipeLock(-40, 4), 'reply');
  assert.equal(swipeLock(-10, 30), 'scroll');
  assert.equal(swipeLock(40, 2), 'scroll');
});

test('пузырь уезжает влево и вооружается на пороге', () => {
  assert.equal(swipeShift(5), 0);
  assert.equal(swipeShift(-20), -20);
  assert.equal(swipeShift(-200), -SWIPE_MAX_PX);
  assert.equal(swipeArmed(-(SWIPE_REPLY_PX - 1)), false);
  assert.equal(swipeArmed(-SWIPE_REPLY_PX), true);
});

test('закрытие после пульса не считается обрывом', () => {
  assert.equal(hideAfterHeartbeat(1000, 'pagehide@1800'), true);
  assert.equal(hideAfterHeartbeat(1000, 'persisted@1000'), true);
  assert.equal(hideAfterHeartbeat(1000, 'pagehide@900'), false);
  assert.equal(hideAfterHeartbeat(1000, ''), false);
});

test('левый край оставлен системному жесту', () => {
  assert.equal(swipeBlockedByEdge(SWIPE_EDGE_PX - 1), true);
  assert.equal(swipeBlockedByEdge(SWIPE_EDGE_PX), false);
});

test('двойное касание только того же пузыря и только сразу', () => {
  assert.equal(isDoubleTap(null, 0, '4', 100), false);
  assert.equal(isDoubleTap('4', 100, '5', 200), false);
  assert.equal(isDoubleTap('4', 100, '4', 300), true);
  assert.equal(isDoubleTap('4', 100, '4', 500), false);
});

test('цитата берёт текст, а без текста — вид вложения', () => {
  assert.equal(snippetOf('  привет\nещё ', null), 'привет ещё');
  assert.equal(snippetOf('', 'voice'), 'Голосовое');
  assert.equal(snippetOf('', null), 'Сообщение');
  assert.equal(snippetOf('я'.repeat(90), null).length, 81);
  assert.equal(replyAuthor(true, 'Анна'), 'Вы');
  assert.equal(replyAuthor(false, 'Анна'), 'Анна');
  assert.deepEqual(quoteFrom('4', '', false, null, 'photo'), {
    messageId: '4',
    text: 'Фото',
    senderName: 'Сообщение',
  });
});

test('startapp открывает чат по строковому id', () => {
  const snow = '117729962288508103';
  assert.equal(chatIdFromStartParam(`chat_${snow}`), snow);
  assert.equal(chatIdFromStartParam('chats'), null);
  assert.equal(chatIdFromStartParam('chat_'), null);
  assert.equal(chatIdFromStartParam(''), null);
});

test('повтор сокета дописывает цитату и не затирает уже показанную', () => {
  const bare = { id: '2', reply: null };
  const quoted = {
    id: '2',
    reply: { messageId: '1', text: 'было', senderName: 'Анна' },
  };
  assert.equal(fillReply(bare, quoted).reply?.text, 'было');
  assert.equal(fillReply(quoted, bare), quoted);
});
