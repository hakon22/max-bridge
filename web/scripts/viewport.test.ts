import assert from 'node:assert/strict';
import { test } from 'node:test';

import { fitViewport } from '@/viewport';

const full = {
  width: 390,
  fullscreen: true,
  layoutHeight: 844,
  visualHeight: 844,
  telegramHeight: 844,
};

test('полноэкранный режим учитывает клавиатуру сразу после уменьшения любой области браузера', () => {
  const initial = fitViewport(full, null);
  assert.equal(fitViewport({ ...full, visualHeight: 470 }, initial).height, 470);
  assert.equal(fitViewport({ ...full, layoutHeight: 470 }, initial).height, 470);
});

test('поле опускается, когда WebView вырос, даже если visualViewport запаздывает', () => {
  const keyboard = { ...full, layoutHeight: 470, visualHeight: 470, telegramHeight: 470 };
  const open = fitViewport(keyboard, null);
  const closing = fitViewport({ ...keyboard, layoutHeight: 680 }, open);
  assert.equal(closing.height, 680);
  const closed = fitViewport({ ...keyboard, layoutHeight: 844 }, closing);
  assert.equal(closed.height, 844);
  assert.equal(fitViewport({ ...keyboard, layoutHeight: 844, visualHeight: 469 }, closed).height, 844);
});

test('обновление высоты Telegram возвращает поле вниз, пока visualViewport запаздывает', () => {
  const keyboard = { ...full, visualHeight: 470, telegramHeight: 470 };
  const open = fitViewport(keyboard, null);
  const closed = fitViewport({ ...keyboard, telegramHeight: 844 }, open);
  assert.equal(closed.height, 844);
  assert.equal(fitViewport({ ...full, visualHeight: 650 }, closed).height, 844);
  const synced = fitViewport(full, closed);
  assert.equal(synced.recovery, null);
  assert.equal(fitViewport({ ...full, visualHeight: 470 }, synced).height, 470);
});

test('неизменившаяся высота Telegram не перекрывает новую высоту WebView', () => {
  const open = fitViewport({ ...full, visualHeight: 470 }, null);
  assert.equal(fitViewport({ ...full, visualHeight: 470 }, open).height, 470);
  const shrinking = fitViewport({ ...full, visualHeight: 470, telegramHeight: 470 }, open);
  assert.equal(fitViewport({ ...full, telegramHeight: 470 }, shrinking).height, 844);
});

test('режим окна учитывает высоту Telegram, поворот экрана сбрасывает предыдущий замер', () => {
  assert.equal(fitViewport({ ...full, fullscreen: false, telegramHeight: 600 }, null).height, 600);
  const open = fitViewport({ ...full, visualHeight: 470, telegramHeight: 470 }, null);
  const closing = fitViewport({ ...full, visualHeight: 570 }, open);
  const rotated = fitViewport({ ...full, width: 844, layoutHeight: 390, visualHeight: 220 }, closing);
  assert.equal(rotated.height, 220);
  assert.equal(rotated.recovery, null);
});
