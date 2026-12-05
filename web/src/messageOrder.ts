import type { ChatMessageInterface } from '@/types';

/**
 * Сравнивает десятичные id без Number: длинная строка больше короткой.
 *
 * @param left - id.
 * @param right - id.
 * @returns Отрицательное, ноль или положительное.
 */
export const compareMessageId = (left: string, right: string): number => {
  const a = left.replace(/^0+/, '') || '0';
  const b = right.replace(/^0+/, '') || '0';
  if (a.length !== b.length) {
    return a.length - b.length;
  }
  if (a < b) {
    return -1;
  }
  if (a > b) {
    return 1;
  }
  return 0;
};

/**
 * true, если левое сообщение новее правого по времени и id.
 *
 * @param left - Кандидат.
 * @param right - Опорное сообщение.
 * @returns Порядок ленты снизу вверх.
 */
export const isMessageNewerThan = (
  left: ChatMessageInterface,
  right: ChatMessageInterface,
): boolean => {
  if (left.time !== right.time) {
    return left.time > right.time;
  }
  return compareMessageId(left.id, right.id) > 0;
};