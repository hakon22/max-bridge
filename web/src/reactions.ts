import type { MessageReactionsInterface, ReactionChipInterface } from '@/types';

/** Пустые реакции для новых сообщений. */
export const emptyReactions = (): MessageReactionsInterface => ({
  chips: [],
  mine: null,
});

/**
 * Следующее состояние после выбора emoji. Тот же emoji снимает реакцию.
 *
 * @param current - Текущие счётчики.
 * @param emoji - Выбранная реакция.
 * @returns Оптимистичное состояние.
 */
export const optimisticPick = (
  current: MessageReactionsInterface,
  emoji: string,
): MessageReactionsInterface => {
  if (current.mine === emoji) {
    return removeChip(current, emoji);
  }
  let next = current.mine ? removeChip(current, current.mine) : current;
  next = addChip(next, emoji);
  return { ...next, mine: emoji };
};

/**
 * Добавляет или увеличивает счётчик одной реакции.
 *
 * @param current - Текущие счётчики.
 * @param emoji - Реакция.
 * @returns Копия с новым счётчиком.
 */
const addChip = (
  current: MessageReactionsInterface,
  emoji: string,
): MessageReactionsInterface => {
  const chips = current.chips.map(chip => ({ ...chip }));
  const found = chips.find(chip => chip.emoji === emoji);
  if (found) {
    found.count += 1;
    return { chips, mine: current.mine };
  }
  chips.push({ emoji, count: 1 });
  return { chips, mine: current.mine };
};

/**
 * Убирает одну свою реакцию из счётчиков.
 *
 * @param current - Текущие счётчики.
 * @param emoji - Снимаемая реакция.
 * @returns Копия без нулевых счётчиков.
 */
const removeChip = (
  current: MessageReactionsInterface,
  emoji: string,
): MessageReactionsInterface => {
  const chips: ReactionChipInterface[] = [];
  for (const chip of current.chips) {
    if (chip.emoji !== emoji) {
      chips.push(chip);
      continue;
    }
    if (chip.count > 1) {
      chips.push({ emoji: chip.emoji, count: chip.count - 1 });
    }
  }
  const mine = current.mine === emoji ? null : current.mine;
  return { chips, mine };
};