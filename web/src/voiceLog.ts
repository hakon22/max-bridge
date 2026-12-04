const storageKey = 'mb-voice-gesture';

/**
 * Пишет шаг жеста в консоль и в sessionStorage.
 * Если страница умрёт до очистки, следующий запуск увидит незакрытый жест.
 *
 * @param step - down, move, cancel, lock, up или boot.
 */
export const logGesture = (step: string): void => {
  const line = `${Date.now()} ${step}`;
  console.info('[voice]', line);
  try {
    const rows = readRows();
    rows.push(line);
    sessionStorage.setItem(storageKey, JSON.stringify(rows.slice(-12)));
  } catch {
    return;
  }
  if (step === 'up' || step === 'cancel' || step === 'lock') {
    const stamp = line;
    window.setTimeout(() => {
      try {
        const rows = readRows();
        if (rows[rows.length - 1] !== stamp) {
          return;
        }
        sessionStorage.removeItem(storageKey);
      } catch {
        return;
      }
    }, 1500);
  }
};

/**
 * Забирает следы жеста, который не дожил до конца этой страницы.
 *
 * @returns Строки журнала. Пусто, если перезапуска не было.
 */
export const interruptedGesture = (): string[] => {
  let rows: string[] = [];
  try {
    rows = readRows();
    sessionStorage.removeItem(storageKey);
  } catch {
    return [];
  }
  if (rows.length === 0) {
    return [];
  }
  console.warn('[voice] страница открылась посреди жеста', rows);
  return rows;
};

/**
 * Читает журнал. Битый JSON считается пустым.
 *
 * @returns Последние шаги.
 */
const readRows = (): string[] => {
  const raw = sessionStorage.getItem(storageKey);
  if (!raw) {
    return [];
  }
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) {
      return [];
    }
    return parsed.filter((item): item is string => typeof item === 'string');
  } catch {
    return [];
  }
};
