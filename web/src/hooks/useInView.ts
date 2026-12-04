import { useCallback, useEffect, useRef, useState, type RefCallback } from 'react';

const margin = 200;

/**
 * Элемент близко к экрану, включая небольшой запас за краем.
 *
 * @param node - Узел, который остаётся в ленте.
 * @returns true, если его уже пора грузить.
 */
const nearScreen = (node: Element): boolean => {
  const box = node.getBoundingClientRect();
  if (box.width + box.height === 0) {
    return false;
  }
  const height = window.innerHeight || 0;
  const width = window.innerWidth || 0;
  return (
    box.bottom >= -margin &&
    box.top <= height + margin &&
    box.right >= -margin &&
    box.left <= width + margin
  );
};

/**
 * Сообщает, виден ли узел. Пока нет — медиа не держим в памяти.
 *
 * @returns ref и флаг видимости.
 */
export const useInView = <T extends Element>(): {
  ref: RefCallback<T>;
  visible: boolean;
} => {
  const [visible, setVisible] = useState(false);
  const observer = useRef<IntersectionObserver | null>(null);

  const ref = useCallback((node: T | null) => {
    observer.current?.disconnect();
    observer.current = null;
    if (!node) {
      setVisible(false);
      return;
    }
    setVisible(nearScreen(node));
    const next = new IntersectionObserver(entries => {
      const entry = entries[entries.length - 1];
      if (entry) {
        setVisible(entry.isIntersecting);
      }
    }, { rootMargin: `${margin}px` });
    next.observe(node);
    observer.current = next;
  }, []);

  useEffect(() => () => observer.current?.disconnect(), []);

  return { ref, visible };
};
