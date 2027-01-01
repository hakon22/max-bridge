import assert from 'node:assert/strict';
import { test } from 'node:test';

import { chatRowPreview } from '../src/chatPreview.ts';
import { emptyReactions } from '../src/reactions.ts';

import type { ChatMessageInterface } from '../src/types.ts';

const base = (): ChatMessageInterface => ({
  id: '1',
  chatId: '2',
  senderId: '3',
  senderName: 'А',
  text: '',
  time: 0,
  own: false,
  read: null,
  edited: false,
  reply: null,
  forward: null,
  attachments: [],
  reactions: emptyReactions(),
});

test('пересылка с фото даёт «Переслано: Фото»', () => {
  const message = {
    ...base(),
    forward: {
      sourceName: 'Татьяна',
      sourceAvatarKind: null,
      sourceAvatarId: null,
      sourceAvatarTitle: '',
      sourceHasAvatar: false,
      sourceAvatarVersion: '',
      text: '',
      attachments: [{ kind: 'photo', path: '/x', name: null, width: null, height: null, durationMs: null, lottie: false }],
      nested: null,
    },
  };
  assert.equal(chatRowPreview(message), 'Переслано: Фото');
});

test('без текста превью берёт имя опроса, иначе общее слово', () => {
  const named = {
    ...base(),
    attachments: [{
      kind: 'poll',
      path: null,
      name: 'Когда встреча?',
      width: null,
      height: null,
      durationMs: null,
      lottie: false,
    }],
  };
  const bare = {
    ...base(),
    attachments: [{
      kind: 'poll',
      path: null,
      name: null,
      width: null,
      height: null,
      durationMs: null,
      lottie: false,
    }],
  };
  assert.equal(chatRowPreview(named), 'Когда встреча?');
  assert.equal(chatRowPreview(bare), 'Опрос');
});

test('пересылка с текстом обрезается с префиксом', () => {
  const message = {
    ...base(),
    forward: {
      sourceName: null,
      sourceAvatarKind: null,
      sourceAvatarId: null,
      sourceAvatarTitle: '',
      sourceHasAvatar: false,
      sourceAvatarVersion: '',
      text: 'Привет из канала',
      attachments: [],
      nested: null,
    },
  };
  assert.equal(chatRowPreview(message), 'Переслано: Привет из канала');
});