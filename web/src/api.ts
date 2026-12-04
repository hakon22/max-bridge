/** initData текущего запуска. Заголовок, не cookie: так короче и предсказуемее. */
let initData = '';

/** Запоминает подпись Telegram на время вкладки. */
export function setInitData(value: string): void {
  initData = value;
}

/** Заголовки для запросов, которые идут мимо api(). */
export function authHeaders(): Headers {
  const headers = new Headers();
  if (initData) {
    headers.set('X-Telegram-Init-Data', initData);
  }
  return headers;
}

/** Ошибка API с кодом, чтобы экран мог сказать по-русски. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly detail: string,
  ) {
    super(detail);
  }
}

/** Текст для человека по коду ответа. */
export function gateText(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 403) {
      return 'Нет доступа.';
    }
    if (error.status === 409) {
      return 'Привяжите MAX командой /link в боте.';
    }
    if (error.status === 503) {
      return 'Чаты ещё поднимаются. Откройте через минуту.';
    }
    if (error.status === 413) {
      return 'Файл больше 48 МБ.';
    }
    if (error.detail === 'voice_convert') {
      return 'Не получилось подготовить голосовое.';
    }
  }
  return 'Не удалось загрузить чаты.';
}

/**
 * Запрос к своему API. initData уходит заголовком.
 * JSON собирается сам, FormData уходит как есть.
 */
export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  authHeaders().forEach((value, key) => headers.set(key, value));
  if (
    init.body &&
    !(init.body instanceof FormData) &&
    !headers.has('Content-Type')
  ) {
    headers.set('Content-Type', 'application/json');
  }
  const response = await fetch(path, { ...init, headers });
  if (!response.ok) {
    let detail: string;
    try {
      detail = String((await response.json()).detail ?? '');
    } catch {
      detail = response.statusText;
    }
    throw new ApiError(response.status, detail);
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

let blobUrls = 0;

/** Сколько blob-адресов ещё не отозвано. Картинки ими больше не живут. */
export const blobUrlCount = (): number => blobUrls;

/**
 * Отзывает blob-адрес и уменьшает счётчик.
 *
 * @param url - Адрес из fetchAuthedBlob.
 */
export const releaseBlobUrl = (url: string): void => {
  if (!url.startsWith('blob:')) {
    return;
  }
  URL.revokeObjectURL(url);
  blobUrls = Math.max(0, blobUrls - 1);
};

/** Скачивает файл с подписью и отдаёт blob URL. Вызывающий сам его отзывает. */
export async function fetchAuthedBlob(path: string): Promise<string> {
  if (path.startsWith('data:') || path.startsWith('blob:')) {
    return path;
  }
  const response = await fetch(path, { headers: authHeaders() });
  if (!response.ok) {
    throw new ApiError(response.status, 'media');
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  blobUrls += 1;
  return url;
}

/** Подпись для первого кадра сокета. В адресе её нет: uvicorn пишет URL в лог. */
export function currentInitData(): string {
  return initData;
}

/** Адрес сокета без подписи. */
export function socketUrl(): string {
  const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${protocol}//${location.host}/api/ws`;
}
