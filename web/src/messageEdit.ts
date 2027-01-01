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

/**
 * Править можно только свой текст или подпись.
 *
 * @param message - Строка ленты.
 * @returns true, если в меню нужна кнопка «Изменить».
 */
export const canEditOwnMessage = (message: ChatMessageInterface): boolean => {
  if (!canDeleteOwnMessage(message)) {
    return false;
  }
  return message.text.trim() !== '';
};
