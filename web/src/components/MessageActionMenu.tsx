import { createPortal } from 'react-dom';

import { canDeleteOwnMessage, canEditOwnMessage } from '@/messageEdit';
import { snippetOf } from '@/replyGesture';
import { haptic } from '@/telegram';

import type { ChatMessageInterface } from '@/types';

/** Точка привязки меню на экране. */
export interface MenuAnchorInterface {
  x: number;
  y: number;
}

/**
 * Меню реакций и действий в стиле Telegram.
 *
 * @param props - Сообщение, anchor и колбэки.
 * @returns Портал поверх ленты или null.
 */
export const MessageActionMenu = ({
  message,
  anchor,
  allowed,
  onPick,
  onReply,
  onEdit,
  onDelete,
  onClose,
}: {
  message: ChatMessageInterface;
  anchor: MenuAnchorInterface;
  allowed: string[];
  onPick: (emoji: string) => void;
  onReply: () => void;
  onEdit: () => void;
  onDelete: () => void;
  onClose: () => void;
}) => {
  const kind = message.attachments[0]?.kind ?? null;
  const copyText = snippetOf(message.text, kind, message.attachments[0]?.name ?? null);

  /**
   * Копирует текст сообщения в буфер.
   */
  const copy = async (): Promise<void> => {
    if (!copyText || copyText === 'Сообщение') {
      onClose();
      return;
    }
    try {
      await navigator.clipboard.writeText(
        message.text.trim() || copyText,
      );
      haptic('selection');
    } catch {
      // Без буфера просто закрываем.
    }
    onClose();
  };

  const width = Math.min(window.innerWidth - 16, 340);
  let left = anchor.x - width / 2;
  if (left < 8) {
    left = 8;
  }
  if (left + width > window.innerWidth - 8) {
    left = window.innerWidth - 8 - width;
  }
  let top = anchor.y - 12;
  const maxTop = window.innerHeight - 280;
  if (top > maxTop) {
    top = maxTop;
  }
  if (top < 72) {
    top = 72;
  }

  return createPortal(
  <div className="msg-menu-root" role="presentation">
    <button
      type="button"
      className="msg-menu-backdrop"
      aria-label="Закрыть"
      onClick={onClose}
    />
    <div
      className="msg-menu-panel"
      style={{ left: `${left}px`, top: `${top}px`, width: `${width}px` }}
    >
      <button type="button" className="reaction-pill" tabIndex={-1}>
        {allowed.map(emoji => (
          <span
            key={emoji}
            className="reaction-pick"
            role="button"
            tabIndex={0}
            onClick={() => {
              haptic('selection');
              onPick(emoji);
            }}
          >
            {emoji}
          </span>
        ))}
      </button>
      <div className="msg-menu-actions">
        <button
          type="button"
          onClick={() => {
            haptic('medium');
            onReply();
            onClose();
          }}
        >
          Ответить
        </button>
        <button
          type="button"
          onClick={() => {
            copy().catch(() => undefined);
          }}
        >
          Скопировать текст
        </button>
        {canEditOwnMessage(message) ? (
          <button
            type="button"
            onClick={() => {
              haptic('medium');
              onEdit();
              onClose();
            }}
          >
            Изменить
          </button>
        ) : null}
        {canDeleteOwnMessage(message) ? (
          <button
            type="button"
            className="msg-menu-danger"
            onClick={() => {
              haptic('medium');
              onDelete();
              onClose();
            }}
          >
            Удалить
          </button>
        ) : null}
      </div>
    </div>
  </div>,
  document.body,
  );
};