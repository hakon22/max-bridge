import { api, blobUrlCount } from '@/api';
import { liveAudioCount, liveStreamCount } from '@/audio';
import { createEditTapLog } from '@/editTapLog';
import { hideAfterHeartbeat } from '@/pageLife';

const faultKey = 'mb-client-faults';
const pulseKey = 'mb-pulse';

/** Снимок страницы, который она успела записать до смерти. */
interface PulseInterface {
  t: number;
  img: number;
  video: number;
  lottie: number;
  ctx: number;
  stream: number;
  blob: number;
  mem: string;
  hide: string;
  vis: string;
  freeze: string;
  tg: string;
}

const emptyPulse = (): PulseInterface => ({
  t: 0,
  img: 0,
  video: 0,
  lottie: 0,
  ctx: 0,
  stream: 0,
  blob: 0,
  mem: '-',
  hide: '',
  vis: '',
  freeze: '',
  tg: '',
});

let installed = false;
let lifeBound = false;
let flushPromise: Promise<void> | null = null;
let previous: PulseInterface | null = null;
let pulse = emptyPulse();
let telegramBound = false;

const telegramNames: Record<string, string> = {
  viewportChanged: 'vp',
  fullscreenChanged: 'fs',
  activated: 'act',
  deactivated: 'deact',
};

/**
 * Запоминает необработанные ошибки и начинает пульс.
 * Следующий запуск отправит и ошибки, и то, чем страница была занята перед смертью.
 */
export const installClientLog = (): void => {
  if (installed) {
    return;
  }
  installed = true;
  previous = readPulse();
  pulse = emptyPulse();
  window.addEventListener('error', event => {
    const where = event.filename ? ` @ ${event.filename}:${event.lineno}` : '';
    remember(`${event.message}${where}`);
  });
  window.addEventListener('unhandledrejection', event => {
    const reason: unknown = event.reason;
    const text = reason instanceof Error ? reason.message : String(reason);
    remember(text);
  });
  watchPageLife();
  writePulse();
  window.setInterval(writePulse, 500);
};

/**
 * Слушает уход страницы и события окна. Повторный вызов только добирает окно, если скрипт опоздал.
 */
export const watchPageLife = (): void => {
  if (!installed) {
    return;
  }
  bindLife();
  bindTelegram();
};

const editTapLog = createEditTapLog(
  lines => {
    api<void>('/api/client-log', {
      method: 'POST',
      body: JSON.stringify({ lines }),
    }).catch(() => undefined);
  },
  {
    schedule: (run, delayMs) => window.setTimeout(run, delayMs),
    cancel: id => window.clearTimeout(id),
  },
);

/**
 * Начинает журнал касания галочки или отмены.
 *
 * Повторный вызов того же касания строки не сбрасывает.
 */
export const beginEditTap = (): void => {
  editTapLog.begin();
};

/**
 * Кладёт решение касания в журнал этого нажатия.
 *
 * На сервер строка сама не уходит. Текст сообщения сюда не кладётся.
 *
 * @param line - Короткая причина без префикса.
 */
export const noteEditTap = (line: string): void => {
  const text = `[EditTap] ${line}`.replace(/\s+/g, ' ').trim().slice(0, 180);
  if (text === '[EditTap]') {
    return;
  }
  console.info(text);
  editTapLog.note(line);
};

/**
 * Касание не сохранилось: отказ, ранний выход или ошибка.
 *
 * Строки уходят одним запросом после короткой паузы.
 */
export const failEditTap = (): void => {
  editTapLog.fail();
};

/**
 * Касание дошло до сохранения или отмены. Журнал этого нажатия не отправляется.
 */
export const succeedEditTap = (): void => {
  editTapLog.succeed();
};

/**
 * Отправляет снимок, только если прошлая страница кончилась нештатно.
 * Повторный вызов на этой странице ничего не шлёт. Журнал жеста не стирается.
 */
export const flushClientLog = (): Promise<void> => {
  if (flushPromise) {
    return flushPromise;
  }
  flushPromise = sendFaults();
  return flushPromise;
};

/**
 * Обычное первое открытие отчёт не шлёт.
 * Не шлёт и перезагрузку, если pagehide записан после последнего пульса:
 * так Telegram закрывает и снова открывает Mini App.
 * Шлёт, если документ выброшен, жест или ошибка не закрыты,
 * либо пульс прошлой страницы есть, а pagehide она записать не успела.
 *
 * @returns true, если строки стоит отправить.
 */
const abnormalEnd = (): boolean => {
  if (peekFaults().length > 0 || peekGesture().length > 0) {
    return true;
  }
  if (previous && hideAfterHeartbeat(previous.t, previous.hide)) {
    return false;
  }
  const timing = performance.getEntriesByType('navigation')[0] as
    | PerformanceNavigationTiming
    | undefined;
  if (timing?.type === 'reload' || pageDiscarded()) {
    return true;
  }
  if (!previous?.t) {
    return false;
  }
  const hide = previous.hide;
  return !hide.startsWith('pagehide@') && !hide.startsWith('persisted@');
};

/** Отправляет накопленное. После удачи строки сбоев стираются. */
const sendFaults = async (): Promise<void> => {
  if (!abnormalEnd()) {
    return;
  }
  const lines = [
    ...bootLines(),
    ...peekGesture().slice(0, 8),
    ...peekFaults(),
  ].slice(0, 24);
  if (lines.length === 0) {
    return;
  }
  try {
    await api<void>('/api/client-log', {
      method: 'POST',
      body: JSON.stringify({ lines }),
    });
    sessionStorage.removeItem(faultKey);
  } catch {
    flushPromise = null;
  }
};

/**
 * Строки про этот запуск и про страницу, которая умерла.
 *
 * @returns Короткие строки для лога.
 */
const bootLines = (): string[] => {
  const timing = performance.getEntriesByType('navigation')[0] as
    | PerformanceNavigationTiming
    | undefined;
  const nav = timing?.type || 'none';
  const discarded = pageDiscarded() ? '1' : '0';
  const beat = previous?.t ? String(Math.max(0, Date.now() - previous.t)) : '-';
  const lines = [`boot nav=${nav} discarded=${discarded} beat=${beat}`];
  if (!previous) {
    return lines;
  }
  lines.push(
    `was mem=${previous.mem || '-'} img=${previous.img} video=${previous.video} lottie=${previous.lottie} ctx=${previous.ctx} stream=${previous.stream} blob=${previous.blob} life hide=${stampAge(previous.hide)} vis=${stampAge(previous.vis)} freeze=${stampAge(previous.freeze)} tg=${listAge(previous.tg)}`,
  );
  return lines;
};

/**
 * Была ли вкладка выброшена из памяти до этого открытия.
 *
 * @returns true, если документ помечен как сброшенный.
 */
const pageDiscarded = (): boolean => {
  const doc = document as Document & { wasDiscarded?: boolean; };
  return doc.wasDiscarded === true;
};

/**
 * Превращает «имя@время» в «имя:сколько мс назад».
 *
 * @param raw - Запись или пустая строка.
 * @returns Короткий возраст.
 */
const stampAge = (raw: string): string => {
  const split = raw.lastIndexOf('@');
  if (split < 0) {
    return '-';
  }
  const name = raw.slice(0, split);
  const stamp = Number(raw.slice(split + 1));
  if (!name || !Number.isFinite(stamp)) {
    return '-';
  }
  return `${name}:${Math.max(0, Date.now() - stamp)}`;
};

/**
 * Возраст нескольких событий через запятую.
 *
 * @param raw - Список «код@время».
 * @returns Возраст или прочерк.
 */
const listAge = (raw: string): string => {
  if (!raw) {
    return '-';
  }
  const parts = raw.split(',').map(stampAge).filter(part => part !== '-');
  return parts.length > 0 ? parts.join(',') : '-';
};

/** Пишет пульс: время, память и сколько медиа сейчас живо. */
const writePulse = (): void => {
  pulse.t = Date.now();
  pulse.img = document.querySelectorAll('img').length;
  pulse.video = document.querySelectorAll('video').length;
  pulse.lottie = document.querySelectorAll('[data-lottie]').length;
  pulse.ctx = liveAudioCount();
  pulse.stream = liveStreamCount();
  pulse.blob = blobUrlCount();
  pulse.mem = heapLabel();
  persistPulse();
};

/**
 * Куча, если браузер её сообщает. Иначе прочерк.
 *
 * @returns «занято/предел» в мегабайтах.
 */
const heapLabel = (): string => {
  const memory = (
    performance as Performance & {
      memory?: { usedJSHeapSize: number; jsHeapSizeLimit: number; };
    }
  ).memory;
  if (!memory) {
    return '-';
  }
  const used = Math.round(memory.usedJSHeapSize / 1048576);
  const limit = Math.round(memory.jsHeapSizeLimit / 1048576);
  return `${used}/${limit}`;
};

/** Подписывается на уход страницы один раз. */
const bindLife = (): void => {
  if (lifeBound) {
    return;
  }
  lifeBound = true;
  window.addEventListener('pagehide', event => {
    pulse.hide = `${event.persisted ? 'persisted' : 'pagehide'}@${Date.now()}`;
    persistPulse();
  });
  document.addEventListener('visibilitychange', () => {
    pulse.vis = `${document.visibilityState}@${Date.now()}`;
    persistPulse();
  });
  document.addEventListener('freeze', () => {
    pulse.freeze = `freeze@${Date.now()}`;
    persistPulse();
  });
};

/** Запоминает события окна, которые бывают перед закрытием. */
const bindTelegram = (): void => {
  if (telegramBound) {
    return;
  }
  const app = window.Telegram?.WebApp;
  if (!app?.onEvent) {
    return;
  }
  telegramBound = true;
  for (const [name, code] of Object.entries(telegramNames)) {
    app.onEvent(name, () => {
      noteTelegram(code);
    });
  }
};

/**
 * Кладёт короткое имя события в хвост из четырёх.
 *
 * @param code - vp, fs, act или deact.
 */
const noteTelegram = (code: string): void => {
  const row = `${code}@${Date.now()}`;
  const rows = pulse.tg ? pulse.tg.split(',') : [];
  rows.push(row);
  pulse.tg = rows.slice(-4).join(',');
  persistPulse();
};

/** Сохраняет пульс. Ошибка хранилища не должна ронять страницу. */
const persistPulse = (): void => {
  try {
    sessionStorage.setItem(pulseKey, JSON.stringify(pulse));
  } catch {
    return;
  }
};

/**
 * Читает пульс прошлого запуска.
 *
 * @returns Снимок или null.
 */
const readPulse = (): PulseInterface | null => {
  try {
    const raw = sessionStorage.getItem(pulseKey);
    if (!raw) {
      return null;
    }
    const parsed: unknown = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object') {
      return null;
    }
    const row = parsed as Partial<PulseInterface>;
    return {
      ...emptyPulse(),
      t: typeof row.t === 'number' ? row.t : 0,
      img: typeof row.img === 'number' ? row.img : 0,
      video: typeof row.video === 'number' ? row.video : 0,
      lottie: typeof row.lottie === 'number' ? row.lottie : 0,
      ctx: typeof row.ctx === 'number' ? row.ctx : 0,
      stream: typeof row.stream === 'number' ? row.stream : 0,
      blob: typeof row.blob === 'number' ? row.blob : 0,
      mem: typeof row.mem === 'string' ? row.mem : '-',
      hide: typeof row.hide === 'string' ? row.hide : '',
      vis: typeof row.vis === 'string' ? row.vis : '',
      freeze: typeof row.freeze === 'string' ? row.freeze : '',
      tg: typeof row.tg === 'string' ? row.tg : '',
    };
  } catch {
    return null;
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
    sessionStorage.setItem(faultKey, JSON.stringify(rows.slice(-12)));
  } catch {
    return;
  }
};

/**
 * Читает сохранённые сбои. Битый JSON считается пустым.
 *
 * @returns Последние строки.
 */
const peekFaults = (): string[] => read(faultKey);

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
