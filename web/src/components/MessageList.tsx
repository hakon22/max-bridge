import { ArrowDownOutlined } from '@ant-design/icons';
import { Bubble } from '@ant-design/x';
import { Badge, Spin } from 'antd';
import { Fragment, useEffect, useRef, useState } from 'react';

import { fetchAuthedBlob, releaseBlobUrl } from '@/api';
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
      {loading ? (
        <div className="older">
          <Spin size="small" />
        </div>
      ) : null}
      {items.map((message, index) => {
        const previous = items[index - 1];
        const showDay =
          previous === undefined ||
          dayLabel(previous.time) !== dayLabel(message.time);
        const follows =
          previous !== undefined &&
          !showDay &&
          previous.own === message.own &&
          previous.senderId === message.senderId;
        return (
          <Fragment key={message.id}>
            {showDay ? <p className="day">{dayLabel(message.time)}</p> : null}
            <MessageBubble
              message={message}
              group={group}
              follows={follows}
              kind={kindOf(message)}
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
  follows,
  kind,
  onReply,
  onOpenMedia,
}: {
  message: ChatMessageInterface;
  group: boolean;
  follows: boolean;
  kind: string;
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

  const shell = shellOf(message);
  const side = kind === 'service' ? 'service' : message.own ? 'own' : 'in';
  const place = follows ? 'same' : 'break';
  if (kind === 'service') {
    return (
      <p
        className={`service ${follows ? 'msg-follow' : 'msg-break'}`}
        data-kind="service"
        data-side="service"
        data-follow={place}
      >
        {message.text}
      </p>
    );
  }
  const timeOnMedia = shell === 'media' && message.text === '';
  const stamp = (
    <span className={timeOnMedia ? 'meta on-media' : 'meta'}>
      {message.edited ? 'изменено · ' : ''}
      {clockTime(message.time)}
      {message.own ? <ReadMarks read={message.read === true} /> : null}
    </span>
  );

  return (
    <Bubble
      placement={message.own ? 'end' : 'start'}
      shape="default"
      variant={shell === 'sticker' ? 'borderless' : 'filled'}
      rootClassName={`${message.own ? 'tg-own' : 'tg-in'} ${follows ? 'msg-follow' : 'msg-break'}${shell === 'sticker' ? ' tg-sticker' : ''}${shell === 'media' ? ' tg-media' : ''}`}
      classNames={{
        content:
          shell === 'media'
            ? 'shell-media'
            : shell === 'sticker'
              ? 'shell-sticker'
              : 'shell-text',
      }}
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
          <span className={shell === 'media' ? 'media-frame' : 'stack'}>
            {message.attachments.map((attachment, index) => (
              <AttachmentView
                key={`${message.id}-${index}`}
                attachment={attachment}
                onOpen={() => onOpenMedia(message, attachment)}
              />
            ))}
            {timeOnMedia ? stamp : null}
          </span>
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
          {timeOnMedia ? null : stamp}
        </span>
      }
      styles={{
        content: {
          background:
            shell === 'sticker'
              ? 'transparent'
              : message.own
                ? 'var(--outgoing)'
                : 'var(--incoming)',
          color: 'var(--text)',
          borderRadius:
            shell === 'sticker'
              ? 0
              : message.own
                ? '16px 16px 6px 16px'
                : '16px 16px 16px 6px',
          padding: shell === 'text' ? '6px 8px 4px' : 0,
          minHeight: 0,
          overflow: 'hidden',
          boxShadow: shell === 'sticker' ? 'none' : undefined,
        },
      }}
      data-kind={kind}
      data-side={side}
      data-follow={place}
      onPointerDown={press}
      onPointerUp={release}
      onPointerLeave={release}
      onContextMenu={event => event.preventDefault()}
    />
  );
};

/**
 * Служебная строка без отправителя, иначе вид первого вложения или текст.
 *
 * @param message - Сообщение ленты.
 * @returns Метка для вёрстки и проверки выравнивания.
 */
const kindOf = (message: ChatMessageInterface): string => {
  if (message.senderId === null && message.attachments.length === 0) {
    return 'service';
  }
  const attachment = message.attachments[0];
  if (attachment) {
    return attachment.kind === 'audio' ? 'voice' : attachment.kind;
  }
  if (message.reply) {
    return 'reply';
  }
  return 'text';
};

/**
 * Текст остаётся в пузыре. Фото и видео — в край, стикер без подложки.
 *
 * @param message - Сообщение ленты.
 * @returns Вид оболочки.
 */
const shellOf = (
  message: ChatMessageInterface,
): 'text' | 'media' | 'sticker' => {
  const kinds = message.attachments.map(({ kind }) => kind);
  if (
    message.text === '' &&
    message.reply === null &&
    kinds.length > 0 &&
    kinds.every(kind => kind === 'sticker')
  ) {
    return 'sticker';
  }
  if (kinds.some(kind => kind === 'photo' || kind === 'video')) {
    return 'media';
  }
  return 'text';
};

/**
 * Одна или две галочки вплотную, без зазора между символами.
 *
 * @param read - Вторая галочка, если собеседник прочитал.
 */
const ReadMarks = ({ read }: { read: boolean; }) => (
  <svg className="checks" viewBox="0 0 18 12" aria-hidden="true">
    {read ? (
      <>
        <polyline points="1,6.2 4.1,9.2 8.2,3.2" />
        <polyline points="6.2,6.2 9.3,9.2 16.2,2.4" />
      </>
    ) : (
      <polyline points="2.2,6.2 5.4,9.4 13.2,2.2" />
    )}
  </svg>
);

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
      width={attachment.width}
      height={attachment.height}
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
  releaseBlobUrl(url);
}
