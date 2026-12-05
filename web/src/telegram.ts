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
  version?: string;
  platform?: string;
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
  SecondaryButton: {
    isVisible: boolean;
    show: () => void;
    hide: () => void;
    setParams?: (params: { is_visible?: boolean; text?: string; }) => void;
    onClick: (handler: () => void) => void;
    offClick: (handler: () => void) => void;
  };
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
 * Прячет вторичную кнопку Telegram и красит нижнюю панель в фон приложения.
 * Иначе iOS рисует тёмную «пилюлю» над MainButton (SecondaryButton / bottom bar).
 *
 * @param app - Объект WebApp.
 */
const paintBottomChrome = (app: TelegramWebAppInterface): void => {
  hideSecondaryButton();
  const color = app.themeParams.bg_color;
  if (!color) {
    return;
  }
  if (!app.setBottomBarColor) {
    return;
  }
  if (app.isVersionAtLeast && !app.isVersionAtLeast('7.10')) {
    return;
  }
  try {
    app.setBottomBarColor(color);
  } catch {
    return;
  }
};

/**
 * Скрывает SecondaryButton Mini App. Мы используем только MainButton.
 */
export const hideSecondaryButton = (): void => {
  const secondary = telegramApp()?.SecondaryButton;
  if (!secondary) {
    return;
  }
  try {
    secondary.setParams?.({ is_visible: false, text: '' });
    secondary.hide();
  } catch {
    return;
  }
};

/**
 * Синхронизирует нижний системный хром Telegram с темой приложения.
 * Вызывать при смене экрана входа и при показе MainButton.
 */
export const syncTelegramBottomChrome = (): void => {
  const app = telegramApp();
  if (!app) {
    return;
  }
  paintBottomChrome(app);
};

/**
 * Подгоняет высоту приложения под видимую область WebView.
 * Берёт viewportHeight из Telegram и учитывает visualViewport при клавиатуре.
 *
 * @param write - Записывает высоту в пикселях.
 * @returns Отписка от слушателей.
 */
export const bindViewportHeight = (write: (height: number) => void): (() => void) => {
  const app = telegramApp();
  const fit = (): void => {
    const fromTelegram = app?.viewportHeight;
    const fromView = window.visualViewport?.height ?? window.innerHeight;
    let height = fromView;
    if (typeof fromTelegram === 'number' && fromTelegram > 0) {
      height = Math.min(fromTelegram, fromView);
    }
    write(height);
  };
  fit();
  window.visualViewport?.addEventListener('resize', fit);
  window.visualViewport?.addEventListener('scroll', fit);
  app?.onEvent?.('viewportChanged', fit);
  return () => {
    window.visualViewport?.removeEventListener('resize', fit);
    window.visualViewport?.removeEventListener('scroll', fit);
    app?.offEvent?.('viewportChanged', fit);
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
 * Показывает главную кнопку Telegram и вешает обработчик.
 * Возвращает функцию, которая кнопку прячет.
 */
export const bindMainButton = (
  text: string,
  handler: (() => void) | null,
  enabled: boolean,
  loading = false,
): () => void => {
  const button = telegramApp()?.MainButton;
  if (!button) {
    return () => undefined;
  }
  hideSecondaryButton();
  if (!handler || !text) {
    button.hide();
    button.hideProgress();
    syncTelegramBottomChrome();
    return () => {
      button.hide();
      button.hideProgress();
      hideSecondaryButton();
      syncTelegramBottomChrome();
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
  syncTelegramBottomChrome();
  return () => {
    button.offClick(handler);
    button.hide();
    button.hideProgress();
    hideSecondaryButton();
    syncTelegramBottomChrome();
  };
};

/**
 * Показывает системную кнопку «назад» и вызывает handler.
 * Возвращает функцию, которая кнопку прячет.
 */
export const bindBack = (handler: (() => void) | null): () => void => {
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
