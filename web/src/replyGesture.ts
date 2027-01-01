import type { MessageReactionsInterface } from '@/types';

/** Порог, после которого жест считается ответом, в пикселях. */
export const SWIPE_REPLY_PX = 56;

/** Дальше пузырь не уезжает, чтобы не уходить за край. */
export const SWIPE_MAX_PX = 84;

/** Короче этого сдвига ещё не ясно, вертикаль это или ответ. */
export const SWIPE_SLOP_PX = 8;

/** Два касания ближе этого интервала — тоже ответ. */
export const DOUBLE_TAP_MS = 280;

/** Долгое нажатие открывает меню реакций, не ответ. */
export const LONG_PRESS_MS = 450;

/** Сдвиг отменяет долгое нажатие. */
export const LONG_PRESS_CANCEL_PX = 10;

/** Цитата, которую Mini App показывает над полем и в пузыре. */
export interface QuoteInterface {
  messageId: string | null;
  text: string;
  senderName: string | null;
}

const mediaLabels: Record<string, string> = {
  photo: 'Фото',
  video: 'Видео',
  file: 'Файл',
  voice: 'Голосовое',
  audio: 'Аудио',
  sticker: 'Стикер',
  poll: 'Опрос',
  contact: 'Контакт',
  share: 'Ссылка',
  call: 'Звонок',
};

/**
 * Решает, прокрутка это или ответ.
 * Влево и сильнее вертикали — ответ, как свайп в Telegram: пузырь едет влево.
 * Вправо не перехватываем. Жест отмены голосового живёт только на микрофоне.
 *
 * @param dx - Сдвиг пальца по горизонтали.
 * @param dy - Сдвиг пальца по вертикали.
 * @returns wait, пока сдвиг маленький; reply или scroll.
 */
export const swipeLock = (
  dx: number,
  dy: number,
): 'wait' | 'scroll' | 'reply' => {
  if (Math.abs(dx) < SWIPE_SLOP_PX && Math.abs(dy) < SWIPE_SLOP_PX) {
    return 'wait';
  }
  if (dx < -SWIPE_SLOP_PX && Math.abs(dx) > Math.abs(dy)) {
    return 'reply';
  }
  return 'scroll';
};

/**
 * Насколько сдвинуть пузырь влево. Вправо и за потолок не едем.
 *
 * @param dx - Сдвиг пальца. Отрицательный — влево.
 * @returns Отрицательные пиксели для transform.
 */
export const swipeShift = (dx: number): number => {
  if (dx >= 0) {
    return 0;
  }
  const left = Math.min(-dx, SWIPE_MAX_PX);
  return -left;
};

/**
 * Порог ответа уже пройден, можно коротко вибрировать и по отпусканию отвечать.
 *
 * @param shift - Уже ограниченный сдвиг пузыря, отрицательный влево.
 * @returns true, если палец уехал достаточно далеко.
 */
export const swipeArmed = (shift: number): boolean => -shift >= SWIPE_REPLY_PX;

/**
 * Второе касание того же пузыря без долгой паузы.
 *
 * @param previousId - id прошлого касания или null.
 * @param previousAt - Время прошлого касания.
 * @param id - id текущего пузыря.
 * @param now - Время текущего отпускания.
 * @returns true, если это двойное касание.
 */
export const isDoubleTap = (
  previousId: string | null,
  previousAt: number,
  id: string,
  now: number,
): boolean => {
  if (previousId === null || previousId !== id) {
    return false;
  }
  const delta = now - previousAt;
  return delta >= 0 && delta < DOUBLE_TAP_MS;
};

/**
 * Текст цитаты или подпись вида вложения.
 *
 * Без текста берёт имя вложения: вопрос опроса, имя контакта, название файла.
 * Общее слово вроде «Опрос» остаётся, только если имени нет.
 *
 * @param text - Текст сообщения.
 * @param kind - kind первого вложения или null.
 * @param name - Имя первого вложения или null.
 * @returns Короткая строка.
 */
export const snippetOf = (
  text: string,
  kind: string | null,
  name?: string | null,
): string => {
  const cleaned = text.replace(/\s+/g, ' ').trim();
  if (cleaned) {
    if (cleaned.length > 80) {
      return `${cleaned.slice(0, 80)}…`;
    }
    return cleaned;
  }
  const named = (name ?? '').replace(/\s+/g, ' ').trim();
  if (named) {
    if (named.length > 80) {
      return `${named.slice(0, 80)}…`;
    }
    return named;
  }
  if (kind && mediaLabels[kind]) {
    return mediaLabels[kind];
  }
  return 'Сообщение';
};

/**
 * Подпись автора над цитатой. Своё сообщение — «Вы».
 *
 * @param own - Сообщение отправлено нами.
 * @param senderName - Имя собеседника или null.
 * @returns Короткая подпись.
 */
export const replyAuthor = (
  own: boolean,
  senderName: string | null,
): string => {
  if (own) {
    return 'Вы';
  }
  if (senderName) {
    return senderName;
  }
  return 'Сообщение';
};

/**
 * Цитата для пузыря, если сервер её не вернул.
 *
 * @param id - id исходного сообщения.
 * @param text - Его текст.
 * @param own - Оно наше.
 * @param senderName - Имя автора.
 * @param kind - Вид вложения или null.
 * @param name - Имя вложения или null.
 * @returns Цитата ленты.
 */
export const quoteFrom = (
  id: string,
  text: string,
  own: boolean,
  senderName: string | null,
  kind: string | null,
  name?: string | null,
): QuoteInterface => ({
  messageId: id,
  text: snippetOf(text, kind, name),
  senderName: replyAuthor(own, senderName),
});

/**
 * Оставляет уже показанную цитату, а пустую дополняет той, что пришла следом.
 * Так повтор сокета не стирает ответ и не перерисовывает пузырь зря.
 *
 * @param current - Сообщение, которое уже в ленте.
 * @param incoming - То же сообщение из сокета или ответа отправки.
 * @returns Прежнее сообщение или копия с цитатой.
 */
export const fillReply = <T extends { reply: unknown; }>(
  current: T,
  incoming: T,
): T => {
  if (current.reply || !incoming.reply) {
    return current;
  }
  return { ...current, reply: incoming.reply };
};

/**
 * Оставляет уже показанную пересылку, пустую дополняет той, что пришла следом.
 *
 * @param current - Сообщение в ленте.
 * @param incoming - То же из сокета.
 * @returns Прежнее или копия с пересылкой.
 */
export const fillForward = <T extends { forward: unknown; }>(
  current: T,
  incoming: T,
): T => {
  if (current.forward || !incoming.forward) {
    return current;
  }
  return { ...current, forward: incoming.forward };
};

/**
 * Не затирает цитату и пересылку при повторной доставке.
 *
 * @param current - Сообщение в ленте.
 * @param incoming - Обновление с сервера.
 * @returns Объединённое сообщение.
 */
/**
 * Оставляет счётчики, если в обновлении их нет.
 *
 * @param current - Сообщение в ленте.
 * @param incoming - Обновление с сервера.
 * @returns Объединённое сообщение.
 */
export const fillReactions = <T extends { reactions?: MessageReactionsInterface; }>(
  current: T,
  incoming: T,
): T => {
  if (incoming.reactions === undefined || incoming.reactions === null) {
    return current;
  }
  return { ...current, reactions: incoming.reactions };
};

export const mergeLiveMessage = <
  T extends { reply: unknown; forward: unknown; reactions?: MessageReactionsInterface; },
>(
  current: T,
  incoming: T,
): T => fillReactions(fillForward(fillReply(current, incoming), incoming), incoming);

/**
 * Полоса ответа после успешного повтора.
 *
 * Снимает её только если она всё ещё указывает на то же сообщение,
 * на которое отвечал черновик. Новый ответ, начатый пока шёл повтор, остаётся.
 *
 * @param current - Сообщение в полосе или null.
 * @param replyTo - id из черновика. Пусто, если повтор без ответа.
 * @returns null, если полосу снимаем; иначе текущее сообщение.
 */
export const replyAfterSuccessfulRetry = <Message extends { id: string; }>(
  current: Message | null,
  replyTo: string | null,
): Message | null => {
  if (replyTo === null) {
    return current;
  }
  if (current === null) {
    return null;
  }
  if (current.id === replyTo) {
    return null;
  }
  return current;
};
