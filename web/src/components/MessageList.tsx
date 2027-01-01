import { RollbackOutlined } from '@ant-design/icons';
import { Bubble } from '@ant-design/x';
import { Spin } from 'antd';
import { Fragment, useEffect, useRef, useState } from 'react';

import { fetchAuthedBlob, releaseBlobUrl } from '@/api';
import { AuthedMedia } from '@/components/AuthedMedia';
import { EntityAvatar } from '@/components/Avatar';
import { MessageActionMenu } from '@/components/MessageActionMenu';
import { SearchHighlight } from '@/components/SearchHighlight';
import { isBackEdge } from '@/edgeBack';
import { clockTime, dayLabel } from '@/format';
import { ForwardAvatarKindEnum } from '@/ForwardAvatarKindEnum';
import { useThreadScroll } from '@/hooks/useThreadScroll';
import { MessageSendStateEnum } from '@/MessageSendStateEnum';
import {
  isDoubleTap,
  LONG_PRESS_CANCEL_PX,
  LONG_PRESS_MS,
  SWIPE_REPLY_PX,
  swipeArmed,
  swipeLock,
  swipeShift,
} from '@/replyGesture';
import { shouldLoadAroundForJump } from '@/search';
import { haptic } from '@/telegram';
import { countMessagesBelowSeen } from '@/threadBelowCount';

import type { MenuAnchorInterface } from '@/components/MessageActionMenu';
import type {
  AttachmentInterface,
  ChatMessageInterface,
  ForwardBlockInterface,
  MessageReactionsInterface,
} from '@/types';
import type { MouseEvent } from 'react';

const FORWARD_COLLAPSE_LINE_COUNT = 10;
const FORWARD_COLLAPSE_CHAR_COUNT = 480;

/** Кнопки, у которых свой жест: их свайп ответа не забирает. */
const SKIP_SWIPE =
  'a, input, textarea, button, .quote, .voice-play, .voice-speed, .file, .jump, .retry-send';

/** Что жест читает в момент события, а не в момент подписки. */
interface GestureBagInterface {
  items: () => ChatMessageInterface[];
  onReply: (message: ChatMessageInterface) => void;
  onMenu: (message: ChatMessageInterface, anchor: MenuAnchorInterface) => void;
  drag: { current: DragInterface | null; };
  lastTap: { current: { id: string; at: number; } | null; };
}

/**
 * Находит сообщение ряда и отдаёт его в ответ.
 *
 * @param row - Строка пузыря.
 * @param bag - Лента и колбэк.
 */
const replyFromRow = (row: HTMLElement, bag: GestureBagInterface): void => {
  const raw = row.dataset.messageId;
  if (!raw) {
    return;
  }
  const message = bag.items().find(item => item.id === raw);
  if (!message) {
    return;
  }
  haptic('medium');
  bag.onReply(message);
};

/**
 * Сдвигает пузырь и проявляет стрелку. Состояние React не трогает.
 *
 * @param row - Строка пузыря.
 * @param dx - Сдвиг пальца. Отрицательный — влево.
 * @returns Ограниченный сдвиг.
 */
const paintRow = (row: HTMLElement, dx: number): number => {
  const shift = swipeShift(dx);
  const bubble = row.querySelector('.swipe-shift');
  const icon = row.querySelector('.swipe-icon');
  if (bubble instanceof HTMLElement) {
    bubble.style.transition = 'none';
    bubble.style.transform = `translate3d(${shift}px,0,0)`;
  }
  if (icon instanceof HTMLElement) {
    const progress = Math.min(Math.abs(shift) / SWIPE_REPLY_PX, 1);
    icon.style.opacity = String(progress);
    icon.style.transform = `scale(${0.72 + 0.28 * progress})`;
  }
  return shift;
};

/**
 * Возвращает пузырь на место после жеста.
 *
 * @param row - Строка пузыря.
 */
const releaseRow = (row: HTMLElement): void => {
  const bubble = row.querySelector('.swipe-shift');
  const icon = row.querySelector('.swipe-icon');
  if (bubble instanceof HTMLElement) {
    bubble.style.transition = 'transform 160ms ease';
    bubble.style.transform = 'translate3d(0,0,0)';
    window.setTimeout(() => {
      bubble.style.transition = '';
    }, 180);
  }
  if (icon instanceof HTMLElement) {
    icon.style.opacity = '0';
  }
};

/**
 * Глотает клик после свайпа, чтобы фото не открылось следом.
 *
 * @param row - Строка пузыря.
 */
const swallowClick = (row: HTMLElement): void => {
  const swallow = (event: Event) => {
    event.preventDefault();
    event.stopPropagation();
  };
  row.addEventListener('click', swallow, { capture: true, once: true });
};

/**
 * Вешает один жест на ленту: свайп влево, долгое и двойное касание.
 *
 * @param node - Прокручиваемая лента.
 * @param bag - Сообщения и колбэк ответа.
 * @returns Снятие слушателей.
 */
const attachReplyGesture = (
  node: HTMLElement,
  bag: GestureBagInterface,
): () => void => {
  /**
   * Запоминает палец, если это пузырь, а не кнопка и не край экрана.
   *
   * @param event - Нажатие.
   */
  const begin = (event: PointerEvent): void => {
    if (event.button !== 0) {
      return;
    }
    if (!(event.target instanceof Element)) {
      return;
    }
    if (event.target.closest(SKIP_SWIPE)) {
      return;
    }
    if (document.body.classList.contains('voice-hold')) {
      return;
    }
    if (isBackEdge(event.clientX)) {
      return;
    }
    const row = event.target.closest('.swipe-row');
    if (!(row instanceof HTMLElement)) {
      return;
    }
    window.clearTimeout(bag.drag.current?.timer);
    const pointerId = event.pointerId;
    const timer = window.setTimeout(() => {
      const current = bag.drag.current;
      if (!current || current.pointerId !== pointerId || current.locked !== 'wait') {
        return;
      }
      current.fired = true;
      swallowClick(current.row);
      const raw = current.row.dataset.messageId;
      if (!raw) {
        return;
      }
      const message = bag.items().find(item => item.id === raw);
      if (!message) {
        return;
      }
      const rect = current.row.getBoundingClientRect();
      haptic('medium');
      bag.onMenu(message, {
        x: rect.left + rect.width / 2,
        y: rect.top + rect.height / 2,
      });
    }, LONG_PRESS_MS);
    bag.drag.current = {
      pointerId,
      row,
      x: event.clientX,
      y: event.clientY,
      locked: 'wait',
      shift: 0,
      armed: false,
      fired: false,
      timer,
    };
  };

  /**
   * Отличает вертикальную прокрутку от свайпа и двигает пузырь.
   *
   * @param event - Движение пальца.
   */
  const move = (event: PointerEvent): void => {
    const current = bag.drag.current;
    if (!current || current.pointerId !== event.pointerId || current.fired) {
      return;
    }
    const dx = event.clientX - current.x;
    const dy = event.clientY - current.y;
    if (current.locked === 'wait') {
      if (
        Math.abs(dx) > LONG_PRESS_CANCEL_PX
        || Math.abs(dy) > LONG_PRESS_CANCEL_PX
      ) {
        window.clearTimeout(current.timer);
      }
      const decision = swipeLock(dx, dy);
      if (decision === 'wait') {
        return;
      }
      window.clearTimeout(current.timer);
      current.locked = decision;
      if (decision !== 'reply') {
        return;
      }
      try {
        current.row.setPointerCapture(event.pointerId);
      } catch {
        // Слушатель висит на ленте, так что жест жив и без захвата.
      }
    }
    if (current.locked !== 'reply') {
      return;
    }
    const shift = paintRow(current.row, dx);
    current.shift = shift;
    const armed = swipeArmed(shift);
    if (armed && !current.armed) {
      haptic('light');
    }
    current.armed = armed;
  };

  /**
   * Отпускание: ответ, двойное касание или просто возврат пузыря.
   *
   * @param event - Отпускание или отмена.
   * @param commit - false, если жест отменила система.
   */
  const finish = (event: PointerEvent, commit: boolean): void => {
    const current = bag.drag.current;
    if (!current || current.pointerId !== event.pointerId) {
      return;
    }
    window.clearTimeout(current.timer);
    bag.drag.current = null;
    releaseRow(current.row);
    if (!commit || current.fired) {
      if (current.fired) {
        bag.lastTap.current = null;
      }
      return;
    }
    if (current.locked === 'reply' && swipeArmed(current.shift)) {
      swallowClick(current.row);
      bag.lastTap.current = null;
      replyFromRow(current.row, bag);
      return;
    }
    if (current.locked !== 'wait') {
      return;
    }
    const raw = current.row.dataset.messageId;
    const id = raw ?? '';
    const now = Date.now();
    const previous = bag.lastTap.current;
    if (previous && isDoubleTap(previous.id, previous.at, id, now)) {
      bag.lastTap.current = null;
      swallowClick(current.row);
      replyFromRow(current.row, bag);
      return;
    }
    bag.lastTap.current = { id, at: now };
  };

  const end = (event: PointerEvent) => {
    finish(event, true);
  };
  const cancel = (event: PointerEvent) => {
    finish(event, false);
  };
  node.addEventListener('pointerdown', begin);
  node.addEventListener('pointermove', move);
  node.addEventListener('pointerup', end);
  node.addEventListener('pointercancel', cancel);
  return () => {
    node.removeEventListener('pointerdown', begin);
    node.removeEventListener('pointermove', move);
    node.removeEventListener('pointerup', end);
    node.removeEventListener('pointercancel', cancel);
    window.clearTimeout(bag.drag.current?.timer);
    bag.drag.current = null;
  };
};

/** Жест одного пальца. В React его нет: кадры пишутся в transform. */
interface DragInterface {
  pointerId: number;
  row: HTMLElement;
  x: number;
  y: number;
  locked: 'wait' | 'scroll' | 'reply';
  shift: number;
  armed: boolean;
  fired: boolean;
  timer: number;
}

/** Лента: дни, пузыри, свайп влево для ответа и история вверх. */
export const MessageList = ({
  items,
  hasMore,
  loading,
  group,
  allowedReactions,
  onLoadOlder,
  onLoadAround,
  onJumpMissed,
  onReply,
  onEdit,
  onDelete,
  onPickReaction,
  onOpenMedia,
  onRetry,
  busy,
  bindJumpDown,
  onJumpVisibility,
  searchQuery,
  focusMessageId,
}: {
  items: ChatMessageInterface[];
  hasMore: boolean;
  loading: boolean;
  group: boolean;
  allowedReactions: string[];
  onLoadOlder: () => void;
  onLoadAround: (messageId: string) => void;
  onJumpMissed: () => void;
  onReply: (message: ChatMessageInterface) => void;
  onEdit: (message: ChatMessageInterface) => void;
  onDelete: (message: ChatMessageInterface) => void;
  onPickReaction: (message: ChatMessageInterface, emoji: string) => void;
  onOpenMedia: (
    message: ChatMessageInterface,
    attachment: AttachmentInterface,
  ) => void;
  onRetry: (pendingId: string) => void;
  busy: boolean;
  /** Передаёт экрану функцию прыжка вниз. */
  bindJumpDown?: (jump: () => void) => void;
  /** Сообщает экрану, показывать ли кнопку «вниз» и счётчик. */
  onJumpVisibility?: (away: boolean, below: number) => void;
  /** Запрос поиска в этом чате: совпадения подсвечиваются. */
  searchQuery?: string;
  /** Сообщение, к которому нужно прокрутить ленту. */
  focusMessageId?: string | null;
}) => {
  const [away, setAway] = useState(false);
  const [below, setBelow] = useState(0);
  const seenNewestId = useRef<string | null>(null);
  const itemsRef = useRef(items);
  const drag = useRef<DragInterface | null>(null);
  const lastTap = useRef<{ id: string; at: number; } | null>(null);
  const jumpId = useRef<string | null>(null);
  const aroundAsked = useRef<string | null>(null);
  const loadAroundRef = useRef(onLoadAround);
  const jumpMissedRef = useRef(onJumpMissed);
  loadAroundRef.current = onLoadAround;
  jumpMissedRef.current = onJumpMissed;
  const onReplyRef = useRef(onReply);
  const loadOlderRef = useRef(onLoadOlder);
  const finePointer = useRef(
    typeof window !== 'undefined'
      && window.matchMedia('(pointer: fine)').matches,
  );
  const [menu, setMenu] = useState<{
    message: ChatMessageInterface;
    anchor: MenuAnchorInterface;
  } | null>(null);
  const revealRef = useRef<() => void>(() => undefined);
  itemsRef.current = items;
  onReplyRef.current = onReply;
  loadOlderRef.current = onLoadOlder;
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
  const jumpDownRef = useRef(jumpDown);
  jumpDownRef.current = jumpDown;

  const tailId = items.length > 0 ? items[items.length - 1].id : null;

  useEffect(() => {
    if (stick.current) {
      seenNewestId.current = tailId;
      setBelow(0);
      return;
    }
    setBelow(countMessagesBelowSeen(items, seenNewestId.current));
  }, [items, tailId]);

  useEffect(() => {
    bindJumpDown?.(jumpDown);
  }, [bindJumpDown, jumpDown]);

  useEffect(() => {
    onJumpVisibility?.(away, below);
  }, [away, below, onJumpVisibility]);

  useEffect(() => {
    return () => {
      onJumpVisibility?.(false, 0);
    };
  }, [onJumpVisibility]);

  revealRef.current = () => {
    const id = jumpId.current;
    if (id === null) {
      return;
    }
    const node = body.current?.querySelector(`[data-message-id="${id}"]`);
    if (node instanceof HTMLElement) {
      jumpId.current = null;
      stick.current = false;
      node.scrollIntoView({ block: 'center' });
      const mark = node.querySelector('.tg-own, .tg-in');
      const target = mark instanceof HTMLElement ? mark : node;
      target.classList.remove('flash');
      requestAnimationFrame(() => {
        target.classList.add('flash');
        window.setTimeout(() => target.classList.remove('flash'), 1100);
      });
      return;
    }
    if (loading) {
      return;
    }
    if (shouldLoadAroundForJump(false, aroundAsked.current === id)) {
      aroundAsked.current = id;
      loadAroundRef.current(id);
      return;
    }
    jumpId.current = null;
    jumpMissedRef.current();
  };

  useEffect(() => {
    const node = box.current;
    if (!node) {
      return;
    }
    return attachReplyGesture(node, {
      items: () => itemsRef.current,
      onReply: message => {
        onReplyRef.current(message);
        jumpDownRef.current();
      },
      onMenu: (message, anchor) => {
        setMenu({ message, anchor });
      },
      drag,
      lastTap,
    });
  }, [box]);

  useEffect(() => {
    revealRef.current();
  }, [items, loading, hasMore]);

  /**
   * Просит доскроллить к сообщению, подгружая старые страницы, пока его нет.
   *
   * @param id - id исходного сообщения или null.
   */
  const jumpTo = (id: string | null): void => {
    if (id === null || id === undefined) {
      return;
    }
    jumpId.current = id;
    aroundAsked.current = null;
    stick.current = false;
    revealRef.current();
  };

  useEffect(() => {
    if (
      focusMessageId === null ||
      focusMessageId === undefined ||
      focusMessageId === ''
    ) {
      return;
    }
    jumpId.current = focusMessageId;
    aroundAsked.current = null;
    stick.current = false;
    revealRef.current();
  }, [focusMessageId]);

  return (
    <div
      className="thread"
      ref={box}
      onScroll={() => {
        onScroll();
        const sitting = stick.current;
        setAway(!sitting);
        if (sitting) {
          const list = itemsRef.current;
          const newest = list.length > 0 ? list[list.length - 1].id : null;
          seenNewestId.current = newest;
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
              finePointer={finePointer.current}
              searchQuery={searchQuery ?? ''}
              onContextMenu={(event, rowMessage) => {
                if (!finePointer.current) {
                  return;
                }
                event.preventDefault();
                haptic('medium');
                setMenu({
                  message: rowMessage,
                  anchor: { x: event.clientX, y: event.clientY },
                });
              }}
              onJump={jumpTo}
              onOpenMedia={onOpenMedia}
              onChipPick={emoji => onPickReaction(message, emoji)}
              onRetry={onRetry}
              busy={busy}
            />
          </Fragment>
        );
      })}
      </div>
      {menu ? (
        <MessageActionMenu
          message={menu.message}
          anchor={menu.anchor}
          allowed={allowedReactions}
          onPick={emoji => {
            onPickReaction(menu.message, emoji);
            setMenu(null);
          }}
          onReply={() => {
            onReplyRef.current(menu.message);
            jumpDownRef.current();
          }}
          onEdit={() => {
            onEdit(menu.message);
            jumpDownRef.current();
          }}
          onDelete={() => {
            onDelete(menu.message);
          }}
          onClose={() => setMenu(null)}
        />
      ) : null}
    </div>
  );
};

/** Один пузырь. Ответ готовит жест ленты, цитата ведёт к исходной строке. */
const MessageBubble = ({
  message,
  group,
  follows,
  kind,
  finePointer,
  searchQuery,
  onContextMenu,
  onJump,
  onOpenMedia,
  onChipPick,
  onRetry,
  busy,
}: {
  message: ChatMessageInterface;
  group: boolean;
  follows: boolean;
  kind: string;
  finePointer: boolean;
  searchQuery: string;
  onContextMenu: (
    event: MouseEvent,
    message: ChatMessageInterface,
  ) => void;
  onJump: (id: string | null) => void;
  onOpenMedia: (
    message: ChatMessageInterface,
    attachment: AttachmentInterface,
  ) => void;
  onChipPick: (emoji: string) => void;
  onRetry: (pendingId: string) => void;
  busy: boolean;
}) => {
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
        data-message-id={message.id}
      >
        {searchQuery ? (
          <SearchHighlight text={message.text} query={searchQuery} />
        ) : (
          message.text
        )}
      </p>
    );
  }
  const timeOnMedia =
    shell === 'media'
    && message.text === ''
    && forwardTextOf(message.forward) === '';
  const stamp = (
    <span className={timeOnMedia ? 'meta on-media' : 'meta'}>
      {message.edited ? 'изменено · ' : ''}
      {clockTime(message.time)}
      {message.own ? (
        <SendMarks
          sendState={message.sendState}
          read={message.read === true}
          pendingId={message.id}
          onRetry={onRetry}
          busy={busy}
        />
      ) : null}
    </span>
  );

  const bubble = (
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
            <QuoteBlock reply={message.reply} onJump={onJump} />
          ) : null}
          {message.forward ? (
            <ForwardBlock
              block={message.forward}
              onOpenMedia={attachment => onOpenMedia(message, attachment)}
            />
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
          {message.text ? (
            <span className="text">
              {searchQuery ? (
                <SearchHighlight text={message.text} query={searchQuery} />
              ) : (
                message.text
              )}
            </span>
          ) : null}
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
          {!timeOnMedia || message.reactions.chips.length > 0 ? (
            <span
              className={
                shell === 'media'
                  ? 'bubble-footer media-footer'
                  : 'bubble-footer'
              }
            >
              <ReactionChips
                reactions={message.reactions}
                own={message.own}
                onPick={onChipPick}
              />
              {timeOnMedia ? null : stamp}
            </span>
          ) : null}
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
    />
  );

  return (
    <div
      className="swipe-row"
      data-message-id={message.id}
      onContextMenu={event => {
        if (!finePointer) {
          event.preventDefault();
          return;
        }
        onContextMenu(event, message);
      }}
    >
      <span className="swipe-icon" aria-hidden="true">
        <RollbackOutlined />
      </span>
      <div className="swipe-shift">{bubble}</div>
    </div>
  );
};

/**
 * Ряд pills с реакциями внутри пузыря.
 *
 * @param props - Состояние и колбэк выбора.
 * @returns Строка чипов или null.
 */
const ReactionChips = ({
  reactions,
  own,
  onPick,
}: {
  reactions: MessageReactionsInterface;
  own: boolean;
  onPick: (emoji: string) => void;
}) => {
  if (reactions.chips.length === 0) {
    return null;
  }
  return (
    <span className="reaction-row">
      {reactions.chips.map(chip => (
        <button
          key={chip.emoji}
          type="button"
          className={
            reactions.mine === chip.emoji
              ? `reaction-chip mine${own ? ' outgoing' : ' incoming'}`
              : `reaction-chip${own ? ' outgoing' : ' incoming'}`
          }
          onClick={event => {
            event.stopPropagation();
            haptic('selection');
            onPick(chip.emoji);
          }}
        >
          <span className="reaction-chip-emoji">{chip.emoji}</span>
          <ReactionChipTail chip={chip} own={own} />
        </button>
      ))}
    </span>
  );
};

/**
 * Счётчик или до трёх аватаров реагировавших.
 *
 * @param props - Один chip и сторона пузыря.
 * @returns Хвост pill.
 */
const ReactionChipTail = ({
  chip,
  own,
}: {
  chip: MessageReactionsInterface['chips'][number];
  own: boolean;
}) => {
  const ids = chip.userIds ?? [];
  const showAvatars = chip.count <= 3 && ids.length > 0;
  if (!showAvatars) {
    return <span className="reaction-chip-count">{chip.count}</span>;
  }
  const visible = ids.slice(0, Math.min(3, chip.count));
  return (
    <span className={`reaction-actors${own ? ' outgoing' : ' incoming'}`}>
      {visible.map(userId => (
        <EntityAvatar
          key={userId}
          kind="user"
          entityId={userId}
          title={userId}
          hasAvatar={true}
          version="0"
          size={18}
        />
      ))}
    </span>
  );
};

/** Пересланное сообщение целиком, как в Telegram. */
const ForwardBlock = ({
  block,
  onOpenMedia,
}: {
  block: ForwardBlockInterface;
  onOpenMedia: (attachment: AttachmentInterface) => void;
}) => (
  <span className="forward">
    <ForwardHeader block={block} />
    <span className="forward-body">
      {block.nested ? (
        <ForwardBlock block={block.nested} onOpenMedia={onOpenMedia} />
      ) : null}
      {block.attachments.length > 0 ? (
        <span className="forward-media">
          {block.attachments.map((attachment, index) => (
            <AttachmentView
              key={`f-${block.sourceAvatarId ?? 'x'}-${index}`}
              attachment={attachment}
              onOpen={() => onOpenMedia(attachment)}
            />
          ))}
        </span>
      ) : null}
      {block.text ? <CollapsibleText text={block.text} /> : null}
      {!block.text && block.attachments.length === 0 && !block.nested ? (
        <span className="text forward-text forward-empty">Сообщение</span>
      ) : null}
    </span>
  </span>
);

/** Шапка пересылки: круглый аватар и «Переслано от …». */
const ForwardHeader = ({ block }: { block: ForwardBlockInterface; }) => {
  const label =
    block.sourceName !== null && block.sourceName !== ''
      ? `Переслано от ${block.sourceName}`
      : 'Переслано';
  const avatarKind =
    block.sourceAvatarKind === ForwardAvatarKindEnum.CHAT
      ? 'chat'
      : block.sourceAvatarKind === ForwardAvatarKindEnum.USER
        ? 'user'
        : null;
  const avatarId = block.sourceAvatarId;
  const avatarTitle =
    block.sourceAvatarTitle !== ''
      ? block.sourceAvatarTitle
      : block.sourceName ?? '?';
  return (
    <span className="forward-header">
      {avatarKind !== null && avatarId !== null ? (
        <EntityAvatar
          kind={avatarKind}
          entityId={avatarId}
          title={avatarTitle}
          hasAvatar={block.sourceHasAvatar}
          version={block.sourceAvatarVersion}
          size={20}
        />
      ) : null}
      <span className="forward-header-copy">{label}</span>
    </span>
  );
};

/** Длинный текст пересылки сворачивается с кнопкой «Читать далее». */
const CollapsibleText = ({ text }: { text: string; }) => {
  const [expanded, setExpanded] = useState(false);
  const needsCollapse =
    text.split('\n').length > FORWARD_COLLAPSE_LINE_COUNT
    || text.length > FORWARD_COLLAPSE_CHAR_COUNT;
  if (!needsCollapse) {
    return <span className="text forward-text">{text}</span>;
  }
  return (
    <span className="forward-text-wrap">
      <span
        className={
          expanded ? 'text forward-text' : 'text forward-text forward-text-clamped'
        }
      >
        {text}
      </span>
      <button
        type="button"
        className="forward-expand"
        onClick={() => setExpanded(value => !value)}
      >
        {expanded ? 'Свернуть' : 'Читать далее'}
      </button>
    </span>
  );
};

/** Цитата в пузыре. Нажатие открывает исходное сообщение. */
const QuoteBlock = ({
  reply,
  onJump,
}: {
  reply: NonNullable<ChatMessageInterface['reply']>;
  onJump: (id: string | null) => void;
}) => {
  const author = reply.senderName || 'Сообщение';
  const body = (
    <>
      <span className="quote-author">{author}</span>
      <span className="quote-text">{reply.text}</span>
    </>
  );
  if (reply.messageId === null || reply.messageId === undefined) {
    return <span className="quote">{body}</span>;
  }
  const id = reply.messageId;
  return (
    <button type="button" className="quote" onClick={() => onJump(id)}>
      {body}
    </button>
  );
};

/**
 * Служебная строка без отправителя, иначе вид первого вложения или текст.
 *
 * @param message - Сообщение ленты.
 * @returns Метка для вёрстки и проверки выравнивания.
 */
const kindOf = (message: ChatMessageInterface): string => {
  const attachments = attachmentsOf(message);
  if (message.senderId === null && attachments.length === 0) {
    return 'service';
  }
  const attachment = attachments[0];
  if (attachment) {
    return attachment.kind === 'audio' ? 'voice' : attachment.kind;
  }
  if (message.reply) {
    return 'reply';
  }
  if (message.forward) {
    return 'forward';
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
  const kinds = attachmentsOf(message).map(({ kind }) => kind);
  const hasOwnText = message.text !== '';
  const forwardText = forwardTextOf(message.forward);
  if (
    !hasOwnText &&
    forwardText === '' &&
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
 * Все вложения пузыря, включая пересланные уровни.
 *
 * @param message - Сообщение ленты.
 * @returns Плоский список вложений.
 */
const attachmentsOf = (message: ChatMessageInterface): AttachmentInterface[] => {
  const nested: AttachmentInterface[] = [];
  const walk = (block: ForwardBlockInterface | null): void => {
    if (block === null) {
      return;
    }
    nested.push(...block.attachments);
    walk(block.nested);
  };
  walk(message.forward);
  return [...nested, ...message.attachments];
};

/**
 * Текст всех уровней пересылки для выбора оболочки пузыря.
 *
 * @param block - Корневой блок пересылки.
 * @returns Склеенный текст или пустая строка.
 */
const forwardTextOf = (block: ForwardBlockInterface | null): string => {
  if (block === null) {
    return '';
  }
  const parts = [block.text];
  if (block.nested) {
    parts.push(forwardTextOf(block.nested));
  }
  return parts.filter(part => part !== '').join('\n');
};

/**
 * Часы, пока сообщение ждёт MAX, ошибка с повтором или обычные галочки.
 *
 * @param sendState - Ожидание или сбой. Пусто — сервер уже принял.
 * @param read - Вторая галочка, если собеседник прочитал.
 * @param pendingId - id пузыря для повтора.
 * @param onRetry - Повторная отправка.
 * @param busy - Пока идёт отправка, кнопка повтора неактивна.
 * @returns Метка статуса своего сообщения.
 */
const SendMarks = ({
  sendState,
  read,
  pendingId,
  onRetry,
  busy,
}: {
  sendState?: MessageSendStateEnum;
  read: boolean;
  pendingId: string;
  onRetry: (pendingId: string) => void;
  busy: boolean;
}) => {
  if (sendState === MessageSendStateEnum.PENDING) {
    return <PendingClock />;
  }
  if (sendState === MessageSendStateEnum.FAILED) {
    return (
      <button
        type="button"
        className="retry-send"
        aria-label="отправить ещё раз"
        disabled={busy}
        onClick={() => {
          if (busy) {
            return;
          }
          onRetry(pendingId);
        }}
      >
        !
      </button>
    );
  }
  return <ReadMarks read={read} />;
};

/**
 * Часы на пузыре, пока сервер ждёт сессию MAX.
 *
 * @returns SVG часов.
 */
const PendingClock = () => (
  <svg className="pending-clock" viewBox="0 0 12 12" aria-hidden="true">
    <circle cx="6" cy="6" r="4.4" />
    <polyline points="6,3.4 6,6.2 8.1,7.4" />
  </svg>
);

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
    if (
      attachment.kind === 'poll' ||
      attachment.kind === 'contact' ||
      attachment.kind === 'share' ||
      attachment.kind === 'call'
    ) {
      const fallback =
        attachment.kind === 'poll'
          ? 'Опрос'
          : attachment.kind === 'contact'
            ? 'Контакт'
            : attachment.kind === 'share'
              ? 'Ссылка'
              : 'Звонок';
      return <span className="file">{attachment.name || fallback}</span>;
    }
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
const download = async (path: string, name: string | null): Promise<void> => {
  const url = await fetchAuthedBlob(path);
  const link = document.createElement('a');
  link.href = url;
  link.download = name || 'file';
  link.click();
  releaseBlobUrl(url);
};
