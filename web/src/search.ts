/** Пауза перед запросом поиска, миллисекунды. */
export const SEARCH_DEBOUNCE_MS = 280;

/** Одно совпадение в ленте или в общем поиске. */
export interface SearchHitInterface {
  chatId: string;
  messageId: string;
  time: number;
  text: string;
  snippet: string;
  chatTitle: string;
  hasAvatar: boolean;
  avatarVersion: string;
}

/** Страница поиска сообщений. */
export interface SearchPageInterface {
  hits: SearchHitInterface[];
  total: number;
  hasMore: boolean;
}

/** Кусок строки: обычный текст или совпадение. */
export interface SearchPartInterface {
  text: string;
  match: boolean;
}

/**
 * Складывает строку для сравнения: регистр и ё как е.
 *
 * @param text - Исходная строка.
 * @returns Нормализованная строка.
 */
export const foldSearch = (text: string): string =>
  text.toLocaleLowerCase('ru-RU').replaceAll('ё', 'е');

/**
 * Режет строку на куски совпадения и остальное.
 *
 * @param text - Текст сообщения или сниппет.
 * @param query - Запрос пользователя.
 * @returns Куски в исходном регистре.
 */
export const splitHighlight = (text: string, query: string): SearchPartInterface[] => {
  const needle = foldSearch(query.trim());
  if (!needle) {
    return [{ text, match: false }];
  }
  const folded = foldSearch(text);
  const parts: SearchPartInterface[] = [];
  let cursor = 0;
  while (cursor < text.length) {
    const at = folded.indexOf(needle, cursor);
    if (at < 0) {
      parts.push({ text: text.slice(cursor), match: false });
      break;
    }
    if (at > cursor) {
      parts.push({ text: text.slice(cursor, at), match: false });
    }
    parts.push({ text: text.slice(at, at + needle.length), match: true });
    cursor = at + needle.length;
  }
  if (parts.length === 0) {
    return [{ text, match: false }];
  }
  return parts;
};

/**
 * Есть ли в тексте запрос без учёта регистра и ё/е.
 *
 * @param text - Текст сообщения.
 * @param query - Запрос.
 * @returns true, если есть совпадение.
 */
export const textMatches = (text: string, query: string): boolean => {
  const needle = foldSearch(query.trim());
  if (!needle) {
    return false;
  }
  return foldSearch(text).includes(needle);
};

/**
 * Совпадения среди уже загруженных сообщений, от новых к старым.
 *
 * @param items - Лента от старых к новым.
 * @param query - Запрос.
 * @returns id сообщений.
 */
export const loadedMatchIds = (
  items: { id: string; text: string; }[],
  query: string,
): string[] => {
  const ids: string[] = [];
  for (let index = items.length - 1; index >= 0; index -= 1) {
    const item = items[index];
    if (item && textMatches(item.text, query)) {
      ids.push(item.id);
    }
  }
  return ids;
};

/**
 * Следующий номер совпадения по кругу.
 *
 * @param current - Текущий индекс с нуля.
 * @param total - Сколько совпадений.
 * @param older - true — к более старому.
 * @returns Новый индекс или -1, если совпадений нет.
 */
export const nextMatchIndex = (
  current: number,
  total: number,
  older: boolean,
): number => {
  if (total <= 0) {
    return -1;
  }
  if (current < 0) {
    return 0;
  }
  if (older) {
    return (current + 1) % total;
  }
  return (current - 1 + total) % total;
};

/**
 * Нужно ли грузить более старую страницу, чтобы дойти до сообщения.
 *
 * @param found - Сообщение уже есть в ленте.
 * @param hasMore - Выше ещё есть история.
 * @param loading - Страница уже едет.
 * @returns true, если надо запросить старые сообщения.
 */
export const shouldLoadOlderForJump = (
  found: boolean,
  hasMore: boolean,
  loading: boolean,
): boolean => {
  if (found || loading) {
    return false;
  }
  return hasMore;
};

/**
 * Подпись «N из M» для панели поиска в чате.
 *
 * @param index - Текущий номер с нуля.
 * @param total - Сколько совпадений.
 * @returns Строка или пустая, если искать нечего.
 */
export const matchCountLabel = (index: number, total: number): string => {
  if (total <= 0 || index < 0) {
    return '0 из 0';
  }
  return `${index + 1} из ${total}`;
};

/**
 * Ответ поиска ещё относится к текущему запросу.
 *
 * @param started - Номер запроса, который ушёл на сервер.
 * @param current - Номер последнего запроса.
 * @returns true, если ответ можно показать.
 */
export const isCurrentSearch = (started: number, current: number): boolean =>
  started === current;

/**
 * Пора догрузить следующую страницу совпадений.
 *
 * @param index - Текущее совпадение с нуля.
 * @param loaded - Сколько id уже лежит в панели.
 * @param hasMore - Сервер обещал ещё страницу.
 * @returns true, если стрелка подошла к концу загруженного.
 */
export const shouldLoadMoreMatches = (
  index: number,
  loaded: number,
  hasMore: boolean,
): boolean => {
  if (!hasMore || loaded <= 0 || index < 0) {
    return false;
  }
  return index >= loaded - 3;
};

/**
 * Сообщения нет в ленте, и окно вокруг него ещё не просили.
 *
 * @param found - Сообщение уже есть среди загруженных.
 * @param alreadyAsked - Окно вокруг этого id уже запрашивали.
 * @returns true, если надо загрузить историю вокруг сообщения.
 */
export const shouldLoadAroundForJump = (
  found: boolean,
  alreadyAsked: boolean,
): boolean => {
  if (found || alreadyAsked) {
    return false;
  }
  return true;
};
