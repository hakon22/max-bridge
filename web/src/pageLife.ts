/**
 * pagehide записан не раньше последнего пульса: страница закрылась штатно.
 *
 * @param beatAt - Время последнего пульса, мс.
 * @param hide - Запись «pagehide@время» или пустая строка.
 * @returns true, если закрытие было после пульса.
 */
export const hideAfterHeartbeat = (beatAt: number, hide: string): boolean => {
  if (!beatAt) {
    return false;
  }
  if (!hide.startsWith('pagehide@') && !hide.startsWith('persisted@')) {
    return false;
  }
  const stamp = Number(hide.slice(hide.lastIndexOf('@') + 1));
  return Number.isFinite(stamp) && stamp >= beatAt;
};
