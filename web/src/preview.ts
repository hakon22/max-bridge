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

/** Демо-список для ?preview=1, без Telegram и без бэкенда. */
export function previewBundle(): ChatBundleInterface {
  const now = Date.now();
  return {
    me: { id: 1, name: 'Я' },
    folders: [{ id: 'new', title: 'Новые', chatIds: [2] }],
    chats: [
      {
        id: 2,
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
        id: 3,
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
}

/** Контакты для экрана нового чата в предпросмотре. */
export function previewContacts(query: string): ContactInterface[] {
  const needle = query.trim().toLowerCase();
  const people: ContactInterface[] = [
    {
      id: 8,
      name: 'Анна',
      phone: '+7 999 000-00-01',
      hasAvatar: false,
      avatarVersion: '',
    },
    {
      id: 9,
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
}

/** Несколько сообщений, чтобы проверить ленту, ответ и просмотр фото. */
export function previewMessages(chatId: number): ChatMessageInterface[] {
  const now = Date.now();
  if (chatId !== 2 && chatId !== 3) {
    return [];
  }
  if (chatId === 3) {
    return [
      {
        id: 30,
        chatId,
        senderId: 9,
        senderName: 'Илья',
        text: 'Макет на столе',
        time: now - 3_600_000,
        own: false,
        read: true,
        edited: false,
        reply: null,
        attachments: [],
      },
    ];
  }
  return [
    {
      id: 10,
      chatId,
      senderId: 1,
      senderName: 'Я',
      text: 'Ты уже вышла?',
      time: now - 86_400_000,
      own: true,
      read: true,
      edited: false,
      reply: null,
      attachments: [],
    },
    {
      id: 11,
      chatId,
      senderId: 4,
      senderName: 'Анна',
      text: 'Буду через десять минут',
      time: now - 60_000,
      own: false,
      read: null,
      edited: false,
      reply: { messageId: 10, text: 'Ты уже вышла?', senderName: 'Я' },
      attachments: [
        {
          kind: 'photo',
          path: photo,
          name: 'photo.svg',
          width: 640,
          height: 420,
          durationMs: null,
          lottie: false,
        },
      ],
    },
  ];
}
