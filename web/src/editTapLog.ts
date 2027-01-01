/** Пауза, за которую одно касание успевает дописать отказ, в миллисекундах. */
export const EDIT_TAP_LOG_DELAY_MS = 400;

/** Сколько строк одного касания уходит в один запрос. */
export const EDIT_TAP_LINE_LIMIT = 24;

/** Отложенный вызов и его отмена. */
export interface EditTapClockInterface {
  schedule: (run: () => void, delayMs: number) => number;
  cancel: (id: number) => void;
}

/** Накопитель журнала одного касания галочки или отмены. */
export interface EditTapLogInterface {
  begin: () => void;
  note: (line: string) => void;
  fail: () => void;
  succeed: () => void;
}

/**
 * Собирает строки касания и шлёт их одним вызовом только после отказа.
 *
 * Успешное сохранение или отмена журнал не отправляет.
 * Повторный отказ того же касания сдвигает отправку, чтобы строки ушли вместе.
 *
 * @param send - Один запрос со всеми строками касания.
 * @param clock - Таймер отложенной отправки.
 * @returns Накопитель для обработчиков касания.
 */
export const createEditTapLog = (
  send: (lines: string[]) => void,
  clock: EditTapClockInterface,
): EditTapLogInterface => {
  let lines: string[] = [];
  let open = false;
  let timer = 0;

  const flush = (): void => {
    timer = 0;
    if (lines.length === 0) {
      return;
    }
    const batch = lines.slice(0, EDIT_TAP_LINE_LIMIT);
    lines = [];
    send(batch);
  };

  const arm = (): void => {
    if (timer !== 0) {
      clock.cancel(timer);
    }
    timer = clock.schedule(flush, EDIT_TAP_LOG_DELAY_MS);
  };

  return {
    begin: () => {
      if (open) {
        return;
      }
      if (timer !== 0) {
        clock.cancel(timer);
        flush();
      }
      lines = [];
      open = true;
    },
    note: (line: string) => {
      const text = `[EditTap] ${line}`.replace(/\s+/g, ' ').trim().slice(0, 180);
      if (text === '[EditTap]') {
        return;
      }
      lines = [...lines, text].slice(-EDIT_TAP_LINE_LIMIT);
    },
    fail: () => {
      open = false;
      if (lines.length === 0) {
        return;
      }
      arm();
    },
    succeed: () => {
      open = false;
      if (timer !== 0) {
        clock.cancel(timer);
        timer = 0;
      }
      lines = [];
    },
  };
};
