/** Максимальная ширина медиа-кадра в ленте (согласовано с .tg-media в styles.css). */
export const MEDIA_FRAME_MAX_WIDTH_PX = 280;

/** Максимальная высота фото в пузыре (согласовано с .bubble-media). */
export const MEDIA_FRAME_MAX_HEIGHT_PX = 320;

/**
 * Размер кадра в ленте: те же ограничения, что у CSS для .bubble-media.
 *
 * @param width - Ширина из вложения.
 * @param height - Высота из вложения.
 * @returns Ширина и высота в пикселях или null, если метаданных нет.
 */
export const frameBounds = (
  width: number | null,
  height: number | null,
): { width: number; height: number; } | null => {
  if (!width || !height) {
    return null;
  }
  const scale = Math.min(
    1,
    MEDIA_FRAME_MAX_WIDTH_PX / width,
    MEDIA_FRAME_MAX_HEIGHT_PX / height,
  );
  return {
    width: Math.max(1, Math.round(width * scale)),
    height: Math.max(1, Math.round(height * scale)),
  };
};

/**
 * Строка aspect-ratio для плейсхолдера до загрузки.
 *
 * @param width - Ширина из вложения.
 * @param height - Высота из вложения.
 * @returns Значение для CSS или пусто.
 */
export const frameRatio = (
  width: number | null,
  height: number | null,
): string => {
  if (!width || !height) {
    return '';
  }
  return `${width} / ${height}`;
};