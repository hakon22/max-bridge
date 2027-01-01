import type { ChatMessageInterface } from '@/types';

/**
 * Своё уже подтверждённое сообщение можно удалить.
 *
 * @param message - Строка ленты.
 * @returns true, если это наше сообщение с серверным id.
 */
export const canDeleteOwnMessage = (message: ChatMessageInterface): boolean => {
  if (!message.own) {
    return false;
  }
  if (message.sendState !== undefined) {
    return false;
  }
  return !message.id.startsWith('pending:');
};

/** Вложения, которые правка подписи умеет оставить на месте. */
const EDITABLE_ATTACH_KINDS = new Set(['photo', 'video', 'file', 'voice', 'audio', 'poll']);

/**
 * Править можно только свой текст или подпись.
 *
 * Стикер и прочие вложения, которые кадр правки не возвращает, кнопку прячут.
 *
 * @param message - Строка ленты.
 * @returns true, если в меню нужна кнопка «Изменить».
 */
export const canEditOwnMessage = (message: ChatMessageInterface): boolean => {
  if (!canDeleteOwnMessage(message)) {
    return false;
  }
  if (message.text.trim() === '') {
    return false;
  }
  return message.attachments.every(item => EDITABLE_ATTACH_KINDS.has(item.kind));
};

/**
 * Занимает правку сообщения, пока предыдущая ещё не вернулась.
 *
 * @param locks - Уже идущие правки.
 * @param messageId - Сообщение, которое правят.
 * @returns false, если эта правка уже идёт.
 */
export const claimEditLock = (locks: Set<string>, messageId: string): boolean => {
  if (locks.has(messageId)) {
    return false;
  }
  locks.add(messageId);
  return true;
};
