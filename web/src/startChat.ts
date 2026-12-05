/**
 * Достаёт id чата из startapp=chat_<id>.
 * id остаётся строкой: число больше 2^53 в JS округляется.
 *
 * @param raw - start_param Telegram или пусто.
 * @returns Десятичный id или null.
 */
export const chatIdFromStartParam = (raw: string | null | undefined): string | null => {
  if (!raw) {
    return null;
  }
  const match = /^chat_(\d+)$/.exec(raw.trim());
  if (!match) {
    return null;
  }
  return match[1];
};
