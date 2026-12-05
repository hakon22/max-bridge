import { useEffect, useRef } from 'react';

/**
 * Держит ленту у низа и не прыгает, когда сверху подклеивается история.
 * onLoadOlder возвращает true, только если запрос старых сообщений реально ушёл.
 */
export const useThreadScroll = (
  count: number,
  loading: boolean,
  onLoadOlder: () => boolean,
) => {
  const box = useRef<HTMLDivElement>(null);
  const body = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  const height = useRef(0);
  const pendingOlder = useRef(false);
  const adjusting = useRef(false);
  const pinFrame = useRef(0);
  const lastHeight = useRef(0);
  const askOlder = useRef(onLoadOlder);
  askOlder.current = onLoadOlder;

  /** Ставит ленту в самый низ и не считает это жестом пользователя. */
  const pin = (node: HTMLDivElement): void => {
    const bottom = Math.max(0, node.scrollHeight - node.clientHeight);
    if (Math.abs(node.scrollTop - bottom) < 1) {
      return;
    }
    adjusting.current = true;
    node.scrollTop = bottom;
    cancelAnimationFrame(pinFrame.current);
    pinFrame.current = requestAnimationFrame(() => {
      adjusting.current = false;
    });
  };

  useEffect(() => {
    const node = box.current;
    if (!node) {
      return;
    }
    if (pendingOlder.current && !loading) {
      node.scrollTop += node.scrollHeight - height.current;
      pendingOlder.current = false;
    } else if (stick.current) {
      pin(node);
    }
    if (
      node.scrollHeight <= node.clientHeight + 8 &&
      !pendingOlder.current &&
      !loading
    ) {
      height.current = node.scrollHeight;
      if (askOlder.current()) {
        pendingOlder.current = true;
      }
    }
  }, [count, loading]);

  useEffect(() => {
    const node = box.current;
    const inner = body.current;
    if (!node || !inner || typeof ResizeObserver === 'undefined') {
      return;
    }
    const observer = new ResizeObserver(() => {
      if (stick.current && !pendingOlder.current) {
        pin(node);
      }
    });
    observer.observe(inner);
    observer.observe(node);
    if (stick.current) {
      pin(node);
    }
    return () => observer.disconnect();
  }, []);

  useEffect(() => () => cancelAnimationFrame(pinFrame.current), []);

  /** Запоминает, сидим ли мы у низа, и просит старые сообщения у верхней кромки. */
  const onScroll = (): void => {
    const node = box.current;
    if (!node) {
      return;
    }
    if (adjusting.current) {
      return;
    }
    const grew = node.scrollHeight > lastHeight.current + 2;
    lastHeight.current = node.scrollHeight;
    const distance = node.scrollHeight - node.scrollTop - node.clientHeight;
    if (stick.current && grew) {
      pin(node);
      return;
    }
    stick.current = distance < 80;
    if (node.scrollTop < 64) {
      requestOlder(node);
    }
  };

  /** Прыгает вниз и снова прилипает к новым сообщениям. */
  const jumpDown = (): void => {
    const node = box.current;
    if (!node) {
      return;
    }
    stick.current = true;
    pin(node);
  };

  const requestOlder = (node: HTMLDivElement): void => {
    if (pendingOlder.current || loading) {
      return;
    }
    height.current = node.scrollHeight;
    if (askOlder.current()) {
      pendingOlder.current = true;
    }
  };

  return { box, body, stick, onScroll, jumpDown };
};
