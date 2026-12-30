import { emptyReactions } from '@/reactions';

import type {
  ChatBundleInterface,
  ChatMessageInterface,
  ContactInterface,
} from '@/types';

const photo =
  'data:image/svg+xml,' +
  encodeURIComponent(
    `<svg xmlns="http://www.w3.org/2000/svg" width="640" height="420">
      <rect width="640" height="420" fill="#65aadd"/>
      <text x="40" y="230" fill="white" font-size="48" font-family="sans-serif">Фото из чата</text>
    </svg>`,
  );

const sticker =
  'data:image/svg+xml,' +
  encodeURIComponent(
    `<svg xmlns="http://www.w3.org/2000/svg" width="48" height="48">
      <circle cx="24" cy="24" r="20" fill="#e53935"/>
    </svg>`,
  );

/** Демо-список для ?preview=1, без Telegram и без бэкенда. */
export const previewBundle = (): ChatBundleInterface => {
  const now = Date.now();
  return {
    me: { id: '1', name: 'Я' },
    folders: [{ id: 'new', title: 'Новые', chatIds: ['2'] }],
    chats: [
      {
        id: '2',
        title: 'Анна',
        type: 'DIALOG',
        preview: 'Буду через десять минут',
        time: now - 60_000,
        unread: 2,
        muted: false,
        hasAvatar: false,
        avatarVersion: '',
      },
      {
        id: '3',
        title: 'Работа',
        type: 'CHAT',
        preview: 'Макет на столе',
        time: now - 3_600_000,
        unread: 0,
        muted: true,
        hasAvatar: false,
        avatarVersion: '',
      },
    ],
  };
};

/** Контакты для экрана нового чата в предпросмотре. */
export const previewContacts = (query: string): ContactInterface[] => {
  const needle = query.trim().toLowerCase();
  const people: ContactInterface[] = [
    {
      id: '8',
      name: 'Анна',
      phone: '+7 999 000-00-01',
      hasAvatar: false,
      avatarVersion: '',
    },
    {
      id: '9',
      name: 'Илья',
      phone: '+7 999 000-00-02',
      hasAvatar: false,
      avatarVersion: '',
    },
  ];
  if (!needle) {
    return people;
  }
  return people.filter(
    person =>
      person.name.toLowerCase().includes(needle) ||
      person.phone.includes(needle),
  );
};

/** Вложение превью. Картинка общая, голос и файл — заглушки. */
const previewAttachment = (
  kind: string,
  durationMs: number | null = null,
): ChatMessageInterface['attachments'][number] => ({
  kind,
  path:
    kind === 'sticker'
      ? sticker
      : kind === 'file'
        ? 'data:text/plain,note'
        : kind === 'voice'
          ? 'data:audio/wav,voice'
          : photo,
  name: kind === 'file' ? 'заметка.txt' : null,
  width: kind === 'sticker' ? 48 : kind === 'photo' || kind === 'video' ? 640 : null,
  height: kind === 'sticker' ? 48 : kind === 'photo' || kind === 'video' ? 420 : null,
  durationMs: kind === 'voice' ? (durationMs ?? 4_000) : kind === 'video' ? 12_000 : null,
  lottie: false,
  wave: kind === 'voice' ? '10,40,20,60,30' : null,
});

/** Одна строка ленты превью. senderId null — служебное, по центру. */
const previewLine = (
  id: string,
  own: boolean,
  text: string,
  attachments: ChatMessageInterface['attachments'] = [],
  reply: ChatMessageInterface['reply'] = null,
  forward: ChatMessageInterface['forward'] = null,
  senderId: string | null = own ? '1' : '4',
): ChatMessageInterface => ({
  id,
  chatId: '2',
  senderId,
  senderName: senderId === null ? null : own ? 'Я' : 'Анна',
  text,
  time: 0,
  own,
  read: own ? true : null,
  edited: false,
  reply,
  forward,
  attachments,
  reactions: emptyReactions(),
});

/** Лента всех видов сообщений, входящие и исходящие, для проверки вёрстки. */
export const previewMessages = (chatId: string): ChatMessageInterface[] => {
  const now = Date.now();
  if (chatId !== '2' && chatId !== '3') {
    return [];
  }
  if (chatId === '3') {
    return [
      {
        id: '30',
        chatId,
        senderId: '9',
        senderName: 'Илья',
        text: 'Макет на столе',
        time: now - 3_600_000,
        own: false,
        read: true,
        edited: false,
        reply: null,
        forward: null,
        attachments: [],
        reactions: emptyReactions(),
      },
    ];
  }
  const lines = [
    previewLine('1', false, 'Анна в сети', [], null, null),
    previewLine('2', false, 'Привет'),
    previewLine('3', false, 'Ты где?'),
    previewLine('4', true, 'Уже выхожу'),
    previewLine('5', true, 'Минуту'),
    previewLine('6', false, 'На это', [], {
      messageId: '4',
      text: 'Уже выхожу',
      senderName: 'Я',
    }),
    previewLine('7', true, 'Отвечаю', [], {
      messageId: '2',
      text: 'Привет',
      senderName: 'Анна',
    }),
    previewLine('8', false, '', [previewAttachment('photo')]),
    previewLine('9', true, '', [previewAttachment('photo')]),
    previewLine('18', false, '', [
      {
        ...previewAttachment('photo'),
        width: 1080,
        height: 1920,
      },
    ]),
    previewLine('19', true, 'Привет! Согласовал!', [
      {
        ...previewAttachment('photo'),
        width: 1080,
        height: 1920,
      },
    ]),
    previewLine('10', false, '', [previewAttachment('video')]),
    previewLine('11', true, '', [previewAttachment('video')]),
    previewLine('12', false, '', [previewAttachment('sticker')]),
    previewLine('13', true, '', [previewAttachment('sticker')]),
    previewLine('14', false, '', [previewAttachment('voice', 2_500)]),
    previewLine('15', true, '', [previewAttachment('voice', 18_000)]),
    previewLine('16', false, '', [previewAttachment('file')]),
    previewLine('17', true, '', [previewAttachment('file')]),
  ];
  return lines.map((line, index) => ({
    ...line,
    time: now - (lines.length - index) * 60_000,
  }));
};
