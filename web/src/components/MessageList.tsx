import {useRef, useState} from "react";

import {fetchAuthedBlob} from "../api";
import {clockTime, dayLabel} from "../format";
import {useThreadScroll} from "../hooks/useThreadScroll";
import type {Attachment, ChatMessage} from "../types";
import {AuthedMedia} from "./AuthedMedia";

/** Лента: дни, пузыри, ответ по долгому нажатию, история вверх. */
export function MessageList({
  items,
  hasMore,
  loading,
  group,
  onLoadOlder,
  onReply,
  onOpenMedia,
}: {
  items: ChatMessage[];
  hasMore: boolean;
  loading: boolean;
  group: boolean;
  onLoadOlder: () => void;
  onReply: (message: ChatMessage) => void;
  onOpenMedia: (message: ChatMessage, attachment: Attachment) => void;
}) {
  const [away, setAway] = useState(false);
  const {box, stick, onScroll, jumpDown} = useThreadScroll(items.length, loading, () => {
    if (!hasMore || loading) return false;
    onLoadOlder();
    return true;
  });

  return (
    <div
      className="thread"
      ref={box}
      onScroll={() => {
        onScroll();
        setAway(!stick.current);
      }}
    >
      {loading ? <p className="older">загрузка</p> : null}
      {items.map((message, index) => {
        const previous = items[index - 1];
        const showDay = !previous || dayLabel(previous.time) !== dayLabel(message.time);
        return (
          <div key={message.id}>
            {showDay ? <p className="day">{dayLabel(message.time)}</p> : null}
            <Bubble
              message={message}
              group={group}
              onReply={onReply}
              onOpenMedia={onOpenMedia}
            />
          </div>
        );
      })}
      {away ? (
        <button type="button" className="jump" onClick={jumpDown}>
          вниз
        </button>
      ) : null}
    </div>
  );
}

/** Один пузырь. Долгое нажатие готовит ответ. */
function Bubble({
  message,
  group,
  onReply,
  onOpenMedia,
}: {
  message: ChatMessage;
  group: boolean;
  onReply: (message: ChatMessage) => void;
  onOpenMedia: (message: ChatMessage, attachment: Attachment) => void;
}) {
  const timer = useRef(0);

  function press(): void {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => onReply(message), 450);
  }

  function release(): void {
    window.clearTimeout(timer.current);
  }

  return (
    <article
      className={message.own ? "bubble own" : "bubble"}
      onPointerDown={press}
      onPointerUp={release}
      onPointerLeave={release}
      onContextMenu={(event) => event.preventDefault()}
    >
      {group && !message.own && message.senderName ? (
        <p className="sender">{message.senderName}</p>
      ) : null}
      {message.reply ? (
        <p className="quote">
          <span>{message.reply.senderName || "сообщение"}</span>
          {message.reply.text}
        </p>
      ) : null}
      {message.attachments.map((attachment, index) => (
        <AttachmentView
          key={`${message.id}-${index}`}
          attachment={attachment}
          onOpen={() => onOpenMedia(message, attachment)}
        />
      ))}
      {message.text ? <p className="text">{message.text}</p> : null}
      <p className="meta">
        {message.edited ? "изменено · " : ""}
        {clockTime(message.time)}
        {message.own ? <span className="checks">{message.read ? "✓✓" : "✓"}</span> : null}
      </p>
    </article>
  );
}

/** Вложение внутри пузыря. Файл скачивается, картинка открывается. */
function AttachmentView({attachment, onOpen}: {attachment: Attachment; onOpen: () => void}) {
  if (!attachment.path) return null;
  if (attachment.kind === "file") {
    return (
      <button type="button" className="file" onClick={() => download(attachment.path!, attachment.name)}>
        {attachment.name || "Файл"}
      </button>
    );
  }
  return (
    <AuthedMedia
      path={attachment.path}
      kind={attachment.kind}
      durationMs={attachment.durationMs}
      lottie={attachment.lottie}
      onOpen={onOpen}
    />
  );
}

/** Скачивает файл с подписью. Картинкам это не нужно: они открываются тут же. */
async function download(path: string, name: string | null): Promise<void> {
  const url = await fetchAuthedBlob(path);
  const link = document.createElement("a");
  link.href = url;
  link.download = name || "file";
  link.click();
  if (url.startsWith("blob:")) URL.revokeObjectURL(url);
}
