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
 * Править можно только свой текст без вложений.
 *
 * Подпись у фото, файла, опроса и прочих вложений MAX через правку не меняем:
 * кадр без вложений снимает медиа.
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
  if (message.attachments.length > 0) {
    return false;
  }
  return message.keyboard === undefined || message.keyboard.length === 0;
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

/**
 * Не даёт полю ввода потерять фокус до клика по кнопке правки.
 *
 * В WebView Telegram на iOS blur сначала закрывает клавиатуру и сдвигает
 * кнопку: click тогда не приходит, и галочка молчит.
 *
 * @param event - Касание или нажатие мыши.
 * @param fieldFocused - Поле ввода сейчас в фокусе.
 */
export const keepComposerFocus = (
  event: { preventDefault: () => void; },
  fieldFocused: boolean,
): void => {
  if (fieldFocused) {
    event.preventDefault();
  }
};

/** Одно касание галочки или отмены правки. */
export interface ComposerTapInterface {
  armed: boolean;
  handled: boolean;
}

/**
 * Начинает касание кнопки правки и удерживает фокус поля.
 *
 * После `preventDefault` WebView часто не присылает click, поэтому
 * сохранение нельзя оставлять только на click.
 *
 * @param event - Нажатие, которое иначе снимет фокус с поля.
 * @param fieldFocused - Поле ввода сейчас в фокусе.
 * @param tap - Состояние текущего касания.
 */
export const armComposerTap = (
  event: { preventDefault: () => void; },
  fieldFocused: boolean,
  tap: ComposerTapInterface,
): void => {
  if (!tap.armed) {
    tap.handled = false;
  }
  tap.armed = true;
  keepComposerFocus(event, fieldFocused);
};

/**
 * Выполняет действие на отпускании пальца или кнопки мыши.
 *
 * Повторный вызов того же касания ничего не делает.
 *
 * @param tap - Состояние текущего касания.
 * @param run - Сохранение или отмена правки.
 */
export const releaseComposerTap = (
  tap: ComposerTapInterface,
  run: () => void,
): void => {
  if (!tap.armed || tap.handled) {
    return;
  }
  tap.handled = true;
  tap.armed = false;
  run();
};

/**
 * Клик мыши или клавиатуры по кнопке правки.
 *
 * Если отпускание уже выполнило действие, второй раз его не зовёт.
 *
 * @param tap - Состояние текущего касания.
 * @param run - Сохранение или отмена правки.
 */
export const clickComposerTap = (
  tap: ComposerTapInterface,
  run: () => void,
): void => {
  if (tap.handled) {
    tap.handled = false;
    tap.armed = false;
    return;
  }
  tap.armed = false;
  run();
};

/**
 * Сбрасывает касание, если палец ушёл с кнопки до отпускания.
 *
 * @param tap - Состояние текущего касания.
 */
export const cancelComposerTap = (tap: ComposerTapInterface): void => {
  tap.armed = false;
  tap.handled = false;
};
