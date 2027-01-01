/** initData текущего запуска. Заголовок, не cookie: так короче и предсказуемее. */
let initData = '';

/** Запоминает подпись Telegram на время вкладки. */
export const setInitData = (value: string): void => {
  initData = value;
};

/** Заголовки для запросов, которые идут мимо api(). */
export const authHeaders = (): Headers => {
  const headers = new Headers();
  if (initData) {
    headers.set('X-Telegram-Init-Data', initData);
  }
  return headers;
};

/** Ошибка API с кодом, чтобы экран мог сказать по-русски. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly detail: string,
  ) {
    super(detail);
  }
}

/**
 * Приводит ошибку запроса к ApiError. Ответ RTK Query приходит объектом.
 *
 * @param error - То, что поймал экран.
 * @returns Ошибка с кодом.
 */
export const toApiError = (error: unknown): ApiError => {
  if (error instanceof ApiError) {
    return error;
  }
  if (isStatusError(error)) {
    return new ApiError(error.status, error.detail);
  }
  return new ApiError(0, '');
};

/** Текст для человека по коду ответа. */
export const gateText = (error: unknown): string => {
  const parsed = toApiError(error);
  if (parsed.status === 403) {
    return 'Нет доступа.';
  }
  if (parsed.status === 409 && parsed.detail === 'max_not_linked') {
    return 'Войдите в MAX на этом экране.';
  }
  if (parsed.status === 503 && parsed.detail === 'max_unavailable') {
    return 'Связь с MAX прервалась. Откройте Mini App снова.';
  }
  if (parsed.status === 503) {
    return 'Чаты ещё поднимаются. Откройте через минуту.';
  }
  if (parsed.status === 413) {
    return 'Файл больше 48 МБ.';
  }
  if (parsed.detail === 'voice_convert') {
    return 'Не получилось подготовить голосовое.';
  }
  if (parsed.detail === 'send_failed') {
    return 'Сообщение не доставлено. Нажмите, чтобы отправить ещё раз.';
  }
  if (parsed.detail === 'edit_failed') {
    return 'Не удалось изменить сообщение.';
  }
  if (parsed.detail === 'edit_not_allowed') {
    return 'Это сообщение нельзя изменить.';
  }
  if (parsed.detail === 'not_own') {
    return 'Можно менять только свои сообщения.';
  }
  if (parsed.detail === 'missing') {
    return 'Сообщение уже недоступно.';
  }
  if (parsed.detail === 'delete_failed') {
    return 'Не удалось удалить сообщение.';
  }
  return 'Не удалось загрузить чаты.';
};

/** Текст ошибки входа MAX по коду API. */
export const linkErrorText = (error: unknown): string => {
  if (typeof error === 'string' && LINK_ERRORS[error]) {
    return LINK_ERRORS[error];
  }
  const parsed = toApiError(error);
  const mapped = LINK_ERRORS[parsed.detail];
  if (mapped) {
    return mapped;
  }
  if (parsed.status === 503) {
    return 'Сервис ещё поднимается. Попробуйте через минуту.';
  }
  if (parsed.status === 403) {
    return 'Нет доступа.';
  }
  return 'Не получилось войти в MAX.';
};

const LINK_ERRORS: Record<string, string> = {
  phone: 'Нужен номер в международном виде.',
  code_format: 'Код — только цифры, 4–8 знаков.',
  password_empty: 'Введите пароль.',
  wrong_code: 'Неверный код. Проверьте SMS и попробуйте снова.',
  expired_code: 'Время кода истекло. Запросите новый.',
  wrong_password: 'Неверный пароль. Попробуйте ещё раз.',
  too_many_attempts: 'Слишком много попыток. Подождите и начните снова.',
  flood_wait: 'MAX просит подождать перед следующей попыткой.',
  need_2fa_app:
    'Включите двухфакторную защиту в официальном приложении MAX и войдите снова.',
  auth_failed: 'Не получилось войти. Проверьте номер и код.',
  already_linked: 'MAX уже подключён.',
  phone_taken: 'Этот номер привязан к другому Telegram.',
  sms_timeout: 'MAX долго не отправляет SMS. Попробуйте позже.',
  not_waiting_code: 'Сейчас код не ждут. Начните вход заново.',
  not_waiting_password: 'Сейчас пароль не ждут. Начните вход заново.',
  not_linked: 'Аккаунт MAX не привязан.',
};

/**
 * У ошибки есть числовой код и строка detail.
 *
 * @param error - Пойманное значение.
 * @returns true, если это ответ API без класса.
 */
const isStatusError = (
  error: unknown,
): error is { status: number; detail: string; } => {
  if (typeof error !== 'object' || error === null) {
    return false;
  }
  if (!('status' in error) || !('detail' in error)) {
    return false;
  }
  return typeof error.status === 'number' && typeof error.detail === 'string';
};

/**
 * Запрос к своему API. initData уходит заголовком.
 * JSON собирается сам, FormData уходит как есть.
 */
export const api = async <T>(path: string, init: RequestInit = {}): Promise<T> => {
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
};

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
export const fetchAuthedBlob = async (path: string): Promise<string> => {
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
};

/** Подпись для первого кадра сокета. В адресе её нет: uvicorn пишет URL в лог. */
export const currentInitData = (): string => {
  return initData;
};

/** Адрес сокета без подписи. */
export const socketUrl = (): string => {
  const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${protocol}//${location.host}/api/ws`;
};
