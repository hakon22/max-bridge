import { watchPageLife } from '@/clientLog';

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
  enableClosingConfirmation?: () => void;
  disableClosingConfirmation?: () => void;
  setHeaderColor?: (color: string) => void;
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
  MainButton: {
    text: string;
    isVisible: boolean;
    isActive: boolean;
    show: () => void;
    hide: () => void;
    enable: () => void;
    disable: () => void;
    setText: (text: string) => void;
    onClick: (handler: () => void) => void;
    offClick: (handler: () => void) => void;
    showProgress: (leaveActive?: boolean) => void;
    hideProgress: () => void;
  };
}

declare global {
  interface Window {
    Telegram?: { WebApp?: TelegramWebAppInterface; };
  }
}

/** start_param из Telegram: initDataUnsafe, строка initData или query. */
export function readStartParam(): string {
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
}

/** Возвращает WebApp, если страница открыта внутри Telegram. */
export function telegramApp(): TelegramWebAppInterface | null {
  return window.Telegram?.WebApp ?? null;
}

let chromeBound = false;
let swipeHoldLogged = false;

/**
 * Разворачивает Mini App на весь экран и красит страницу в тему.
 * Возвращает initData, если он есть.
 */
export function bootTelegram(): string {
  const app = telegramApp();
  if (!app) {
    return '';
  }
  watchPageLife();
  if (!chromeBound) {
    chromeBound = true;
    settleHistory();
    holdVerticalSwipes();
    app.ready();
    watchChrome(app);
    openFullscreen(app);
  }
  holdVerticalSwipes();
  applyTheme(app.colorScheme, app.themeParams);
  paintHeader(app);
  applySafeAreas(app);
  return app.initData || '';
}

/**
 * Отключает вертикальный свайп, которым окно закрывается.
 * До Bot API 7.7 вызов ничего не делает. После полного экрана его нужно повторить:
 * переход сбрасывает жест, и следующий свайп снова закрывает страницу.
 */
export function holdVerticalSwipes(): void {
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
}

/** Не добавляет записей истории: жест с края не должен уводить со страницы. */
function settleHistory(): void {
  try {
    history.replaceState(history.state, '', location.href);
  } catch {
    return;
  }
}

/**
 * Просит подтверждение, пока идёт запись, чтобы жест не закрыл страницу.
 *
 * @param enabled - true на время записи.
 */
export function setClosingConfirmation(enabled: boolean): void {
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
}

/**
 * Полный экран с Bot API 8.0. На старом клиенте страница просто раскрывается.
 *
 * @param app - Объект WebApp.
 */
function openFullscreen(app: TelegramWebAppInterface): void {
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
}

/**
 * Следит за полным экраном и отступами. Подписка одна на процесс.
 *
 * @param app - Объект WebApp.
 */
function watchChrome(app: TelegramWebAppInterface): void {
  const refresh = () => {
    applySafeAreas(app);
    paintHeader(app);
    holdVerticalSwipes();
  };
  app.onEvent?.('fullscreenChanged', refresh);
  app.onEvent?.('fullscreenFailed', refresh);
  app.onEvent?.('safeAreaChanged', refresh);
  app.onEvent?.('contentSafeAreaChanged', refresh);
}

/**
 * Красит шапку, чтобы кнопки поверх полного экрана остались контрастными.
 *
 * @param app - Объект WebApp.
 */
function paintHeader(app: TelegramWebAppInterface): void {
  const color = app.themeParams.bg_color;
  if (!color || !app.setHeaderColor) {
    return;
  }
  try {
    app.setHeaderColor(color);
  } catch {
    return;
  }
}

const insetSides = ['top', 'bottom', 'left', 'right'] as const;

/**
 * Пишет отступы в --tg-safe-area-inset-* и --tg-content-safe-area-inset-*.
 *
 * @param app - Объект WebApp.
 */
function applySafeAreas(app: TelegramWebAppInterface): void {
  writeInsets('safe-area-inset', app.safeAreaInset);
  writeInsets('content-safe-area-inset', app.contentSafeAreaInset);
}

/**
 * Кладёт четыре стороны в CSS-переменные.
 *
 * @param name - Середина имени переменной.
 * @param inset - Значения из WebApp или пусто.
 */
function writeInsets(name: string, inset: InsetsInterface | undefined): void {
  const root = document.documentElement;
  for (const side of insetSides) {
    const value = inset?.[side];
    const pixels = typeof value === 'number' ? value : 0;
    root.style.setProperty(`--tg-${name}-${side}`, `${pixels}px`);
  }
}

/** Короткий тактильный отклик. Вне Telegram ничего не делает. */
export function haptic(
  kind: 'light' | 'medium' | 'success' | 'selection' | 'error',
): void {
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
}

/** Есть ли у WebApp системная MainButton. */
export function mainButtonAvailable(): boolean {
  return Boolean(telegramApp()?.MainButton);
}

/** Есть ли у WebApp системная кнопка «назад» в шапке. */
export const backButtonAvailable = (): boolean => {
  return Boolean(telegramApp()?.BackButton);
};

/**
 * Показывает главную кнопку Telegram и вешает обработчик.
 * Возвращает функцию, которая кнопку прячет.
 */
export function bindMainButton(
  text: string,
  handler: (() => void) | null,
  enabled: boolean,
  loading = false,
): () => void {
  const button = telegramApp()?.MainButton;
  if (!button) {
    return () => undefined;
  }
  if (!handler || !text) {
    button.hide();
    button.hideProgress();
    return () => {
      button.hide();
      button.hideProgress();
    };
  }
  button.setText(text);
  button.onClick(handler);
  if (loading) {
    button.showProgress(true);
  } else {
    button.hideProgress();
    if (enabled) {
      button.enable();
    } else {
      button.disable();
    }
  }
  button.show();
  return () => {
    button.offClick(handler);
    button.hide();
    button.hideProgress();
  };
}

/**
 * Показывает системную кнопку «назад» и вызывает handler.
 * Возвращает функцию, которая кнопку прячет.
 */
export function bindBack(handler: (() => void) | null): () => void {
  const button = telegramApp()?.BackButton;
  if (!button || !handler) {
    return () => undefined;
  }
  button.onClick(handler);
  button.show();
  return () => {
    button.offClick(handler);
    button.hide();
  };
}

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
export function readTheme(): TelegramColorsInterface {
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
}

/** Переносит цвета Telegram в CSS-переменные. */
function applyTheme(scheme: string, params: Record<string, string>): void {
  const root = document.documentElement;
  root.dataset.theme = scheme === 'light' ? 'light' : 'dark';
  const map: Record<string, string> = {
    bg_color: '--bg',
    text_color: '--text',
    hint_color: '--hint',
    secondary_bg_color: '--secondary',
    button_color: '--button',
    button_text_color: '--button-text',
  };
  for (const [key, variable] of Object.entries(map)) {
    if (params[key]) {
      root.style.setProperty(variable, params[key]);
    }
  }
}
