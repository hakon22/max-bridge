/** Кусок Telegram WebApp, который нам нужен. Остальное не трогаем. */
interface TelegramWebAppInterface {
  initData: string;
  colorScheme: 'light' | 'dark';
  themeParams: Record<string, string>;
  ready: () => void;
  expand: () => void;
  disableVerticalSwipes?: () => void;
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
}

declare global {
  interface Window {
    Telegram?: { WebApp?: TelegramWebAppInterface; };
  }
}

/** Возвращает WebApp, если страница открыта внутри Telegram. */
export function telegramApp(): TelegramWebAppInterface | null {
  return window.Telegram?.WebApp ?? null;
}

/**
 * Разворачивает Mini App и красит страницу в тему Telegram.
 * Возвращает initData, если он есть.
 */
export function bootTelegram(): string {
  const app = telegramApp();
  if (!app) {
    return '';
  }
  app.ready();
  app.expand();
  app.disableVerticalSwipes?.();
  applyTheme(app.colorScheme, app.themeParams);
  return app.initData || '';
}

/** Короткий тактильный отклик. Вне Telegram ничего не делает. */
export function haptic(
  kind: 'light' | 'medium' | 'success' | 'selection',
): void {
  const feedback = telegramApp()?.HapticFeedback;
  if (!feedback) {
    return;
  }
  if (kind === 'selection') {
    feedback.selectionChanged();
  } else if (kind === 'success') {
    feedback.notificationOccurred('success');
  } else {
    feedback.impactOccurred(kind);
  }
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
