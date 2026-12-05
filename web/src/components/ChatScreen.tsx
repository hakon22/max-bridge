import { Spin } from 'antd';
import { useCallback, useEffect, useRef } from 'react';

import { Avatar } from '@/components/Avatar';
import { Composer } from '@/components/Composer';
import { MessageList } from '@/components/MessageList';
import { chatHeaderStatus } from '@/format';

import type {
  AttachmentInterface,
  ChatMessageInterface,
  ChatSummaryInterface,
  ThreadInterface,
} from '@/types';

const CHAT_FLOAT_AVATAR_PX = 40;

/** Экран одного чата: плавающая шапка, лента и поле ввода. */
export const ChatScreen = ({
  chat,
  thread,
  reply,
  busy,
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
  const items = thread?.items ?? [];
  const screen = useRef<HTMLElement>(null);
  const floatHead = useRef<HTMLElement>(null);
  const focusComposer = useRef<() => void>(() => undefined);
  const rememberFocus = useCallback((focus: () => void) => {
    focusComposer.current = focus;
  }, []);
  const statusLine = chatHeaderStatus(chat);

  useEffect(() => {
    const root = screen.current;
    const head = floatHead.current;
    if (!root) {
      return;
    }
    const syncHeadInset = (): void => {
      const height = head?.offsetHeight ?? 0;
      if (height > 0) {
        root.style.setProperty('--chat-float-head-inset', `${height}px`);
      }
    };
    syncHeadInset();
    if (!head || typeof ResizeObserver === 'undefined') {
      return;
    }
    const observer = new ResizeObserver(syncHeadInset);
    observer.observe(head);
    return () => observer.disconnect();
  }, [statusLine, chat.title]);

  return (
    <section ref={screen} className="screen chat-screen">
      <header ref={floatHead} className="chat-float-head">
        <div className="chat-float-head-side" aria-hidden="true" />
        <div className="chat-float-head-pill">
          <h1>{chat.title}</h1>
          {statusLine ? (
            <p className="chat-float-head-status">{statusLine}</p>
          ) : null}
        </div>
        <div className="chat-float-head-trail">
          <div className="chat-float-head-avatar">
            <Avatar
              title={chat.title}
              chatId={chat.id}
              hasAvatar={chat.hasAvatar}
              version={chat.avatarVersion}
              size={CHAT_FLOAT_AVATAR_PX}
            />
          </div>
        </div>
      </header>
      <div className="chat-feed">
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
      </div>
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
