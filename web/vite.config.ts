import path from 'node:path';
import { fileURLToPath } from 'node:url';

import react from '@vitejs/plugin-react';
import { defineConfig, loadEnv } from 'vite';

const root = path.dirname(fileURLToPath(import.meta.url));

/**
 * Склеивает корневой .env и web/.env. Режим нужен, чтобы preview видел те же переменные.
 *
 * @param mode - development у dev-сервера, production у preview.
 * @returns Переменные окружения.
 */
const readEnv = (mode: string): Record<string, string> => {
  const webEnv = loadEnv(mode, process.cwd(), '');
  const rootEnv = loadEnv(mode, '..', '');
  return { ...rootEnv, ...webEnv };
};

/**
 * Хосты, которым Vite разрешает открыть dev-сервер и preview.
 * Список берётся из окружения, в репозиторий туннель не пишется.
 *
 * @param env - Уже прочитанные переменные.
 * @returns Имена хостов.
 */
const allowedHosts = (env: Record<string, string>): string[] => {
  const hosts = new Set<string>(['localhost', '127.0.0.1']);
  for (const raw of (env.VITE_ALLOWED_HOSTS || '').split(',')) {
    const host = raw.trim();
    if (host) {
      hosts.add(host);
    }
  }
  for (const key of [
    'VITE_MINIAPP_URL',
    'MINIAPP_URL',
    'TELEGRAM_WEB_APP_URL',
  ]) {
    const value = env[key];
    if (!value) {
      continue;
    }
    try {
      hosts.add(new URL(value).host);
    } catch {
      continue;
    }
  }
  return [...hosts];
};

/** Настройки сокета обновлений. undefined оставляет поведение Vite. */
interface HmrChoiceInterface {
  host?: string;
  protocol?: 'ws' | 'wss';
  clientPort?: number;
}

/**
 * Сокет обновлений за туннелем.
 * Без настройки клиент стучится на публичный хост и порт 3021, соединение падает,
 * и страница перезагружается целиком.
 *
 * @param env - Уже прочитанные переменные.
 * @returns false, объект настроек или undefined, если оставить поведение Vite.
 */
const hmrOption = (
  env: Record<string, string>,
): false | HmrChoiceInterface | undefined => {
  const flag = (env.VITE_HMR || '').trim().toLowerCase();
  if (flag === 'false' || flag === '0' || flag === 'off') {
    return false;
  }
  const host = publicHost(env.VITE_HMR_HOST || '');
  const protocol = (env.VITE_HMR_PROTOCOL || '').trim().toLowerCase();
  const clientPort = portNumber(env.VITE_HMR_CLIENT_PORT || '');
  if (!host && protocol !== 'ws' && protocol !== 'wss' && clientPort === null) {
    return undefined;
  }
  return {
    ...(host ? { host } : {}),
    ...(protocol === 'ws' || protocol === 'wss' ? { protocol } : {}),
    ...(clientPort === null ? {} : { clientPort }),
  };
};

/**
 * Имя хоста без схемы и порта.
 *
 * @param raw - Хост или URL из окружения.
 * @returns Имя или пустая строка.
 */
const publicHost = (raw: string): string => {
  const value = raw.trim();
  if (!value) {
    return '';
  }
  try {
    return new URL(value.includes('://') ? value : `https://${value}`).hostname;
  } catch {
    return '';
  }
};

/**
 * Порт клиента сокета. Мусор не подставляется.
 *
 * @param raw - Строка из окружения.
 * @returns Порт или null.
 */
const portNumber = (raw: string): number | null => {
  const value = Number(raw.trim());
  if (!Number.isInteger(value) || value < 1 || value > 65535) {
    return null;
  }
  return value;
};

const apiProxy = {
  '/api': {
    target: 'http://127.0.0.1:3020',
    ws: true,
  },
};

export default defineConfig(({ mode }) => {
  const env = readEnv(mode);
  const hosts = allowedHosts(env);
  const hmr = hmrOption(env);
  return {
    build: {
      chunkSizeWarningLimit: 1600,
    },
    plugins: [react()],
    resolve: {
      alias: {
        '@': path.resolve(root, 'src'),
      },
    },
    server: {
      host: '0.0.0.0',
      port: 3021,
      strictPort: true,
      proxy: apiProxy,
      allowedHosts: hosts,
      ...(hmr === undefined ? {} : { hmr }),
    },
    preview: {
      host: '0.0.0.0',
      port: 3021,
      strictPort: true,
      proxy: apiProxy,
      allowedHosts: hosts,
    },
  };
});
