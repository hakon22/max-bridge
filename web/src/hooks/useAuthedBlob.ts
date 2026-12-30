import { useEffect, useRef, useState, type RefCallback } from 'react';

import { ApiError, fetchAuthedBlob, releaseBlobUrl } from '@/api';
import { useInView } from '@/hooks/useInView';

const missKey = 'mb-media-miss';

/**
 * Адрес для картинки или звука, только пока узел на экране.
 * Браузер качает файл сам и может выбросить его из памяти, когда src пропадает.
 * data: используется как есть. Ответ 404 запоминается и больше не запрашивается.
 *
 * @param path - Адрес файла или null.
 * @returns ref, адрес для src и обработчик ошибки.
 */
export const useVisibleMedia = (
  path: string | null,
): {
  ref: RefCallback<HTMLElement>;
  src: string | null;
  failed: () => void;
  broken: boolean;
} => {
  const { ref, visible } = useInView<HTMLElement>();
  const [broken, setBroken] = useState(false);
  const [blobSrc, setBlobSrc] = useState<string | null>(null);
  const blobRef = useRef<string | null>(null);

  useEffect(() => {
    setBroken(false);
    setBlobSrc(null);
    return () => {
      if (blobRef.current) {
        releaseBlobUrl(blobRef.current);
        blobRef.current = null;
      }
    };
  }, [path]);

  useEffect(() => {
    if (visible || !blobRef.current) {
      return;
    }
    releaseBlobUrl(blobRef.current);
    blobRef.current = null;
    setBlobSrc(null);
  }, [visible]);

  const missed = path !== null && mediaMissed(path);
  const direct = path && visible && !broken && !missed ? path : null;
  const src = visible && blobSrc ? blobSrc : direct;
  const failed = (): void => {
    if (!path || blobRef.current) {
      setBroken(true);
      return;
    }
    if (!path.startsWith('/api/')) {
      setBroken(true);
      return;
    }
    fetchAuthedBlob(path)
      .then(url => {
        if (blobRef.current) {
          releaseBlobUrl(blobRef.current);
        }
        blobRef.current = url;
        setBlobSrc(url);
      })
      .catch((error: unknown) => {
        if (error instanceof ApiError && error.status === 404) {
          rememberMediaMiss(path);
        }
        setBroken(true);
      });
  };
  const brokenNow = Boolean(path && (broken || missed));
  return { ref, src, failed, broken: brokenNow };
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
