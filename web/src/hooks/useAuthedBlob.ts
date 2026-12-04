import { useEffect, useState } from 'react';

import { ApiError, fetchAuthedBlob } from '@/api';

const blobs = new Map<string, string>();
const inflight = new Map<string, Promise<string | null>>();
const missKey = 'mb-media-miss';

/**
 * Грузит картинку или ролик с подписью и отдаёт blob URL.
 * Повторный заход берёт уже скачанный адрес.
 * Ответ 404 запоминается и больше не запрашивается, в том числе после перезагрузки страницы.
 * data: и blob: используются как есть.
 *
 * @param path - Адрес файла или null, если грузить нечего.
 * @returns Адрес для src или null, пока файла нет.
 */
export function useAuthedBlob(path: string | null): string | null {
  const cached = path && !mediaMissed(path) ? (blobs.get(path) ?? null) : null;
  const [src, setSrc] = useState<string | null>(cached);

  useEffect(() => {
    if (!path) {
      setSrc(null);
      return;
    }
    if (path.startsWith('data:') || path.startsWith('blob:')) {
      setSrc(path);
      return;
    }
    if (mediaMissed(path)) {
      setSrc(null);
      return;
    }
    const known = blobs.get(path);
    if (known) {
      setSrc(known);
      return;
    }
    let cancelled = false;
    loadBlob(path).then(url => {
      if (!cancelled) {
        setSrc(url);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [path]);

  return src;
}

/**
 * Один запрос на адрес. 404 пишется в sessionStorage, прочие сбои можно повторить.
 *
 * @param path - Адрес файла.
 * @returns Blob URL или null.
 */
const loadBlob = (path: string): Promise<string | null> => {
  const pending = inflight.get(path);
  if (pending) {
    return pending;
  }
  const request = fetchAuthedBlob(path)
    .then(url => {
      blobs.set(path, url);
      return url;
    })
    .catch((error: unknown) => {
      if (error instanceof ApiError && error.status === 404) {
        rememberMediaMiss(path);
      }
      return null;
    })
    .finally(() => {
      inflight.delete(path);
    });
  inflight.set(path, request);
  return request;
};

/**
 * Этот адрес уже отвечал 404 на этой вкладке.
 *
 * @param path - Адрес файла.
 * @returns true, если повторять запрос не нужно.
 */
export const mediaMissed = (path: string): boolean => {
  try {
    return readMisses().includes(path);
  } catch {
    return false;
  }
};

/**
 * Запоминает отсутствие файла до конца вкладки.
 *
 * @param path - Адрес, который ответил 404.
 */
export const rememberMediaMiss = (path: string): void => {
  try {
    const rows = readMisses();
    if (rows.includes(path)) {
      return;
    }
    rows.push(path);
    sessionStorage.setItem(missKey, JSON.stringify(rows.slice(-80)));
  } catch {
    return;
  }
};

/**
 * Читает список отсутствующих файлов.
 *
 * @returns Адреса.
 */
const readMisses = (): string[] => {
  const raw = sessionStorage.getItem(missKey);
  if (!raw) {
    return [];
  }
  const parsed: unknown = JSON.parse(raw);
  if (!Array.isArray(parsed)) {
    return [];
  }
  return parsed.filter((item): item is string => typeof item === 'string');
};
