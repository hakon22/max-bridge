import assert from 'node:assert/strict';
import test from 'node:test';

import { dialogPresenceLabel } from '@/format';

const NOW_MS = Date.parse('2024-06-15T12:00:00+03:00');

test('в сети при online', () => {
  assert.equal(
    dialogPresenceLabel(
      { userId: '1', online: true, seenMs: NOW_MS, hidden: false },
      NOW_MS,
    ),
    'в сети',
  );
});

test('скрытый last seen', () => {
  assert.equal(
    dialogPresenceLabel(
      { userId: '1', online: false, seenMs: null, hidden: true },
      NOW_MS,
    ),
    'был(а) недавно',
  );
});

test('только что', () => {
  assert.equal(
    dialogPresenceLabel(
      { userId: '1', online: false, seenMs: NOW_MS - 20_000, hidden: false },
      NOW_MS,
    ),
    'был(а) только что',
  );
});

test('минуты назад', () => {
  assert.equal(
    dialogPresenceLabel(
      { userId: '1', online: false, seenMs: NOW_MS - 5 * 60_000, hidden: false },
      NOW_MS,
    ),
    'был(а) 5 минут назад',
  );
});

test('сегодня в время', () => {
  const seen = Date.parse('2024-06-15T09:30:00+03:00');
  const label = dialogPresenceLabel(
    { userId: '1', online: false, seenMs: seen, hidden: false },
    NOW_MS,
  );
  assert.match(label ?? '', /^был\(а\) в \d{2}:\d{2}$/);
});

test('вчера в время', () => {
  const seen = Date.parse('2024-06-14T18:00:00+03:00');
  const label = dialogPresenceLabel(
    { userId: '1', online: false, seenMs: seen, hidden: false },
    NOW_MS,
  );
  assert.match(label ?? '', /^был\(а\) вчера в \d{2}:\d{2}$/);
});

test('старая дата', () => {
  const seen = Date.parse('2024-05-01T10:00:00+03:00');
  assert.equal(
    dialogPresenceLabel(
      { userId: '1', online: false, seenMs: seen, hidden: false },
      NOW_MS,
    ),
    'был(а) 01.05.2024',
  );
});