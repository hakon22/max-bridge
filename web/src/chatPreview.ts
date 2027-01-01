import type { ChatMessageInterface, ForwardBlockInterface } from '@/types';

const mediaLabels: Record<string, string> = {
  photo: 'Фото',
  video: 'Видео',
  file: 'Файл',
  voice: 'Голосовое',
  audio: 'Аудио',
  sticker: 'Стикер',
  poll: 'Опрос',
  contact: 'Контакт',
  share: 'Ссылка',
  call: 'Звонок',
};

/**
 * Текст или подпись вложения одного уровня пересылки.
 *
 * @param block - Блок пересылки.
 * @returns Короткая строка или пустая.
 */
const forwardSnippet = (block: ForwardBlockInterface | null): string => {
  if (block === null) {
    return '';
  }
  const text = block.text.replace(/\s+/g, ' ').trim();
  if (text) {
    return text;
  }
  const attach = block.attachments[0];
  const named = attach?.name?.replace(/\s+/g, ' ').trim() ?? '';
  if (named) {
    return named;
  }
  const kind = attach?.kind;
  if (kind && mediaLabels[kind]) {
    return mediaLabels[kind];
  }
  if (block.nested) {
    return forwardSnippet(block.nested);
  }
  return '';
};

/**
 * Строка превью чата в списке, как на сервере.
 *
 * @param message - Последнее сообщение.
 * @returns Подпись или пустая строка.
 */
export const chatRowPreview = (message: ChatMessageInterface): string => {
  let body = '';
  if (message.forward) {
    const inner = forwardSnippet(message.forward);
    body = inner ? `Переслано: ${inner}` : 'Переслано';
  } else {
    const text = message.text.replace(/\s+/g, ' ').trim();
    const attach = message.attachments[0];
    const named = attach?.name?.replace(/\s+/g, ' ').trim() ?? '';
    const kind = attach?.kind;
    body = text || named || (kind && mediaLabels[kind] ? mediaLabels[kind] : '');
  }
  if (!body) {
    return '';
  }
  const clipped = body.length > 140 ? `${body.slice(0, 140)}…` : body;
  if (message.own) {
    return `Вы: ${clipped}`;
  }
  return clipped;
};