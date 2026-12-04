import {useEffect, useState} from "react";

import {fetchAuthedBlob} from "../api";

/**
 * Грузит картинку или ролик с подписью и отдаёт blob URL.
 * data: и blob: используются как есть — так живёт предпросмотр.
 */
export function useAuthedBlob(path: string | null): string | null {
  const [src, setSrc] = useState<string | null>(null);
  useEffect(() => {
    if (!path) {
      setSrc(null);
      return;
    }
    if (path.startsWith("data:") || path.startsWith("blob:")) {
      setSrc(path);
      return;
    }
    let cancelled = false;
    let objectUrl = "";
    fetchAuthedBlob(path)
      .then((url) => {
        if (cancelled) {
          if (url.startsWith("blob:")) URL.revokeObjectURL(url);
          return;
        }
        objectUrl = url;
        setSrc(url);
      })
      .catch(() => {
        if (!cancelled) setSrc(null);
      });
    return () => {
      cancelled = true;
      if (objectUrl.startsWith("blob:")) URL.revokeObjectURL(objectUrl);
    };
  }, [path]);
  return src;
}
