import type {Attachment, ChatMessage, ChatSummary, Thread} from "../types";
import {Avatar} from "./Avatar";
import {Composer} from "./Composer";
import {MessageList} from "./MessageList";

/** Экран одного чата: шапка, лента и поле ввода. */
export function ChatScreen({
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
  chat: ChatSummary;
  thread: Thread | undefined;
  reply: ChatMessage | null;
  busy: boolean;
  onBack: () => void;
  onLoadOlder: () => void;
  onReply: (message: ChatMessage) => void;
  onCancelReply: () => void;
  onOpenMedia: (attachment: Attachment) => void;
  onSend: (text: string, files: File[], voice: {blob: Blob; durationMs: number} | null) => void;
}) {
  const items = thread?.items ?? [];
  return (
    <section className="screen chat-screen">
      <header className="topbar chat-head">
        <button type="button" className="back" onClick={onBack}>
          ‹
        </button>
        <Avatar
          title={chat.title}
          chatId={chat.id}
          hasAvatar={chat.hasAvatar}
          version={chat.avatarVersion}
          size={36}
        />
        <h1>{chat.title}</h1>
      </header>
      {!thread || (thread.loading && items.length === 0) ? <p className="empty">загрузка</p> : null}
      {thread && !thread.loading && items.length === 0 ? <p className="empty">Пока пусто</p> : null}
      {thread && items.length > 0 ? (
        <MessageList
          items={items}
          hasMore={thread.hasMore}
          loading={thread.loading}
          group={chat.type !== "DIALOG"}
          onLoadOlder={onLoadOlder}
          onReply={onReply}
          onOpenMedia={(_message, attachment) => onOpenMedia(attachment)}
        />
      ) : null}
      <Composer reply={reply} busy={busy} onCancelReply={onCancelReply} onSend={onSend} />
    </section>
  );
}
