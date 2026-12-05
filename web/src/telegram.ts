import { watchPageLife } from '@/clientLog';
import { bindEdgeBack } from '@/edgeBack';
import { fitViewport, type ViewportFitInterface } from '@/viewport';

/** Отступы безопасной зоны в пикселях. */
interface InsetsInterface {
  top: number;
  bottom: number;
  left: number;
  right: number;
}

/** Кусок Telegram WebApp, который нам нужен. Остальное не трогаем. */
interface TelegramWebAppInterface {
  initData: string;
  initDataUnsafe?: { start_param?: string; };
  colorScheme: 'light' | 'dark';
  themeParams: Record<string, string>;
  ready: () => void;
  expand: () => void;
  disableVerticalSwipes?: () => void;
  isVersionAtLeast?: (version: string) => boolean;
  requestFullscreen?: () => void;
  isFullscreen?: boolean;
  viewportHeight?: number;
  viewportStableHeight?: number;
  enableClosingConfirmation?: () => void;
  disableClosingConfirmation?: () => void;
  setHeaderColor?: (color: string) => void;
  setBackgroundColor?: (color: string) => void;
  setBottomBarColor?: (color: string) => void;
  onEvent?: (name: string, handler: () => void) => void;
  offEvent?: (name: string, handler: () => void) => void;
  safeAreaInset?: InsetsInterface;
  contentSafeAreaInset?: InsetsInterface;
  HapticFeedback?: {
    impactOccurred: (style: 'light' | 'medium' | 'heavy') => void;
    notificationOccurred: (type: 'success' | 'warning' | 'error') => void;
    selectionChanged: () => void;
  };
  BackButton: {
    show: () => void;
    hide: () => void;
    onClick: (handler: () => void) => void;
    offClick: (handler: () => void) => void;
  };
  MainButton?: { hide: () => void; };
  SecondaryButton?: { hide: () => void; };
}

declare global {
  interface Window {
    Telegram?: { WebApp?: TelegramWebAppInterface; };
  }
}

/** start_param из Telegram: initDataUnsafe, строка initData или query. */
export const readStartParam = (): string => {
  const app = telegramApp();
  const unsafe = app?.initDataUnsafe?.start_param;
  if (unsafe) {
    return unsafe;
  }
  const fromData = new URLSearchParams(app?.initData || '').get('start_param');
  if (fromData) {
    return fromData;
  }
  return new URLSearchParams(location.search).get('tgWebAppStartParam') || '';
};

/** Возвращает WebApp, если страница открыта внутри Telegram. */
export const telegramApp = (): TelegramWebAppInterface | null => {
  return window.Telegram?.WebApp ?? null;
};

let chromeBound = false;
let swipeHoldLogged = false;

/**
 * Разворачивает Mini App на весь экран и красит страницу в тему.
 * Возвращает initData, если он есть.
 */
export const bootTelegram = (): string => {
  const app = telegramApp();
  if (!app) {
    return '';
  }
  watchPageLife();
  if (!chromeBound) {
    chromeBound = true;
    settleHistory();
    holdVerticalSwipes();
    app.MainButton?.hide();
    app.SecondaryButton?.hide();
    app.ready();
    watchChrome(app);
    openFullscreen(app);
  }
  holdVerticalSwipes();
  applyTheme(app.colorScheme, app.themeParams);
  paintHeader(app);
  paintBottomChrome(app);
  applySafeAreas(app);
  return app.initData || '';
};

/**
 * Отключает вертикальный свайп, которым окно закрывается.
 * До Bot API 7.7 вызов ничего не делает. После полного экрана его нужно повторить:
 * переход сбрасывает жест, и следующий свайп снова закрывает страницу.
 */
export const holdVerticalSwipes = (): void => {
  const app = telegramApp();
  if (!app) {
    return;
  }
  if (app.isVersionAtLeast && !app.isVersionAtLeast('7.7')) {
    if (!swipeHoldLogged) {
      swipeHoldLogged = true;
      console.info('[voice] вертикальный свайп нельзя отключить до 7.7');
    }
    return;
  }
  try {
    app.disableVerticalSwipes?.();
  } catch (error) {
    console.info('[voice] disableVerticalSwipes', error);
  }
};

/** Не добавляет записей истории: жест с края не должен уводить со страницы. */
const settleHistory = (): void => {
  try {
    history.replaceState(history.state, '', location.href);
  } catch {
    return;
  }
};

/**
 * Просит подтверждение, пока идёт запись, чтобы жест не закрыл страницу.
 *
 * @param enabled - true на время записи.
 */
export const setClosingConfirmation = (enabled: boolean): void => {
  const app = telegramApp();
  if (!app) {
    return;
  }
  if (enabled) {
    app.enableClosingConfirmation?.();
    holdVerticalSwipes();
    return;
  }
  app.disableClosingConfirmation?.();
};

/**
 * Полный экран с Bot API 8.0. На старом клиенте страница просто раскрывается.
 *
 * @param app - Объект WebApp.
 */
const openFullscreen = (app: TelegramWebAppInterface): void => {
  const modern = app.isVersionAtLeast?.('8.0') === true;
  if (modern && app.requestFullscreen) {
    try {
      app.requestFullscreen();
      holdVerticalSwipes();
      return;
    } catch {
      app.expand();
      holdVerticalSwipes();
      return;
    }
  }
  app.expand();
  holdVerticalSwipes();
};

/**
 * Следит за полным экраном и отступами. Подписка одна на процесс.
 *
 * @param app - Объект WebApp.
 */
const watchChrome = (app: TelegramWebAppInterface): void => {
  const refresh = () => {
    applySafeAreas(app);
    paintHeader(app);
    paintBottomChrome(app);
    holdVerticalSwipes();
  };
  app.onEvent?.('fullscreenChanged', refresh);
  app.onEvent?.('fullscreenFailed', refresh);
  app.onEvent?.('safeAreaChanged', refresh);
  app.onEvent?.('contentSafeAreaChanged', refresh);
};

/**
 * Красит шапку, чтобы кнопки поверх полного экрана остались контрастными.
 *
 * @param app - Объект WebApp.
 */
const paintHeader = (app: TelegramWebAppInterface): void => {
  const color = app.themeParams.bg_color;
  if (!color) {
    return;
  }
  try {
    app.setHeaderColor?.(color);
    app.setBackgroundColor?.(color);
  } catch {
    return;
  }
};

/**
 * Красит системную нижнюю панель в фон приложения.
 *
 * @param app - Объект WebApp.
 */
const paintBottomChrome = (app: TelegramWebAppInterface): void => {
  const color = app.themeParams.bg_color;
  if (!color || !app.setBottomBarColor) {
    return;
  }
  try {
    app.setBottomBarColor(color);
  } catch {
    return;
  }
};

/**
 * Подгоняет высоту приложения под видимую область WebView раз за кадр.
 * При закрытии клавиатуры берёт первый подтверждённый рост видимой области.
 *
 * @param write - Записывает высоту в пикселях.
 * @returns Отписка от слушателей.
 */
export const bindViewportHeight = (write: (height: number) => void): (() => void) => {
  const app = telegramApp();
  const visual = window.visualViewport;
  let frame: number | null = null;
  let previous: ViewportFitInterface | null = null;

  /** Измеряет область после обновления метрик браузера. */
  const fit = (): void => {
    frame = null;
    const visualHeight = visual?.height || window.innerHeight;
    const layoutHeight = window.innerHeight || visualHeight;
    const fullscreen = app?.isFullscreen === true;
    const telegramHeight = fullscreen
      ? app?.viewportHeight || app?.viewportStableHeight || 0
      : app?.viewportStableHeight || app?.viewportHeight || 0;
    const next = fitViewport({
      width: window.innerWidth,
      fullscreen,
      layoutHeight,
      visualHeight,
      telegramHeight,
    }, previous);
    if (next.height > 0 && next.height !== previous?.height) {
      write(next.height);
    }
    previous = next;
  };

  /** Собирает события Telegram и браузера в один замер на кадр. */
  const schedule = (): void => {
    if (frame === null) {
      frame = window.requestAnimationFrame(fit);
    }
  };

  fit();
  window.addEventListener('resize', schedule);
  document.addEventListener('focusin', schedule);
  document.addEventListener('focusout', schedule);
  visual?.addEventListener('resize', schedule);
  visual?.addEventListener('scroll', schedule);
  app?.onEvent?.('viewportChanged', schedule);
  app?.onEvent?.('fullscreenChanged', schedule);
  return () => {
    if (frame !== null) {
      window.cancelAnimationFrame(frame);
    }
    window.removeEventListener('resize', schedule);
    document.removeEventListener('focusin', schedule);
    document.removeEventListener('focusout', schedule);
    visual?.removeEventListener('resize', schedule);
    visual?.removeEventListener('scroll', schedule);
    app?.offEvent?.('viewportChanged', schedule);
    app?.offEvent?.('fullscreenChanged', schedule);
  };
};

const insetSides = ['top', 'bottom', 'left', 'right'] as const;

/**
 * Пишет отступы в --tg-safe-area-inset-* и --tg-content-safe-area-inset-*.
 *
 * @param app - Объект WebApp.
 */
const applySafeAreas = (app: TelegramWebAppInterface): void => {
  writeInsets('safe-area-inset', app.safeAreaInset);
  writeInsets('content-safe-area-inset', app.contentSafeAreaInset);
};

/**
 * Кладёт четыре стороны в CSS-переменные.
 *
 * @param name - Середина имени переменной.
 * @param inset - Значения из WebApp или пусто.
 */
const writeInsets = (name: string, inset: InsetsInterface | undefined): void => {
  const root = document.documentElement;
  for (const side of insetSides) {
    const value = inset?.[side];
    const pixels = typeof value === 'number' ? value : 0;
    root.style.setProperty(`--tg-${name}-${side}`, `${pixels}px`);
  }
};

/** Короткий тактильный отклик. Вне Telegram ничего не делает. */
export const haptic = (
  kind: 'light' | 'medium' | 'success' | 'selection' | 'error',
): void => {
  const feedback = telegramApp()?.HapticFeedback;
  if (!feedback) {
    return;
  }
  if (kind === 'selection') {
    feedback.selectionChanged();
  } else if (kind === 'success') {
    feedback.notificationOccurred('success');
  } else if (kind === 'error') {
    feedback.notificationOccurred('error');
  } else {
    feedback.impactOccurred(kind);
  }
};

/**
 * Привязывает системную кнопку и свайп к действию «Назад».
 *
 * @param handler - Действие на текущем экране.
 * @returns Отписка от кнопки и свайпа.
 */
export const bindBack = (handler: () => void): () => void => {
  const unbindSwipe = bindEdgeBack(() => {
    haptic('light');
    handler();
  });
  const button = telegramApp()?.BackButton;
  button?.onClick(handler);
  button?.show();
  return () => {
    unbindSwipe();
    button?.offClick(handler);
    button?.hide();
  };
};

/** Цвета, которыми красится и страница, и Ant Design. */
export interface TelegramColorsInterface {
  scheme: 'light' | 'dark';
  bg: string;
  text: string;
  hint: string;
  secondary: string;
  button: string;
  buttonText: string;
}

/** Читает уже применённую тему. До Telegram остаются тёмные цвета из CSS. */
export const readTheme = (): TelegramColorsInterface => {
  const root = document.documentElement;
  const scheme = root.dataset.theme === 'light' ? 'light' : 'dark';
  const style = getComputedStyle(root);
  const pick = (name: string, fallback: string) =>
    style.getPropertyValue(name).trim() || fallback;
  return {
    scheme,
    bg: pick('--bg', scheme === 'light' ? '#ffffff' : '#0e1621'),
    text: pick('--text', scheme === 'light' ? '#222222' : '#f5f5f5'),
    hint: pick('--hint', '#8b9bb0'),
    secondary: pick('--secondary', scheme === 'light' ? '#f4f4f5' : '#17212b'),
    button: pick('--button', '#3390ec'),
    buttonText: pick('--button-text', '#ffffff'),
  };
};

/** Переносит цвета Telegram в CSS-переменные. */
const applyTheme = (scheme: string, params: Record<string, string>): void => {
  const root = document.documentElement;
  root.dataset.theme = scheme === 'light' ? 'light' : 'dark';
  const map: Record<string, string> = {
    bg_color: '--bg',
    text_color: '--text',
    hint_color: '--hint',
    secondary_bg_color: '--secondary',
    header_bg_color: '--header-bg',
    button_color: '--button',
    button_text_color: '--button-text',
  };
  for (const [key, variable] of Object.entries(map)) {
    if (params[key]) {
      root.style.setProperty(variable, params[key]);
    }
  }
};
