import { useEffect } from 'react';

import { currentInitData, socketUrl } from '@/api';

import type { LiveEvent } from '@/types';

/**
 * Держит сокет, пока Mini App открыт.
 * Обрыв поднимает его снова с паузой, которая растёт до 15 секунд.
 */
export const useSocket = (
  enabled: boolean,
  onEvent: (event: LiveEvent) => void,
): void => {
  useEffect(() => {
    if (!enabled) {
      return;
    }
    let socket: WebSocket | null = null;
    let timer = 0;
    let delay = 1000;
    let closed = false;

    const open = () => {
      socket = new WebSocket(socketUrl());
      socket.onopen = () => {
        delay = 1000;
        socket?.send(JSON.stringify({ initData: currentInitData() }));
      };
      socket.onmessage = message => {
        try {
          onEvent(JSON.parse(String(message.data)) as LiveEvent);
        } catch {
          return;
        }
      };
      socket.onclose = () => {
        if (closed) {
          return;
        }
        timer = window.setTimeout(open, delay);
        delay = Math.min(delay * 2, 15_000);
      };
    };
    timer = window.setTimeout(open, 0);
    return () => {
      closed = true;
      window.clearTimeout(timer);
      socket?.close();
    };
  }, [enabled, onEvent]);
};
