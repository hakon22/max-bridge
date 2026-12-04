import {useEffect, useRef} from "react";

/**
 * Держит ленту у низа и не прыгает, когда сверху подклеивается история.
 * onLoadOlder возвращает true, только если запрос старых сообщений реально ушёл.
 */
export function useThreadScroll(count: number, loading: boolean, onLoadOlder: () => boolean) {
  const box = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  const height = useRef(0);
  const pendingOlder = useRef(false);
  const askOlder = useRef(onLoadOlder);
  askOlder.current = onLoadOlder;

  useEffect(() => {
    const node = box.current;
    if (!node) return;
    if (pendingOlder.current && !loading) {
      node.scrollTop += node.scrollHeight - height.current;
      pendingOlder.current = false;
    } else if (stick.current) {
      node.scrollTop = node.scrollHeight;
    }
    if (node.scrollHeight <= node.clientHeight + 8) requestOlder(node);
  }, [count, loading]);

  /** Запоминает, сидим ли мы у низа, и просит старые сообщения у верхней кромки. */
  function onScroll(): void {
    const node = box.current;
    if (!node) return;
    stick.current = node.scrollHeight - node.scrollTop - node.clientHeight < 80;
    if (node.scrollTop < 64) requestOlder(node);
  }

  /** Прыгает вниз и снова прилипает к новым сообщениям. */
  function jumpDown(): void {
    const node = box.current;
    if (!node) return;
    stick.current = true;
    node.scrollTo({top: node.scrollHeight, behavior: "smooth"});
  }

  function requestOlder(node: HTMLDivElement): void {
    if (pendingOlder.current || loading) return;
    height.current = node.scrollHeight;
    if (askOlder.current()) pendingOlder.current = true;
  }

  return {box, stick, onScroll, jumpDown};
}