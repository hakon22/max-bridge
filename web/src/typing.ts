/** Сколько держать набор без нового события, миллисекунды. */
export const TYPING_HOLD_MS = 5500;

/** Кто сейчас печатает в одном чате. */
export interface TypingPeerInterface {
  userId: string;
  name: string | null;
  until: number;
}

/**
 * Оставляет только тех, чей набор ещё не истёк.
 *
 * @param peers - Запомненные события.
 * @param nowMs - Текущее время.
 * @returns Живые записи.
 */
export const activeTypers = (
  peers: TypingPeerInterface[] | undefined,
  nowMs: number,
): TypingPeerInterface[] => {
  if (peers === undefined) {
    return [];
  }
  return peers.filter(peer => peer.until > nowMs);
};

/**
 * Подпись шапки, пока кто-то печатает.
 *
 * В диалоге без имени. В группе — один, двое или несколько человек.
 *
 * @param peers - Кто ещё печатает.
 * @param dialog - Личный чат.
 * @returns Строка с многоточием или null.
 */
export const typingHeaderLabel = (
  peers: TypingPeerInterface[],
  dialog: boolean,
): string | null => {
  if (peers.length === 0) {
    return null;
  }
  if (dialog) {
    return 'печатает…';
  }
  if (peers.length === 1) {
    const name = peers[0]?.name?.trim() || 'Кто-то';
    return `${name} печатает…`;
  }
  if (peers.length === 2) {
    const first = peers[0]?.name?.trim() || 'Кто-то';
    const second = peers[1]?.name?.trim() || 'кто-то';
    return `${first} и ${second} печатают…`;
  }
  return 'Несколько человек печатают…';
};

/**
 * Кладёт или продлевает набор одного человека.
 *
 * @param peers - Текущий список чата.
 * @param userId - Кто печатает.
 * @param name - Имя или null.
 * @param nowMs - Текущее время.
 * @returns Новый список.
 */
export const rememberTyper = (
  peers: TypingPeerInterface[] | undefined,
  userId: string,
  name: string | null,
  nowMs: number,
): TypingPeerInterface[] => {
  const next = (peers ?? []).filter(peer => peer.userId !== userId && peer.until > nowMs);
  next.push({
    userId,
    name,
    until: nowMs + TYPING_HOLD_MS,
  });
  return next;
};

/**
 * Снимает набор человека, когда пришло его сообщение.
 *
 * @param peers - Текущий список чата.
 * @param userId - Автор сообщения.
 * @returns Новый список или undefined, если никого не осталось.
 */
export const dropTyper = (
  peers: TypingPeerInterface[] | undefined,
  userId: string | null,
): TypingPeerInterface[] | undefined => {
  if (peers === undefined || userId === null || userId === undefined) {
    return peers;
  }
  const next = peers.filter(peer => peer.userId !== userId);
  if (next.length === 0) {
    return undefined;
  }
  return next;
};
