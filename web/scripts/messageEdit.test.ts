import assert from 'node:assert/strict';
import { test } from 'node:test';

import { canDeleteOwnMessage, canEditOwnMessage } from '../src/messageEdit.ts';

import type { ChatMessageInterface } from '../src/types.ts';

const row = (patch: Partial<ChatMessageInterface> = {}): ChatMessageInterface => ({
  id: '4',
  chatId: '9',
  senderId: '7',
  senderName: null,
  text: 'привет',
  time: 1,
  own: true,
  read: null,
  edited: false,
  reply: null,
  forward: null,
  attachments: [],
  reactions: { chips: [], mine: null },
  ...patch,
});

test('править можно свой текст, удалить — любое своё подтверждённое', () => {
  assert.equal(canEditOwnMessage(row()), true);
  assert.equal(canDeleteOwnMessage(row()), true);
  assert.equal(canEditOwnMessage(row({ own: false })), false);
  assert.equal(canDeleteOwnMessage(row({ own: false })), false);
  assert.equal(canEditOwnMessage(row({ text: '  ' })), false);
  assert.equal(canDeleteOwnMessage(row({ text: '' })), true);
  assert.equal(canEditOwnMessage(row({ id: 'pending:1' })), false);
  assert.equal(
    canDeleteOwnMessage({ ...row(), sendState: 'FAILED' as ChatMessageInterface['sendState'] }),
    false,
  );
});
