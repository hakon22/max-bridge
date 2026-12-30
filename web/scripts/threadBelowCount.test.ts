import assert from 'node:assert/strict';
import { test } from 'node:test';

import { countMessagesBelowSeen } from '@/threadBelowCount';

import type { ChatMessageInterface } from '@/types';

const row = (
  id: string,
  time: number,
): ChatMessageInterface => ({
  id,
  chatId: '1',
  senderId: '2',
  senderName: null,
  text: id,
  time,
  own: false,
  read: null,
  edited: false,
  reply: null,
  forward: null,
  attachments: [],
});

test('подгрузка старых сообщений не увеличивает счётчик', () => {
  const tail = row('30', 3_000);
  const before = [row('20', 2_000), tail];
  assert.equal(countMessagesBelowSeen(before, tail.id), 0);
  const after = [row('10', 1_000), ...before];
  assert.equal(countMessagesBelowSeen(after, tail.id), 0);
});

test('новые внизу растут только пока пользователь не у низа', () => {
  const tail = row('30', 3_000);
  const base = [row('20', 2_000), tail];
  assert.equal(countMessagesBelowSeen(base, tail.id), 0);
  const withOne = [...base, row('40', 4_000)];
  assert.equal(countMessagesBelowSeen(withOne, tail.id), 1);
  const withTwo = [...withOne, row('50', 5_000)];
  assert.equal(countMessagesBelowSeen(withTwo, tail.id), 2);
});

test('без опоры или после сброса счётчик нулевой', () => {
  const items = [row('10', 1_000), row('20', 2_000)];
  assert.equal(countMessagesBelowSeen(items, null), 0);
  assert.equal(countMessagesBelowSeen(items, 'missing'), 0);
});