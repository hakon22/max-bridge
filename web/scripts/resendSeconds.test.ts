import assert from 'node:assert/strict';
import { test } from 'node:test';

import { resendSecondsLeft } from '@/format';

test('миллисекунды MAX превращаются в секунды', () => {
  assert.equal(resendSecondsLeft(59990), 60);
  assert.equal(resendSecondsLeft(60000), 60);
});

test('секунды не меняются', () => {
  assert.equal(resendSecondsLeft(60), 60);
  assert.equal(resendSecondsLeft(0), 0);
});