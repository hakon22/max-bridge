import assert from 'node:assert/strict';
import { test } from 'node:test';

import { emptyReactions, optimisticPick } from '../src/reactions.ts';

test('оптимистично ставит и снимает реакцию', () => {
  const base = emptyReactions();
  const picked = optimisticPick(base, '👍');
  assert.equal(picked.mine, '👍');
  assert.deepEqual(picked.chips, [{ emoji: '👍', count: 1 }]);
  const cleared = optimisticPick(picked, '👍');
  assert.equal(cleared.mine, null);
  assert.equal(cleared.chips.length, 0);
});