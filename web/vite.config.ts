import path from 'node:path';
import { fileURLToPath } from 'node:url';

import react from '@vitejs/plugin-react';
import { defineConfig, loadEnv } from 'vite';

const root = path.dirname(fileURLToPath(import.meta.url));

/**
 * Хосты, которым Vite разрешает открыть dev-сервер.
 * Список берётся из окружения, в репозиторий туннель не пишется.
 */
function allowedHosts(): string[] {
  const webEnv = loadEnv('development', process.cwd(), '');
  const rootEnv = loadEnv('development', '..', '');
  const env = { ...rootEnv, ...webEnv };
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
}

export default defineConfig({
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
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:3020',
        ws: true,
      },
    },
    allowedHosts: allowedHosts(),
  },
});
