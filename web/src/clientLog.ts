import { api } from '@/api';

const storageKey = 'mb-client-faults';
let installed = false;
let flushPromise: Promise<void> | null = null;

/**
 * Запоминает необработанные ошибки, чтобы следующий запуск отправил их на сервер.
 */
export const installClientLog = (): void => {
  if (installed) {
    return;
  }
  installed = true;
  window.addEventListener('error', event => {
    const where = event.filename ? ` @ ${event.filename}:${event.lineno}` : '';
    remember(`${event.message}${where}`);
  });
  window.addEventListener('unhandledrejection', event => {
    const reason: unknown = event.reason;
    const text = reason instanceof Error ? reason.message : String(reason);
    remember(text);
  });
};

/**
 * Отправляет накопленные сбои и журнал жеста. Повторный вызов на этой странице ничего не шлёт.
 * Строки жеста на месте: их ещё прочитает поле ввода.
 */
export const flushClientLog = (): Promise<void> => {
  if (flushPromise) {
    return flushPromise;
  }
  flushPromise = sendFaults();
  return flushPromise;
};

/** Отправляет накопленное. После удачи строки сбоев стираются, журнал жеста остаётся. */
const sendFaults = async (): Promise<void> => {
  const lines = [...peekFaults(), ...peekGesture()].slice(-20);
  if (lines.length === 0) {
    return;
  }
  try {
    await api<void>('/api/client-log', {
      method: 'POST',
      body: JSON.stringify({ lines }),
    });
    sessionStorage.removeItem(storageKey);
  } catch {
    flushPromise = null;
  }
};

/**
 * Кладёт одну строку в sessionStorage.
 *
 * @param text - Текст ошибки без переводов строк.
 */
const remember = (text: string): void => {
  const line = text.replace(/\s+/g, ' ').trim().slice(0, 180);
  if (!line) {
    return;
  }
  console.warn('[client]', line);
  try {
    const rows = peekFaults();
    rows.push(`${Date.now()} ${line}`);
    sessionStorage.setItem(storageKey, JSON.stringify(rows.slice(-12)));
  } catch {
    return;
  }
};

/**
 * Читает сохранённые сбои. Битый JSON считается пустым.
 *
 * @returns Последние строки.
 */
const peekFaults = (): string[] => read(storageKey);

/**
 * Читает журнал жеста, не стирая его.
 *
 * @returns Строки или пустой список.
 */
const peekGesture = (): string[] => {
  const rows = read('mb-voice-gesture');
  if (rows.length === 0) {
    return [];
  }
  return ['gesture', ...rows];
};

/**
 * Читает JSON-массив строк из sessionStorage.
 *
 * @param key - Ключ хранилища.
 * @returns Строки.
 */
const read = (key: string): string[] => {
  try {
    const raw = sessionStorage.getItem(key);
    if (!raw) {
      return [];
    }
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) {
      return [];
    }
    return parsed.filter((item): item is string => typeof item === 'string');
  } catch {
    return [];
  }
};
