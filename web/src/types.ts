/** Папка MAX. «Все» не ограничивает список. */
export interface Folder {
  id: string;
  title: string;
  chatIds: number[] | null;
}

/** Строка списка чатов. */
export interface ChatSummary {
  id: number;
  title: string;
  type: string;
  preview: string;
  time: number | null;
  unread: number;
  muted: boolean;
  hasAvatar: boolean;
  avatarVersion: string;
}

/** Свой профиль MAX, чтобы отличать исходящие. */
export interface Me {
  id: number;
  name: string;
}

/** Ответ списка чатов. */
export interface ChatBundle {
  me: Me;
  folders: Folder[];
  chats: ChatSummary[];
}

/** Вложение. Файл лежит по path и забирается с заголовком initData. */
export interface Attachment {
  kind: string;
  path: string | null;
  name: string | null;
  width: number | null;
  height: number | null;
  durationMs: number | null;
  lottie: boolean;
  /** У видео есть отдельный кадр, его можно показать до воспроизведения. */
  poster?: boolean;
}

/** Кнопка под сообщением. Ссылка открывается, остальные только подпись. */
export interface KeyButton {
  text: string;
  url: string | null;
}

/** Цитата ответа. */
export interface ReplyQuote {
  messageId: number | null;
  text: string;
  senderName: string | null;
}

/** Сообщение в ленте. */
export interface ChatMessage {
  id: number;
  chatId: number | null;
  senderId: number | null;
  senderName: string | null;
  text: string;
  time: number;
  own: boolean;
  read: boolean | null;
  edited: boolean;
  reply: ReplyQuote | null;
  attachments: Attachment[];
  keyboard?: KeyButton[][];
}

/** Контакт MAX для нового чата. */
export interface Contact {
  id: number;
  name: string;
  phone: string;
  hasAvatar: boolean;
  avatarVersion: string;
}

/** Страница истории. */
export interface HistoryPage {
  messages: ChatMessage[];
  hasMore: boolean;
}

/** Что уже загружено по одному чату. */
export interface Thread {
  items: ChatMessage[];
  hasMore: boolean;
  loading: boolean;
}

/** Сессия Mini App. */
export interface Session {
  telegramUserId: number;
  role: string;
  linked: boolean;
}

/** Событие сокета. */
export type LiveEvent =
  | {type: "ready"; telegramUserId: number}
  | {type: "message"; message: ChatMessage}
  | {type: "edit"; message: ChatMessage}
  | {type: "delete"; chatId: number | null; messageIds: number[]}
  | {type: "read"; chatId: number | null; userId: number | null; mark: number | null; unread: boolean}
  | {type: "profile"; chatId: number; title: string; hasAvatar: boolean; avatarVersion: string};
