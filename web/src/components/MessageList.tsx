import { ArrowDownOutlined } from '@ant-design/icons';
import { Bubble } from '@ant-design/x';
import { Badge } from 'antd';
import { Fragment, useEffect, useRef, useState } from 'react';

import { fetchAuthedBlob } from '@/api';
import { AuthedMedia } from '@/components/AuthedMedia';
import { clockTime, dayLabel } from '@/format';
import { useThreadScroll } from '@/hooks/useThreadScroll';

import type { AttachmentInterface, ChatMessageInterface } from '@/types';

/** Лента: дни, пузыри Ant Design X, ответ по долгому нажатию, история вверх. */
export const MessageList = ({
  items,
  hasMore,
  loading,
  group,
  onLoadOlder,
  onReply,
  onOpenMedia,
}: {
  items: ChatMessageInterface[];
  hasMore: boolean;
  loading: boolean;
  group: boolean;
  onLoadOlder: () => void;
  onReply: (message: ChatMessageInterface) => void;
  onOpenMedia: (
    message: ChatMessageInterface,
    attachment: AttachmentInterface,
  ) => void;
}) => {
  const [away, setAway] = useState(false);
  const [below, setBelow] = useState(0);
  const seen = useRef(items.length);
  const { box, body, stick, onScroll, jumpDown } = useThreadScroll(
    items.length,
    loading,
    () => {
      if (!hasMore || loading) {
        return false;
      }
      onLoadOlder();
      return true;
    },
  );

  useEffect(() => {
    if (stick.current) {
      seen.current = items.length;
      setBelow(0);
      return;
    }
    if (items.length > seen.current) {
      setBelow(items.length - seen.current);
    }
  }, [items.length, stick]);

  return (
    <div
      className="thread"
      ref={box}
      onScroll={() => {
        onScroll();
        const sitting = stick.current;
        setAway(!sitting);
        if (sitting) {
          seen.current = items.length;
          setBelow(0);
        }
      }}
    >
      <div className="thread-body" ref={body}>
      {loading ? <p className="older">загрузка</p> : null}
      {items.map((message, index) => {
        const previous = items[index - 1];
        const showDay =
          !previous || dayLabel(previous.time) !== dayLabel(message.time);
        return (
          <Fragment key={message.id}>
            {showDay ? <p className="day">{dayLabel(message.time)}</p> : null}
            <MessageBubble
              message={message}
              group={group}
              onReply={onReply}
              onOpenMedia={onOpenMedia}
            />
          </Fragment>
        );
      })}
      </div>
      {away ? (
        <Badge
          count={below}
          size="small"
          offset={[-4, 4]}
          className="jump-wrap"
        >
          <button
            type="button"
            className="jump"
            aria-label="вниз"
            onClick={jumpDown}
          >
            <ArrowDownOutlined />
          </button>
        </Badge>
      ) : null}
    </div>
  );
};

/** Один пузырь. Долгое нажатие готовит ответ. */
const MessageBubble = ({
  message,
  group,
  onReply,
  onOpenMedia,
}: {
  message: ChatMessageInterface;
  group: boolean;
  onReply: (message: ChatMessageInterface) => void;
  onOpenMedia: (
    message: ChatMessageInterface,
    attachment: AttachmentInterface,
  ) => void;
}) => {
  const timer = useRef(0);

  function press(): void {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => onReply(message), 450);
  }

  function release(): void {
    window.clearTimeout(timer.current);
  }

  return (
    <Bubble
      placement={message.own ? 'end' : 'start'}
      shape="default"
      variant="filled"
      rootClassName={message.own ? 'tg-own' : 'tg-in'}
      content={
        <span className="bubble-body">
          {group && !message.own && message.senderName ? (
            <span className="sender">{message.senderName}</span>
          ) : null}
          {message.reply ? (
            <span className="quote">
              <span>{message.reply.senderName || 'сообщение'}</span>
              {message.reply.text}
            </span>
          ) : null}
          {message.attachments.map((attachment, index) => (
            <AttachmentView
              key={`${message.id}-${index}`}
              attachment={attachment}
              onOpen={() => onOpenMedia(message, attachment)}
            />
          ))}
          {message.text ? <span className="text">{message.text}</span> : null}
          {message.keyboard?.map((row, rowIndex) => (
            <span className="keys" key={rowIndex}>
              {row.map(button =>
                button.url ? (
                  <a
                    key={button.text}
                    href={button.url}
                    target="_blank"
                    rel="noreferrer"
                  >
                    {button.text}
                  </a>
                ) : (
                  <span key={button.text}>{button.text}</span>
                ),
              )}
            </span>
          ))}
          <span className="meta">
            {message.edited ? 'изменено · ' : ''}
            {clockTime(message.time)}
            {message.own ? (
              <span className="checks">{message.read ? '✓✓' : '✓'}</span>
            ) : null}
          </span>
        </span>
      }
      styles={{
        content: {
          background: message.own ? 'var(--outgoing)' : 'var(--incoming)',
          color: 'var(--text)',
          borderRadius: message.own
            ? '16px 16px 6px 16px'
            : '16px 16px 16px 6px',
          padding: '6px 8px 4px',
        },
      }}
      onPointerDown={press}
      onPointerUp={release}
      onPointerLeave={release}
      onContextMenu={event => event.preventDefault()}
    />
  );
};

/** Вложение внутри пузыря. Файл скачивается, картинка открывается. */
const AttachmentView = ({
  attachment,
  onOpen,
}: {
  attachment: AttachmentInterface;
  onOpen: () => void;
}) => {
  if (!attachment.path) {
    return null;
  }
  if (attachment.kind === 'file') {
    return (
      <button
        type="button"
        className="file"
        onClick={() => download(attachment.path!, attachment.name)}
      >
        {attachment.name || 'Файл'}
      </button>
    );
  }
  return (
    <AuthedMedia
      path={attachment.path}
      kind={attachment.kind}
      durationMs={attachment.durationMs}
      lottie={attachment.lottie}
      poster={attachment.poster === true}
      wave={attachment.wave}
      onOpen={onOpen}
    />
  );
};

/** Скачивает файл с подписью. Картинкам это не нужно: они открываются тут же. */
async function download(path: string, name: string | null): Promise<void> {
  const url = await fetchAuthedBlob(path);
  const link = document.createElement('a');
  link.href = url;
  link.download = name || 'file';
  link.click();
  if (url.startsWith('blob:')) {
    URL.revokeObjectURL(url);
  }
}
