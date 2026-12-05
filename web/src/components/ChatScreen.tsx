import { Spin } from 'antd';
import { useCallback, useRef } from 'react';

import { Avatar } from '@/components/Avatar';
import { Composer } from '@/components/Composer';
import { MessageList } from '@/components/MessageList';
import { backButtonAvailable } from '@/telegram';

import type {
  AttachmentInterface,
  ChatMessageInterface,
  ChatSummaryInterface,
  ThreadInterface,
} from '@/types';

/** Экран одного чата: шапка, лента и поле ввода. */
export const ChatScreen = ({
  chat,
  thread,
  reply,
  busy,
  onBack,
  onLoadOlder,
  onReply,
  onCancelReply,
  onOpenMedia,
  onSend,
}: {
  chat: ChatSummaryInterface;
  thread: ThreadInterface | undefined;
  reply: ChatMessageInterface | null;
  busy: boolean;
  onBack: () => void;
  onLoadOlder: () => void;
  onReply: (message: ChatMessageInterface) => void;
  onCancelReply: () => void;
  onOpenMedia: (attachment: AttachmentInterface) => void;
  onSend: (
    text: string,
    files: File[],
    voice: { blob: Blob; durationMs: number; } | null,
  ) => void;
}) => {
  const devBack = import.meta.env.DEV && !backButtonAvailable();
  const items = thread?.items ?? [];
  const focusComposer = useRef<() => void>(() => undefined);
  const rememberFocus = useCallback((focus: () => void) => {
    focusComposer.current = focus;
  }, []);
  return (
    <section className="screen chat-screen">
      <header className="topbar chat-head">
        {devBack ? (
          <button type="button" className="back" onClick={onBack}>
            ‹
          </button>
        ) : null}
        <Avatar
          title={chat.title}
          chatId={chat.id}
          hasAvatar={chat.hasAvatar}
          version={chat.avatarVersion}
          size={36}
        />
        <h1>{chat.title}</h1>
      </header>
      {!thread || (thread.loading && items.length === 0) ? (
        <div className="thread thread-loading">
          <Spin />
        </div>
      ) : null}
      {thread && !thread.loading && items.length === 0 ? (
        <p className="empty">Пока пусто</p>
      ) : null}
      {thread && items.length > 0 ? (
        <MessageList
          items={items}
          hasMore={thread.hasMore}
          loading={thread.loading}
          group={chat.type !== 'DIALOG'}
          onLoadOlder={onLoadOlder}
          onReply={message => {
            onReply(message);
            focusComposer.current();
          }}
          onOpenMedia={(_message, attachment) => onOpenMedia(attachment)}
        />
      ) : null}
      <Composer
        reply={reply}
        busy={busy}
        bindFocus={rememberFocus}
        onCancelReply={onCancelReply}
        onSend={onSend}
      />
    </section>
  );
};
