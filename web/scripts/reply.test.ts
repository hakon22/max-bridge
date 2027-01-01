import assert from 'node:assert/strict';
import { test } from 'node:test';

import { backSwipeDirection, completesBackSwipe, isBackEdge } from '../src/edgeBack.ts';
import { hideAfterHeartbeat } from '../src/pageLife.ts';
import { chatIdFromStartParam } from '../src/startChat.ts';
import {
  fillReply,
  isDoubleTap,
  quoteFrom,
  replyAfterSuccessfulRetry,
  replyAuthor,
  snippetOf,
  SWIPE_MAX_PX,
  SWIPE_REPLY_PX,
  swipeArmed,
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

test('свайп назад начинается только у левого края', () => {
  assert.equal(isBackEdge(-1), false);
  assert.equal(isBackEdge(0), true);
  assert.equal(isBackEdge(31), true);
  assert.equal(isBackEdge(32), false);
});

test('назад срабатывает после явного свайпа вправо, если палец остался за порогом', () => {
  assert.equal(backSwipeDirection(7, 2), 'wait');
  assert.equal(backSwipeDirection(8, 8), 'other');
  assert.equal(backSwipeDirection(-20, 2), 'other');
  assert.equal(backSwipeDirection(18, 8), 'back');
  assert.equal(completesBackSwipe(71, 2), false);
  assert.equal(completesBackSwipe(72, 15), true);
  assert.equal(completesBackSwipe(90, 75), false);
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

test('цитата без текста берёт имя опроса или контакта', () => {
  assert.equal(snippetOf('', 'poll', 'Когда встреча?'), 'Когда встреча?');
  assert.equal(snippetOf('', 'poll', null), 'Опрос');
  assert.equal(snippetOf('', 'contact', 'Контакт: Анна'), 'Контакт: Анна');
  assert.deepEqual(quoteFrom('4', '', false, 'Анна', 'poll', 'Когда встреча?'), {
    messageId: '4',
    text: 'Когда встреча?',
    senderName: 'Анна',
  });
});

test('startapp открывает чат по строковому id', () => {
  const snow = '117729962288508103';
  assert.equal(chatIdFromStartParam(`chat_${snow}`), snow);
  assert.equal(chatIdFromStartParam('chats'), null);
  assert.equal(chatIdFromStartParam('chat_'), null);
  assert.equal(chatIdFromStartParam(''), null);
});

test('успешный повтор снимает ту же полосу ответа и не трогает новую', () => {
  const same = { id: '4' };
  const next = { id: '9' };
  assert.equal(replyAfterSuccessfulRetry(same, '4'), null);
  assert.equal(replyAfterSuccessfulRetry(next, '4'), next);
  assert.equal(replyAfterSuccessfulRetry(null, '4'), null);
  assert.equal(replyAfterSuccessfulRetry(next, null), next);
  assert.equal(replyAfterSuccessfulRetry(null, null), null);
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
