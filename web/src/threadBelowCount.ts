import { isMessageNewerThan } from '@/messageOrder';

import type { ChatMessageInterface } from '@/types';

/**
 * Считает сообщения новее последнего, виденного у низа ленты.
 * Подгрузка истории сверху в счёт не входит.
 *
 * @param items - Лента в порядке времени.
 * @param seenNewestId - id нижнего сообщения при последнем прилипании к низу.
 * @returns Число для бейджа «вниз».
 */
export const countMessagesBelowSeen = (
  items: ChatMessageInterface[],
  seenNewestId: string | null,
): number => {
  if (seenNewestId === null || seenNewestId === undefined) {
    return 0;
  }
  const anchor = items.find(({ id }) => id === seenNewestId);
  if (!anchor) {
    return 0;
  }
  let count = 0;
  for (const item of items) {
    if (isMessageNewerThan(item, anchor)) {
      count += 1;
    }
  }
  return count;
};