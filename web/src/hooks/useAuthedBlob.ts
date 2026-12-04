import { useEffect, useState } from 'react';

import { fetchAuthedBlob } from '@/api';

const blobs = new Map<string, string>();
const broken = new Set<string>();

/**
 * Грузит картинку или ролик с подписью и отдаёт blob URL.
 * Повторный заход в список берёт уже скачанный адрес и не мигает.
 * data: и blob: используются как есть.
 */
export function useAuthedBlob(path: string | null): string | null {
  const cached = path ? (blobs.get(path) ?? null) : null;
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
    const known = blobs.get(path);
    if (known) {
      setSrc(known);
      return;
    }
    if (broken.has(path)) {
      setSrc(null);
      return;
    }
    let cancelled = false;
    fetchAuthedBlob(path)
      .then(url => {
        if (cancelled) {
          return;
        }
        blobs.set(path, url);
        setSrc(url);
      })
      .catch(() => {
        broken.add(path);
        if (!cancelled) {
          setSrc(null);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [path]);

  return src;
}
