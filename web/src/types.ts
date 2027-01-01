import type { ForwardAvatarKindEnum } from '@/ForwardAvatarKindEnum';
import type { LoginStepEnum } from '@/LoginStepEnum';
import type { MessageSendStateEnum } from '@/MessageSendStateEnum';

/** Статус привязки и шаг входа MAX. */
export interface LinkStatusInterface {
  linked: boolean;
  step: LoginStepEnum;
  phoneMasked: string | null;
  codeLength: number;
  resendIn: number;
  passwordHint: string | null;
  error: string | null;
  verifying: boolean;
}

/** Папка MAX. Пустой chatIds не ограничивает список. */
export interface FolderInterface {
  id: string;
  title: string;
  chatIds: string[] | null;
}

/** Присутствие собеседника в личном диалоге. */
export interface PeerPresenceInterface {
  userId: string;
  online: boolean;
  seenMs: number | null;
  hidden: boolean;
}

/** Строка списка чатов. */
export interface ChatSummaryInterface {
  id: string;
  title: string;
  type: string;
  preview: string;
  time: number | null;
  unread: number;
  muted: boolean;
  hasAvatar: boolean;
  avatarVersion: string;
  /** Строка списка сейчас показывает набор текста. */
  typing?: boolean;
}

/** Свой профиль MAX, чтобы отличать исходящие. */
export interface MeInterface {
  id: string;
  name: string;
}

/** Ответ списка чатов. */
export interface ChatBundleInterface {
  me: MeInterface;
  folders: FolderInterface[];
  chats: ChatSummaryInterface[];
}

/** Вложение. Файл лежит по path и забирается с заголовком initData. */
export interface AttachmentInterface {
  kind: string;
  path: string | null;
  name: string | null;
  width: number | null;
  height: number | null;
  durationMs: number | null;
  lottie: boolean;
  /** У видео есть отдельный кадр, его можно показать до воспроизведения. */
  poster?: boolean;
  /** Амплитуды голосового, если MAX их прислал. */
  wave?: string | null;
}

/** Кнопка под сообщением. Ссылка открывается, остальные только подпись. */
export interface KeyButtonInterface {
  text: string;
  url: string | null;
}

/** Цитата ответа. */
export interface ReplyQuoteInterface {
  messageId: string | null;
  text: string;
  senderName: string | null;
}

/** Один счётчик реакции внутри пузыря. */
export interface ReactionChipInterface {
  emoji: string;
  count: number;
  userIds?: string[];
}

/** Реакции на сообщении. */
export interface MessageReactionsInterface {
  chips: ReactionChipInterface[];
  mine: string | null;
}

/** Один уровень пересланного сообщения. nested — вложенная пересылка. */
export interface ForwardBlockInterface {
  sourceName: string | null;
  sourceAvatarKind: ForwardAvatarKindEnum | null;
  sourceAvatarId: string | null;
  sourceAvatarTitle: string;
  sourceHasAvatar: boolean;
  sourceAvatarVersion: string;
  text: string;
  attachments: AttachmentInterface[];
  nested: ForwardBlockInterface | null;
}

/** Сообщение в ленте. */
export interface ChatMessageInterface {
  id: string;
  chatId: string | null;
  senderId: string | null;
  senderName: string | null;
  text: string;
  time: number;
  own: boolean;
  read: boolean | null;
  edited: boolean;
  reply: ReplyQuoteInterface | null;
  forward: ForwardBlockInterface | null;
  attachments: AttachmentInterface[];
  keyboard?: KeyButtonInterface[][];
  reactions: MessageReactionsInterface;
  /** Пока нет серверного id: часы ожидания или ошибка с повтором. */
  sendState?: MessageSendStateEnum;
}

/** Контакт MAX для нового чата. */
export interface ContactInterface {
  id: string;
  name: string;
  phone: string;
  hasAvatar: boolean;
  avatarVersion: string;
}

/** Страница истории. */
export interface HistoryPageInterface {
  messages: ChatMessageInterface[];
  hasMore: boolean;
}

/** Что уже загружено по одному чату. */
export interface ThreadInterface {
  items: ChatMessageInterface[];
  hasMore: boolean;
  loading: boolean;
}

/** Сессия Mini App. */
export interface SessionInterface {
  telegramUserId: number;
  role: string;
  linked: boolean;
}

/** Событие сокета. */
export type LiveEvent =
  | { type: 'ready'; telegramUserId: number; }
  | { type: 'message'; message: ChatMessageInterface; }
  | { type: 'edit'; message: ChatMessageInterface; }
  | { type: 'delete'; chatId: string | null; messageIds: string[]; }
  | {
      type: 'read';
      chatId: string | null;
      userId: string | null;
      mark: number | null;
      unread: boolean;
    }
  | {
      type: 'profile';
      chatId: string;
      title: string;
      hasAvatar: boolean;
      avatarVersion: string;
    }
  | {
      type: 'presence';
      chatId: string;
      userId: string;
      online: boolean;
      seenMs: number | null;
      hidden: boolean;
    }
  | {
      type: 'typing';
      chatId: string;
      userId: string;
      name: string | null;
    }
  | {
      type: 'reaction';
      chatId: string | null;
      messageId: string | null;
      reactions: MessageReactionsInterface;
    };
