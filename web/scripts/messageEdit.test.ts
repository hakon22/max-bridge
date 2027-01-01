import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  armComposerTap,
  canDeleteOwnMessage,
  canEditOwnMessage,
  cancelComposerTap,
  claimEditLock,
  clickComposerTap,
  keepComposerFocus,
  releaseComposerTap,
  type ComposerTapInterface,
} from '../src/messageEdit.ts';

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
  assert.equal(
    canEditOwnMessage(row({
      attachments: [{
        kind: 'photo',
        path: '/p',
        name: null,
        width: 1,
        height: 1,
        durationMs: null,
        lottie: false,
      }],
    })),
    false,
  );
  assert.equal(
    canEditOwnMessage(row({
      attachments: [{
        kind: 'poll',
        path: null,
        name: 'Опрос',
        width: null,
        height: null,
        durationMs: null,
        lottie: false,
      }],
    })),
    false,
  );
  assert.equal(
    canEditOwnMessage(row({
      attachments: [{
        kind: 'sticker',
        path: '/s',
        name: null,
        width: 1,
        height: 1,
        durationMs: null,
        lottie: false,
      }],
    })),
    false,
  );
});

test('повторный клик по сохранению правки не занимает замок второй раз', () => {
  const locks = new Set<string>();
  assert.equal(claimEditLock(locks, '41'), true);
  assert.equal(claimEditLock(locks, '41'), false);
  locks.delete('41');
  assert.equal(claimEditLock(locks, '41'), true);
});

test('касание галочки правки не снимает фокус с поля', () => {
  let prevented = false;
  keepComposerFocus({
    preventDefault: () => {
      prevented = true;
    },
  }, true);
  assert.equal(prevented, true);
  prevented = false;
  keepComposerFocus({
    preventDefault: () => {
      prevented = true;
    },
  }, false);
  assert.equal(prevented, false);
});

test('галочка правки срабатывает на отпускании, даже если click не пришёл', () => {
  const tap: ComposerTapInterface = { armed: false, handled: false };
  let saved = 0;
  let prevented = false;
  armComposerTap({
    preventDefault: () => {
      prevented = true;
    },
  }, true, tap);
  assert.equal(prevented, true);
  releaseComposerTap(tap, () => {
    saved += 1;
  });
  assert.equal(saved, 1);
  clickComposerTap(tap, () => {
    saved += 1;
  });
  assert.equal(saved, 1);
});

test('клик без отпускания всё равно сохраняет правку один раз', () => {
  const tap: ComposerTapInterface = { armed: false, handled: false };
  let saved = 0;
  clickComposerTap(tap, () => {
    saved += 1;
  });
  assert.equal(saved, 1);
  releaseComposerTap(tap, () => {
    saved += 1;
  });
  assert.equal(saved, 1);
});

test('уход пальца с галочки не сохраняет правку', () => {
  const tap: ComposerTapInterface = { armed: false, handled: false };
  let saved = 0;
  armComposerTap({ preventDefault: () => undefined }, true, tap);
  cancelComposerTap(tap);
  releaseComposerTap(tap, () => {
    saved += 1;
  });
  assert.equal(saved, 0);
});
