import assert from 'node:assert/strict';
import { test } from 'node:test';

import { frameBounds } from '@/mediaFrame';

test('вертикальный кадр укладывается в max-height без лишней ширины', () => {
  const bounds = frameBounds(1080, 1920);
  assert.ok(bounds);
  assert.equal(bounds.height, 320);
  assert.equal(bounds.width, 180);
});

test('горизонтальный кадр укладывается в max-width', () => {
  const bounds = frameBounds(640, 420);
  assert.ok(bounds);
  assert.equal(bounds.width, 280);
  assert.equal(bounds.height, 184);
});

test('квадрат не растягивается шире лимита', () => {
  const bounds = frameBounds(400, 400);
  assert.ok(bounds);
  assert.equal(bounds.width, 280);
  assert.equal(bounds.height, 280);
});