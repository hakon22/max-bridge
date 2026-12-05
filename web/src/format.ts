import type { ChatSummaryInterface } from '@/types';

/**
 * Подзаголовок плавающей шапки чата по типу, если отдельного статуса нет.
 *
 * @param chat - Строка списка.
 * @returns Текст под именем или null.
 */
export const chatHeaderStatus = (chat: ChatSummaryInterface): string | null => {
  if (chat.type === 'CHANNEL') {
    return 'канал';
  }
  if (chat.type === 'CHAT') {
    return 'группа';
  }
  return null;
};

/** Сегодня, вчера или дата. Как в списке Telegram. */
export const dayLabel = (time: number | null): string => {
  if (!time) {
    return '';
  }
  const date = new Date(time);
  const today = new Date();
  if (sameDay(date, today)) {
    return 'Сегодня';
  }
  const yesterday = new Date(today);
  yesterday.setDate(today.getDate() - 1);
  if (sameDay(date, yesterday)) {
    return 'Вчера';
  }
  return date.toLocaleDateString('ru-RU', { day: 'numeric', month: 'long' });
};

/** Часы и минуты внутри пузыря. День уже написан отдельной строкой. */
export const clockTime = (time: number | null): string => {
  if (!time) {
    return '';
  }
  return new Date(time).toLocaleTimeString('ru-RU', {
    hour: '2-digit',
    minute: '2-digit',
  });
};

/** Короткое время в списке чатов. */
export const clockLabel = (time: number | null): string => {
  if (!time) {
    return '';
  }
  const date = new Date(time);
  const today = new Date();
  if (sameDay(date, today)) {
    return date.toLocaleTimeString('ru-RU', {
      hour: '2-digit',
      minute: '2-digit',
    });
  }
  const yesterday = new Date(today);
  yesterday.setDate(today.getDate() - 1);
  if (sameDay(date, yesterday)) {
    return 'вчера';
  }
  return date.toLocaleDateString('ru-RU', { day: 'numeric', month: 'short' });
};

/** Две буквы для кружка без фото. */
export const initials = (title: string): string => {
  const parts = title.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) {
    return '?';
  }
  return parts
    .slice(0, 2)
    .map(part => part[0]?.toUpperCase() ?? '')
    .join('');
};

/** Стабильный цвет кружка по имени. */
export const avatarColor = (title: string): string => {
  const palette = [
    '#e17076',
    '#7bc862',
    '#65aadd',
    '#ee7aae',
    '#a695e7',
    '#eea55a',
    '#6ec9cb',
  ];
  let hash = 0;
  for (const char of title) {
    hash = (hash * 31 + char.charCodeAt(0)) >>> 0;
  }
  return palette[hash % palette.length];
};

/** Длительность голосового: 0:07. */
export const durationLabel = (ms: number | null): string => {
  if (!ms || ms < 0) {
    return '0:00';
  }
  const total = Math.round(ms / 1000);
  const minutes = Math.floor(total / 60);
  const seconds = total % 60;
  return `${minutes}:${seconds.toString().padStart(2, '0')}`;
};

const sameDay = (left: Date, right: Date): boolean => {
  return (
    left.getFullYear() === right.getFullYear() &&
    left.getMonth() === right.getMonth() &&
    left.getDate() === right.getDate()
  );
};
