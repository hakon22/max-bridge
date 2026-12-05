/** Высоты WebView и Telegram в одном кадре. */
export interface ViewportMeasurementsInterface {
  width: number;
  fullscreen: boolean;
  layoutHeight: number;
  visualHeight: number;
  telegramHeight: number;
}

/** Высота приложения и источник, первым заметивший закрытие клавиатуры. */
export interface ViewportFitInterface {
  measurements: ViewportMeasurementsInterface;
  height: number;
  recovery: 'layout' | 'telegram' | null;
}

// Высоты источников могут отличаться на несколько пикселей из-за округления.
const HEIGHT_TOLERANCE = 2;

/**
 * Проверяет, вырос ли источник после того, как показывал высоту с клавиатурой.
 *
 * @param before - Предыдущий замер этого источника.
 * @param after - Текущий замер этого источника.
 * @param appliedHeight - Высота приложения до этого кадра.
 * @param visibleHeight - Видимая высота по текущим данным браузера.
 * @returns true, если источник подтвердил рост раньше браузера.
 */
const grewFirst = (
  before: number,
  after: number,
  appliedHeight: number,
  visibleHeight: number,
): boolean =>
  Math.abs(before - appliedHeight) <= HEIGHT_TOLERANCE &&
  after > before + HEIGHT_TOLERANCE && after > visibleHeight + HEIGHT_TOLERANCE;

/**
 * Согласует высоты при открытии и закрытии клавиатуры.
 * При закрытии использует выросший источник, пока его не догонит visualViewport.
 *
 * @param measurements - Текущий замер.
 * @param previous - Предыдущий результат или null при первом замере.
 * @returns Высота для текущего кадра.
 */
export const fitViewport = (
  measurements: ViewportMeasurementsInterface,
  previous: ViewportFitInterface | null,
): ViewportFitInterface => {
  const { fullscreen, layoutHeight, visualHeight, telegramHeight, width } = measurements;
  const visibleHeight = Math.min(layoutHeight, visualHeight);
  if (!fullscreen) {
    return {
      measurements,
      height: telegramHeight > 0 ? Math.min(visibleHeight, telegramHeight) : visibleHeight,
      recovery: null,
    };
  }

  const before = previous?.measurements;
  if (
    !previous || !before?.fullscreen || width !== before.width ||
    visualHeight < before.visualHeight - HEIGHT_TOLERANCE
  ) {
    return { measurements, height: visibleHeight, recovery: null };
  }

  let recovery = previous.recovery;
  if (grewFirst(before.layoutHeight, layoutHeight, previous.height, visibleHeight)) {
    recovery = 'layout';
  } else if (grewFirst(before.telegramHeight, telegramHeight, previous.height, visibleHeight)) {
    recovery = 'telegram';
  }

  const recoveredHeight = recovery === 'layout' ? layoutHeight : Math.min(layoutHeight, telegramHeight);
  if (recovery && recoveredHeight > visibleHeight + HEIGHT_TOLERANCE) {
    return { measurements, height: recoveredHeight, recovery };
  }
  return { measurements, height: visibleHeight, recovery: null };
};
