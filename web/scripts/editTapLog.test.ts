import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  createEditTapLog,
  EDIT_TAP_LOG_DELAY_MS,
} from '../src/editTapLog.ts';

import type { EditTapClockInterface } from '../src/editTapLog.ts';

const clock = (): EditTapClockInterface & {
  pending: (() => void) | null;
  delays: number[];
} => {
  const state = {
    pending: null as (() => void) | null,
    delays: [] as number[],
    schedule: (run: () => void, delayMs: number) => {
      state.pending = run;
      state.delays.push(delayMs);
      return 1;
    },
    cancel: () => {
      state.pending = null;
    },
  };
  return state;
};

test('успешное касание журнал на сервер не шлёт', () => {
  const sent: string[][] = [];
  const time = clock();
  const log = createEditTapLog(lines => {
    sent.push(lines);
  }, time);
  log.begin();
  log.note('pointerdown save');
  log.note('pointerup save');
  log.note('submit save');
  log.succeed();
  time.pending?.();
  assert.deepEqual(sent, []);
  assert.equal(time.pending, null);
});

test('отказ одного касания уходит одним вызовом после паузы', () => {
  const sent: string[][] = [];
  const time = clock();
  const log = createEditTapLog(lines => {
    sent.push(lines);
  }, time);
  log.begin();
  log.note('pointerdown save');
  log.note('touchstart save');
  log.note('pointerup reject HIT');
  log.fail();
  log.note('touchend reject HIT');
  log.fail();
  assert.deepEqual(sent, []);
  assert.deepEqual(time.delays, [EDIT_TAP_LOG_DELAY_MS, EDIT_TAP_LOG_DELAY_MS]);
  time.pending?.();
  assert.equal(sent.length, 1);
  assert.deepEqual(sent[0], [
    '[EditTap] pointerdown save',
    '[EditTap] touchstart save',
    '[EditTap] pointerup reject HIT',
    '[EditTap] touchend reject HIT',
  ]);
});

test('новое касание сначала досылает прошлый отказ', () => {
  const sent: string[][] = [];
  const time = clock();
  const log = createEditTapLog(lines => {
    sent.push(lines);
  }, time);
  log.begin();
  log.note('pointerup reject SLOP');
  log.fail();
  log.begin();
  assert.equal(sent.length, 1);
  assert.deepEqual(sent[0], ['[EditTap] pointerup reject SLOP']);
  log.note('submit empty');
  log.fail();
  time.pending?.();
  assert.equal(sent.length, 2);
  assert.deepEqual(sent[1], ['[EditTap] submit empty']);
});
