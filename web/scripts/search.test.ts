import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  foldSearch,
  isCurrentSearch,
  loadedMatchIds,
  matchCountLabel,
  nextMatchIndex,
  shouldLoadAroundForJump,
  shouldLoadMoreMatches,
  shouldLoadOlderForJump,
  splitHighlight,
  textMatches,
} from '@/search';

test('поиск не различает регистр и ё/е', () => {
  assert.equal(foldSearch('Ёлка'), foldSearch('елка'));
  assert.equal(textMatches('зелёная ЁЛКА', 'елка'), true);
  assert.equal(textMatches('привет', 'пока'), false);
});

test('подсветка режет исходный регистр', () => {
  const parts = splitHighlight('зелёная Ёлка дома', 'елка');
  assert.deepEqual(
    parts.map(({ text, match }) => ({ text, match })),
    [
      { text: 'зелёная ', match: false },
      { text: 'Ёлка', match: true },
      { text: ' дома', match: false },
    ],
  );
});

test('совпадения ленты идут от новых к старым', () => {
  const ids = loadedMatchIds(
    [
      { id: '1', text: 'елка' },
      { id: '2', text: 'другое' },
      { id: '3', text: 'Ёлка снова' },
    ],
    'елка',
  );
  assert.deepEqual(ids, ['3', '1']);
  assert.equal(matchCountLabel(0, 2), '1 из 2');
  assert.equal(nextMatchIndex(0, 2, true), 1);
  assert.equal(nextMatchIndex(0, 2, false), 1);
});

test('прыжок к сообщению просит старую страницу, пока его нет', () => {
  assert.equal(shouldLoadOlderForJump(false, true, false), true);
  assert.equal(shouldLoadOlderForJump(true, true, false), false);
  assert.equal(shouldLoadOlderForJump(false, false, false), false);
  assert.equal(shouldLoadOlderForJump(false, true, true), false);
});

test('устаревший ответ поиска не подменяет новый запрос', () => {
  assert.equal(isCurrentSearch(2, 2), true);
  assert.equal(isCurrentSearch(1, 2), false);
});

test('стрелка поиска догружает страницу у края списка', () => {
  assert.equal(shouldLoadMoreMatches(47, 50, true), true);
  assert.equal(shouldLoadMoreMatches(10, 50, true), false);
  assert.equal(shouldLoadMoreMatches(49, 50, false), false);
});

test('переход к сообщению просит окно истории, а не хвост', () => {
  assert.equal(shouldLoadAroundForJump(false, false), true);
  assert.equal(shouldLoadAroundForJump(true, false), false);
  assert.equal(shouldLoadAroundForJump(false, true), false);
});
