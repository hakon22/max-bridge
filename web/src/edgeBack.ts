const EDGE_WIDTH = 32;
const MOVEMENT_SLOP = 8;
const MIN_DISTANCE = 72;
const DIRECTION_RATIO = 1.5;
const EXCLUDED_TARGETS = 'input, textarea, select, [contenteditable]:not([contenteditable="false"]), video, audio, .mic';

/**
 * Проверяет, началось ли касание в полосе жеста «Назад».
 *
 * @param x - Координата касания относительно видимой области.
 * @returns true внутри левой полосы.
 */
export const isBackEdge = (x: number): boolean => x >= 0 && x < EDGE_WIDTH;

/**
 * Выбирает направление при первом заметном движении пальца.
 *
 * @param dx - Сдвиг по горизонтали от начала касания.
 * @param dy - Сдвиг по вертикали от начала касания.
 * @returns Начался ли свайп назад, другое движение или ещё слишком рано решать.
 */
export const backSwipeDirection = (dx: number, dy: number): 'wait' | 'back' | 'other' => {
  if (Math.max(Math.abs(dx), Math.abs(dy)) < MOVEMENT_SLOP) {
    return 'wait';
  }
  return dx >= MOVEMENT_SLOP && dx >= Math.abs(dy) * DIRECTION_RATIO ? 'back' : 'other';
};

/**
 * Проверяет, что палец остался за порогом свайпа до отпускания.
 *
 * @param dx - Итоговый сдвиг по горизонтали.
 * @param dy - Итоговый сдвиг по вертикали.
 * @returns true для завершённого свайпа вправо.
 */
export const completesBackSwipe = (dx: number, dy: number): boolean =>
  dx >= MIN_DISTANCE && backSwipeDirection(dx, dy) === 'back';

/**
 * Подключает свайп назад одним пальцем. Прокрутка сохраняется, пока направление не выбрано.
 *
 * @param onBack - Действие при завершении жеста.
 * @returns Отписка от событий касания.
 */
export const bindEdgeBack = (onBack: () => void): (() => void) => {
  let start: Touch | null = null;
  let locked = false;
  const controller = new AbortController();
  const options = { capture: true, signal: controller.signal };

  /** Сбрасывает состояние завершённого или отменённого жеста. */
  const reset = (): void => {
    start = null;
    locked = false;
  };

  /**
   * Запоминает одиночное касание от края вне полей ввода и элементов управления медиа.
   *
   * @param event - Начало касания.
   */
  const begin = (event: TouchEvent): void => {
    reset();
    const touch = event.touches[0];
    if (
      !touch || event.touches.length !== 1 || !isBackEdge(touch.clientX) ||
      document.body.classList.contains('voice-hold') ||
      (event.target instanceof Element && event.target.closest(EXCLUDED_TARGETS))
    ) {
      return;
    }
    start = touch;
  };

  /**
   * После уверенного движения вправо отменяет действие браузера для этого касания.
   *
   * @param event - Движение пальца.
   */
  const move = (event: TouchEvent): void => {
    const touch = event.touches[0];
    if (!start || !touch || touch.identifier !== start.identifier) {
      return;
    }
    if (!locked) {
      const direction = backSwipeDirection(touch.clientX - start.clientX, touch.clientY - start.clientY);
      if (direction === 'other') {
        reset();
      }
      locked = direction === 'back';
    }
    if (locked && event.cancelable) {
      event.preventDefault();
    }
  };

  /**
   * Выполняет переход при отпускании и гасит клик по элементу под пальцем.
   *
   * @param event - Окончание касания.
   */
  const finish = (event: TouchEvent): void => {
    const origin = start;
    const wasLocked = locked;
    reset();
    const touch = event.changedTouches[0];
    if (!origin || !wasLocked || !touch || touch.identifier !== origin.identifier) {
      return;
    }
    if (event.cancelable) {
      event.preventDefault();
    }
    if (
      completesBackSwipe(touch.clientX - origin.clientX, touch.clientY - origin.clientY) &&
      !document.body.classList.contains('voice-hold')
    ) {
      onBack();
    }
  };

  document.addEventListener('touchstart', begin, { ...options, passive: true });
  document.addEventListener('touchmove', move, { ...options, passive: false });
  document.addEventListener('touchend', finish, { ...options, passive: false });
  document.addEventListener('touchcancel', reset, options);
  return () => controller.abort();
};
