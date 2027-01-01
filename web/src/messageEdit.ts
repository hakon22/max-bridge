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

/** Сдвиг пальца, после которого касание уже не считается нажатием, в пикселях. */
export const COMPOSER_TAP_SLOP_PX = 12;

/** Одно касание галочки или отмены правки. */
export interface ComposerTapInterface {
  armed: boolean;
  handled: boolean;
  startX: number;
  startY: number;
  travel: number;
}

/** Прямоугольник кнопки в координатах окна. */
export interface ComposerTapRectInterface {
  left: number;
  right: number;
  top: number;
  bottom: number;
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
    tap.travel = 0;
  }
  tap.armed = true;
  keepComposerFocus(event, fieldFocused);
};

/**
 * Запоминает точку, с которой началось касание.
 *
 * @param tap - Состояние текущего касания.
 * @param x - Координата по горизонтали.
 * @param y - Координата по вертикали.
 */
export const noteComposerTapPoint = (
  tap: ComposerTapInterface,
  x: number,
  y: number,
): void => {
  tap.startX = x;
  tap.startY = y;
  tap.travel = 0;
};

/**
 * Копит наибольший сдвиг пальца от начала касания.
 *
 * @param tap - Состояние текущего касания.
 * @param x - Текущая координата по горизонтали.
 * @param y - Текущая координата по вертикали.
 */
export const noteComposerTapMove = (
  tap: ComposerTapInterface,
  x: number,
  y: number,
): void => {
  const shift = Math.hypot(x - tap.startX, y - tap.startY);
  if (shift > tap.travel) {
    tap.travel = shift;
  }
};

/**
 * Отпускание ещё считается нажатием этой кнопки.
 *
 * Палец должен остаться над кнопкой, а сдвиг — не выйти за порог.
 * Иначе iOS шлёт touchend исходной кнопке, даже если жест ушёл в сторону.
 *
 * @param tap - Состояние касания с точкой старта и сдвигом.
 * @param endX - Координата отпускания по горизонтали.
 * @param endY - Координата отпускания по вертикали.
 * @param rect - Прямоугольник кнопки.
 * @param hitInside - Точка отпускания попала в кнопку или её содержимое.
 * @returns true, если можно сохранить или отменить правку.
 */
export const composerTapReleaseAccepted = (
  tap: ComposerTapInterface,
  endX: number,
  endY: number,
  rect: ComposerTapRectInterface,
  hitInside: boolean,
): boolean => composerTapReleaseReason(tap, endX, endY, rect, hitInside) === 'OK';

/**
 * Почему отпускание ещё считается нажатием или уже нет.
 *
 * @param tap - Состояние касания с точкой старта и сдвигом.
 * @param endX - Координата отпускания по горизонтали.
 * @param endY - Координата отпускания по вертикали.
 * @param rect - Прямоугольник кнопки.
 * @param hitInside - Точка отпускания попала в кнопку или её содержимое.
 * @returns OK, если можно сохранить, иначе короткая причина отказа.
 */
export const composerTapReleaseReason = (
  tap: ComposerTapInterface,
  endX: number,
  endY: number,
  rect: ComposerTapRectInterface,
  hitInside: boolean,
): string => {
  if (!hitInside) {
    return 'HIT';
  }
  if (endX < rect.left || endX > rect.right || endY < rect.top || endY > rect.bottom) {
    return 'RECT';
  }
  const shift = Math.hypot(endX - tap.startX, endY - tap.startY);
  if (tap.travel > COMPOSER_TAP_SLOP_PX || shift > COMPOSER_TAP_SLOP_PX) {
    return 'SLOP';
  }
  return 'OK';
};

/**
 * Узел кнопки из события.
 *
 * Ссылка на основную круглую кнопку после отрисовки остаётся пустой:
 * обёртка волны подменяет ref у самого элемента, и проверка `ref.current`
 * отбрасывает уже дошедшее нажатие.
 *
 * @param target - currentTarget события.
 * @returns Элемент кнопки или null.
 */
export const composerTapNode = (target: EventTarget | null): HTMLElement | null => {
  if (target instanceof HTMLElement) {
    return target;
  }
  return null;
};

/**
 * Отпускание не над кнопкой: правку не трогает и глушит последующий click.
 *
 * @param tap - Состояние текущего касания.
 */
export const rejectComposerTap = (tap: ComposerTapInterface): void => {
  tap.armed = false;
  tap.handled = true;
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
