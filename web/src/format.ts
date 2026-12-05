import type { ChatSummaryInterface, PeerPresenceInterface } from '@/types';

const PRESENCE_MINUTE_MS = 60_000;
const PRESENCE_HOUR_MS = 60 * PRESENCE_MINUTE_MS;

/**
 * Подпись last seen в шапке личного чата, как в Telegram.
 *
 * @param presence - Снимок с сервера.
 * @param nowMs - Текущее время для относительных подписей.
 * @returns Строка под именем или null.
 */
export const dialogPresenceLabel = (
  presence: PeerPresenceInterface | undefined,
  nowMs: number,
): string | null => {
  if (presence === undefined) {
    return null;
  }
  if (presence.hidden) {
    return 'был(а) недавно';
  }
  if (presence.online) {
    return 'в сети';
  }
  if (presence.seenMs === null) {
    return null;
  }
  const delta = Math.max(0, nowMs - presence.seenMs);
  if (delta < PRESENCE_MINUTE_MS) {
    return 'был(а) только что';
  }
  if (delta < PRESENCE_HOUR_MS) {
    const minutes = Math.floor(delta / PRESENCE_MINUTE_MS);
    return minutesAgoLabel(minutes);
  }
  const seenDate = new Date(presence.seenMs);
  const nowDate = new Date(nowMs);
  const clock = seenDate.toLocaleTimeString('ru-RU', {
    hour: '2-digit',
    minute: '2-digit',
  });
  if (sameDay(seenDate, nowDate)) {
    return `был(а) в ${clock}`;
  }
  const yesterday = new Date(nowDate);
  yesterday.setDate(nowDate.getDate() - 1);
  if (sameDay(seenDate, yesterday)) {
    return `был(а) вчера в ${clock}`;
  }
  const day = seenDate.toLocaleDateString('ru-RU', {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
  });
  return `был(а) ${day}`;
};

/**
 * Склоняет «N минут назад» для шапки.
 *
 * @param minutes - Целые минуты.
 * @returns Подпись.
 */
const minutesAgoLabel = (minutes: number): string => {
  const mod10 = minutes % 10;
  const mod100 = minutes % 100;
  if (mod10 === 1 && mod100 !== 11) {
    return `был(а) ${minutes} минуту назад`;
  }
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 10 || mod100 >= 20)) {
    return `был(а) ${minutes} минуты назад`;
  }
  return `был(а) ${minutes} минут назад`;
};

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

/**
 * Секунды до повторной SMS: сервер мог отдать миллисекунды из MAX.
 *
 * @param raw - Значение resendIn из API.
 * @returns Секунды для таймера на экране.
 */
export const resendSecondsLeft = (raw: number): number => {
  if (raw <= 0) {
    return 0;
  }
  let seconds = raw;
  if (seconds >= 1000) {
    seconds = Math.round(seconds / 1000);
  }
  if (seconds > 600) {
    return 600;
  }
  return seconds;
};
