import {
  AudioOutlined,
  CheckOutlined,
  CloseOutlined,
  DeleteOutlined,
  PaperClipOutlined,
  SendOutlined,
} from '@ant-design/icons';
import { Attachments, Sender } from '@ant-design/x';
import { Button } from 'antd';
import {
  lazy,
  Suspense,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ComponentRef,
  type PointerEvent,
  type ReactNode,
} from 'react';

import { warmAudio } from '@/audio';
import { beginEditTap, failEditTap, noteEditTap, succeedEditTap } from '@/clientLog';
import { durationLabel } from '@/format';
import { useVoiceRecorder } from '@/hooks/useVoiceRecorder';
import {
  armComposerTap,
  cancelComposerTap,
  clickComposerTap,
  composerTapNode,
  composerTapReleaseReason,
  noteComposerTapMove,
  noteComposerTapPoint,
  rejectComposerTap,
  releaseComposerTap,
} from '@/messageEdit';
import { replyAuthor, snippetOf } from '@/replyGesture';
import { haptic, holdVerticalSwipes, setClosingConfirmation } from '@/telegram';
import { interruptedGesture, logGesture } from '@/voiceLog';

import type { ComposerTapInterface } from '@/messageEdit';
import type { ChatMessageInterface } from '@/types';
import type { AttachmentsProps } from '@ant-design/x';
import type { UploadFile } from 'antd';

const EmojiPicker = lazy(() => import('emoji-picker-react'));
const REPLY_EXIT_MS = 180;

/** Жест микрофона. Живёт в ref, чтобы перерисовка не сбрасывала запись. */
interface GestureInterface {
  pointerId: number;
  phase: 'pending' | 'arming' | 'recording' | 'locked' | 'dead';
  released: boolean;
}

const emojiCategories = [
  { category: 'suggested', name: 'Частые' },
  { category: 'smileys_people', name: 'Смайлы' },
  { category: 'animals_nature', name: 'Животные' },
  { category: 'food_drink', name: 'Еда' },
  { category: 'travel_places', name: 'Места' },
  { category: 'activities', name: 'Занятия' },
  { category: 'objects', name: 'Предметы' },
  { category: 'symbols', name: 'Символы' },
  { category: 'flags', name: 'Флаги' },
] as const;

/** Поле ввода: текст, эмодзи, одна скрепка и голосовые. */
export const Composer = ({
  reply,
  editing,
  busy,
  onCancelReply,
  onCancelEdit,
  onSend,
  onEditBlocked,
  bindFocus,
  jumpControl,
}: {
  reply: ChatMessageInterface | null;
  editing: ChatMessageInterface | null;
  busy: boolean;
  onCancelReply: () => void;
  onCancelEdit: () => void;
  onEditBlocked: (message: string) => void;
  bindFocus?: (focus: () => void) => void;
  jumpControl: ReactNode;
  onSend: (
    text: string,
    files: File[],
    voice: { blob: Blob; durationMs: number; } | null,
  ) => void;
}) => {
  const [text, setText] = useState('');
  const [files, setFiles] = useState<UploadFile[]>([]);
  const [emoji, setEmoji] = useState(false);
  const [notice, setNotice] = useState('');
  const [lastReply, setLastReply] = useState(reply);
  const [lastEdit, setLastEdit] = useState(editing);
  const wasEditing = useRef(false);
  const voice = useVoiceRecorder();
  const [locked, setLocked] = useState(false);
  const [finger, setFinger] = useState(false);
  const root = useRef<HTMLElement>(null);
  const attach = useRef<ComponentRef<typeof Attachments>>(null);
  const sender = useRef<ComponentRef<typeof Sender>>(null);
  const noticeTimer = useRef(0);
  const gesture = useRef<GestureInterface | null>(null);
  const micCleanup = useRef<(() => void) | null>(null);
  const editTap = useRef<ComposerTapInterface>({
    armed: false,
    handled: false,
    startX: 0,
    startY: 0,
    travel: 0,
  });
  const cancelTap = useRef<ComposerTapInterface>({
    armed: false,
    handled: false,
    startX: 0,
    startY: 0,
    travel: 0,
  });
  const cancelButton = useRef<HTMLButtonElement>(null);
  const submitRef = useRef<() => void>(() => undefined);
  const cancelEditRef = useRef(onCancelEdit);
  const editBlockedRef = useRef(onEditBlocked);
  cancelEditRef.current = onCancelEdit;
  editBlockedRef.current = onEditBlocked;

  if (reply && reply !== lastReply) {
    setLastReply(reply);
  }
  if (editing && editing !== lastEdit) {
    setLastEdit(editing);
  }

  useEffect(() => {
    if (reply || !lastReply) {
      return;
    }
    // Убираем текст закрытой цитаты после сворачивания панели.
    const timeout = window.setTimeout(() => setLastReply(null), REPLY_EXIT_MS);
    return () => window.clearTimeout(timeout);
  }, [reply, lastReply]);

  useEffect(() => {
    if (editing || !lastEdit) {
      return;
    }
    const timeout = window.setTimeout(() => setLastEdit(null), REPLY_EXIT_MS);
    return () => window.clearTimeout(timeout);
  }, [editing, lastEdit]);

  useEffect(() => {
    if (editing) {
      wasEditing.current = true;
      setText(editing.text);
      setFiles([]);
      setEmoji(false);
      return;
    }
    if (!wasEditing.current) {
      return;
    }
    wasEditing.current = false;
    setText('');
  }, [editing]);

  useEffect(() => () => window.clearTimeout(noticeTimer.current), []);

  useEffect(() => {
    if (!editing) {
      return;
    }
    const saveNode = root.current?.querySelector('button[aria-label="сохранить"]') ?? null;
    const cancelNode = cancelButton.current;
    const pointOf = (event: Event): { x: number; y: number; } | null => {
      if (!(event instanceof TouchEvent)) {
        return null;
      }
      const touch = event.changedTouches[0] ?? event.touches[0];
      if (!touch) {
        return null;
      }
      return { x: touch.clientX, y: touch.clientY };
    };
    const stillOn = (
      node: HTMLElement,
      tap: ComposerTapInterface,
      point: { x: number; y: number; },
    ): string => {
      const hit = document.elementFromPoint(point.x, point.y);
      const hitInside = hit instanceof Node && node.contains(hit);
      return composerTapReleaseReason(
        tap,
        point.x,
        point.y,
        node.getBoundingClientRect(),
        hitInside,
      );
    };
    const holdSave = (event: Event) => {
      armComposerTap(
        event,
        document.activeElement === sender.current?.inputElement,
        editTap.current,
      );
      const point = pointOf(event);
      if (point) {
        noteComposerTapPoint(editTap.current, point.x, point.y);
      }
      beginEditTap();
      noteEditTap('touchstart save');
    };
    const moveSave = (event: Event) => {
      const point = pointOf(event);
      if (point) {
        noteComposerTapMove(editTap.current, point.x, point.y);
      }
    };
    const liftSave = (event: Event) => {
      const point = pointOf(event);
      const reason = !(saveNode instanceof HTMLElement)
        ? 'NODE'
        : !point
          ? 'POINT'
          : stillOn(saveNode, editTap.current, point);
      if (reason !== 'OK') {
        if (!editTap.current.handled) {
          editBlockedRef.current('Не удалось сохранить правку.');
        }
        noteEditTap(`touchend reject ${reason}`);
        rejectComposerTap(editTap.current);
        failEditTap();
        return;
      }
      noteEditTap('touchend save');
      releaseComposerTap(editTap.current, () => submitRef.current());
    };
    const dropSave = (): void => {
      if (editTap.current.armed && !editTap.current.handled) {
        editBlockedRef.current('Сохранение правки прервалось.');
      }
      noteEditTap('touchcancel save');
      cancelComposerTap(editTap.current);
      failEditTap();
    };
    const holdCancel = (event: Event) => {
      armComposerTap(
        event,
        document.activeElement === sender.current?.inputElement,
        cancelTap.current,
      );
      const point = pointOf(event);
      if (point) {
        noteComposerTapPoint(cancelTap.current, point.x, point.y);
      }
      beginEditTap();
      noteEditTap('touchstart cancel');
    };
    const moveCancel = (event: Event) => {
      const point = pointOf(event);
      if (point) {
        noteComposerTapMove(cancelTap.current, point.x, point.y);
      }
    };
    const liftCancel = (event: Event) => {
      const point = pointOf(event);
      const reason = !cancelNode
        ? 'NODE'
        : !point
          ? 'POINT'
          : stillOn(cancelNode, cancelTap.current, point);
      if (reason !== 'OK') {
        if (!cancelTap.current.handled) {
          editBlockedRef.current('Не удалось отменить правку.');
        }
        noteEditTap(`touchend cancel reject ${reason}`);
        rejectComposerTap(cancelTap.current);
        failEditTap();
        return;
      }
      releaseComposerTap(cancelTap.current, () => {
        succeedEditTap();
        cancelEditRef.current();
      });
    };
    const dropCancel = (): void => {
      if (cancelTap.current.armed && !cancelTap.current.handled) {
        editBlockedRef.current('Отмена правки прервалась.');
      }
      noteEditTap('touchcancel cancel');
      cancelComposerTap(cancelTap.current);
      failEditTap();
    };
    if (saveNode instanceof HTMLElement) {
      saveNode.addEventListener('touchstart', holdSave, { passive: false });
      saveNode.addEventListener('touchmove', moveSave);
      saveNode.addEventListener('touchend', liftSave);
      saveNode.addEventListener('touchcancel', dropSave);
    }
    if (cancelNode) {
      cancelNode.addEventListener('touchstart', holdCancel, { passive: false });
      cancelNode.addEventListener('touchmove', moveCancel);
      cancelNode.addEventListener('touchend', liftCancel);
      cancelNode.addEventListener('touchcancel', dropCancel);
    }
    return () => {
      if (saveNode instanceof HTMLElement) {
        saveNode.removeEventListener('touchstart', holdSave);
        saveNode.removeEventListener('touchmove', moveSave);
        saveNode.removeEventListener('touchend', liftSave);
        saveNode.removeEventListener('touchcancel', dropSave);
      }
      if (cancelNode) {
        cancelNode.removeEventListener('touchstart', holdCancel);
        cancelNode.removeEventListener('touchmove', moveCancel);
        cancelNode.removeEventListener('touchend', liftCancel);
        cancelNode.removeEventListener('touchcancel', dropCancel);
      }
    };
  }, [editing]);

  useLayoutEffect(() => {
    const node = root.current;
    const screen = node?.closest<HTMLElement>('.chat-screen');
    if (!node || !screen) {
      return;
    }

    let inset = 0;
    /** Синхронизирует отступ ленты с фактической высотой панели ввода. */
    const syncInset = (): void => {
      const height = node.offsetHeight;
      if (height > 0 && height !== inset) {
        inset = height;
        screen.style.setProperty('--chat-composer-inset', `${height}px`);
      }
    };
    syncInset();
    if (typeof ResizeObserver === 'undefined') {
      return;
    }
    const observer = new ResizeObserver(syncInset);
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    if (!bindFocus) {
      return;
    }
    bindFocus(() => {
      sender.current?.focus();
    });
  }, [bindFocus]);

  useEffect(() => {
    const rows = interruptedGesture();
    if (rows.length === 0) {
      return;
    }
    setNotice('Запись оборвалась: страница перезапустилась во время жеста.');
    noticeTimer.current = window.setTimeout(() => setNotice(''), 4000);
  }, []);

  useEffect(() => {
    setClosingConfirmation(voice.recording);
    document.body.classList.toggle('voice-hold', voice.recording);
    return () => {
      document.body.classList.remove('voice-hold');
      setClosingConfirmation(false);
    };
  }, [voice.recording]);

  useEffect(() => {
    if (!finger && !voice.recording) {
      return;
    }
    const block = (event: TouchEvent) => {
      if (event.type === 'touchstart') {
        const target = event.target;
        if (
          target instanceof Element &&
          target.closest('button, a, input, textarea')
        ) {
          return;
        }
      }
      if (event.cancelable) {
        event.preventDefault();
      }
    };
    document.addEventListener('touchstart', block, { capture: true, passive: false });
    document.addEventListener('touchmove', block, { capture: true, passive: false });
    return () => {
      document.removeEventListener('touchstart', block, true);
      document.removeEventListener('touchmove', block, true);
    };
  }, [finger, voice.recording]);

  /**
   * Забирает жест микрофона ещё на touchstart.
   * Иначе клиент решает, что это прокрутка, и закрывает страницу.
   *
   * @param node - Кнопка микрофона или null, когда её уже нет.
   */
  const bindMic = (node: HTMLButtonElement | null): void => {
    micCleanup.current?.();
    micCleanup.current = null;
    if (!node) {
      return;
    }
    const block = (event: TouchEvent) => {
      if (event.cancelable) {
        event.preventDefault();
      }
    };
    node.addEventListener('touchstart', block, { passive: false });
    node.addEventListener('touchmove', block, { passive: false });
    micCleanup.current = () => {
      node.removeEventListener('touchstart', block);
      node.removeEventListener('touchmove', block);
    };
  };

  const flash = (message: string, holdMs = 2500): void => {
    setNotice(message);
    window.clearTimeout(noticeTimer.current);
    noticeTimer.current = window.setTimeout(() => setNotice(''), holdMs);
  };

  const onFiles: AttachmentsProps['onChange'] = info => {
    setFiles(info.fileList);
  };

  const record = async (): Promise<boolean> => {
    haptic('medium');
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
      flash(
        'Микрофон в Telegram на iPhone доступен только по HTTPS. Разрешите его в настройках Telegram.',
        6000,
      );
      return false;
    }
    const ok = await voice.start();
    if (!ok) {
      flash(
        'Микрофон не разрешён. В настройках Telegram включите доступ к микрофону и откройте чаты снова.',
        6000,
      );
    }
    return ok;
  };

  /**
   * Короткое нажатие только показывает подсказку.
   * Удержание пишет, отпуск отправляет, влево отменяет, вверх закрепляет.
   * Указатель захватывается кнопкой, чтобы жест не ушёл наружу.
   *
   * @param event - Нажатие на микрофон.
   */
  const pressMic = (event: PointerEvent<HTMLButtonElement>): void => {
    if (gesture.current) {
      return;
    }
    event.preventDefault();
    warmAudio();
    logGesture('down');
    setFinger(true);
    holdVerticalSwipes();
    setClosingConfirmation(true);
    const pointerId = event.pointerId;
    const startX = event.clientX;
    const startY = event.clientY;
    const target = event.currentTarget;
    const current: GestureInterface = {
      pointerId,
      phase: 'pending',
      released: false,
    };
    gesture.current = current;
    try {
      target.setPointerCapture(pointerId);
    } catch {
      // Указатель уже отпущен.
    }

    const arm = window.setTimeout(() => {
      if (current.released || gesture.current !== current) {
        return;
      }
      current.phase = 'arming';
      record()
        .then(ok => {
          if (!ok || current.phase === 'dead') {
            voice.cancel();
            setLocked(false);
            if (gesture.current === current) {
              gesture.current = null;
            }
            return;
          }
          if (current.released && current.phase !== 'locked') {
            voice.cancel();
            setLocked(false);
            if (gesture.current === current) {
              gesture.current = null;
            }
            return;
          }
          if (current.phase === 'arming') {
            current.phase = 'recording';
          }
        })
        .catch(error => {
          console.info('[voice] запись не началась', error);
          logGesture('error');
          voice.cancel();
          setLocked(false);
          if (gesture.current === current) {
            gesture.current = null;
          }
        });
    }, 280);

    const stopListening = (): void => {
      window.clearTimeout(arm);
      current.released = true;
      window.removeEventListener('pointermove', onMove, true);
      window.removeEventListener('pointerup', onUp, true);
      window.removeEventListener('pointercancel', onCancel, true);
      window.removeEventListener('touchmove', blockTouch, true);
      setFinger(false);
      if (target.hasPointerCapture(pointerId)) {
        target.releasePointerCapture(pointerId);
      }
    };

    const finishGesture = (send: boolean): void => {
      stopListening();
      if (gesture.current === current) {
        gesture.current = null;
      }
      if (current.phase === 'pending') {
        logGesture('up');
        flash('Удерживайте, чтобы записать');
        return;
      }
      if (
        current.phase === 'locked' ||
        current.phase === 'dead' ||
        current.phase === 'arming'
      ) {
        return;
      }
      if (!send) {
        logGesture('cancel');
        voice.cancel();
        setLocked(false);
        return;
      }
      logGesture('up');
      finishVoice().catch(error => {
        console.info('[voice] отправка записи', error);
      });
    };

    const onMove = (move: globalThis.PointerEvent): void => {
      if (move.pointerId !== pointerId || current.phase === 'dead' || current.phase === 'locked') {
        return;
      }
      if (move.cancelable) {
        move.preventDefault();
      }
      if (move.clientX - startX < -72) {
        current.phase = 'dead';
        logGesture('cancel');
        voice.cancel();
        setLocked(false);
        stopListening();
        if (gesture.current === current) {
          gesture.current = null;
        }
        return;
      }
      if (current.phase === 'recording' && move.clientY - startY < -72) {
        current.phase = 'locked';
        logGesture('lock');
        setLocked(true);
      }
    };

    const onUp = (up: globalThis.PointerEvent): void => {
      if (up.pointerId !== pointerId) {
        return;
      }
      finishGesture(true);
    };

    const onCancel = (cancelEvent: globalThis.PointerEvent): void => {
      if (cancelEvent.pointerId !== pointerId) {
        return;
      }
      if (current.phase === 'recording' || current.phase === 'arming') {
        current.phase = 'locked';
        logGesture('lock');
        setLocked(true);
        stopListening();
        return;
      }
      finishGesture(false);
    };

    const blockTouch = (touch: TouchEvent): void => {
      if (touch.cancelable) {
        touch.preventDefault();
      }
    };

    window.addEventListener('pointermove', onMove, true);
    window.addEventListener('pointerup', onUp, true);
    window.addEventListener('pointercancel', onCancel, true);
    window.addEventListener('touchmove', blockTouch, { capture: true, passive: false });
  };

  const finishVoice = async (): Promise<void> => {
    const take = await voice.stop();
    setLocked(false);
    if (!take || take.durationMs < 1000) {
      flash('Слишком короткое');
      return;
    }
    onSend('', [], take);
  };

  const dropVoice = (): void => {
    voice.cancel();
    setLocked(false);
  };

  const submit = (): void => {
    const trimmed = text.trim();
    const picked = files.flatMap(item =>
      item.originFileObj ? [item.originFileObj] : [],
    );
    if (editing) {
      if (busy) {
        noteEditTap('submit busy');
        failEditTap();
        onEditBlocked('Правка уже сохраняется.');
        return;
      }
      if (!trimmed) {
        noteEditTap('submit empty');
        failEditTap();
        onEditBlocked('Пустой текст сохранить нельзя.');
        return;
      }
      noteEditTap('submit save');
      haptic('light');
      onSend(trimmed, [], null);
      return;
    }
    if (!trimmed && picked.length === 0) {
      return;
    }
    haptic('light');
    onSend(trimmed, picked, null);
    setText('');
    setFiles([]);
    setEmoji(false);
  };
  submitRef.current = submit;

  /**
   * Поле ввода сейчас держит фокус.
   *
   * @returns true, если клавиатура открыта из-за этого поля.
   */
  const fieldFocused = (): boolean =>
    document.activeElement === sender.current?.inputElement;

  const ready =
    Boolean(text.trim()) || (!editing && files.some(item => item.originFileObj));
  const visibleReply = reply ?? lastReply;
  const visibleEdit = editing ?? lastEdit;

  return (
    <footer ref={root} className="composer">
      {jumpControl}
      <div
        className="reply-preview"
        data-open={Boolean(editing)}
        inert={!editing}
      >
        <div className="reply-clip">
          {visibleEdit ? (
            <div className="reply-bar">
              <span className="reply-copy">
                <span className="reply-author">Редактирование</span>
                <span className="reply-snippet">
                  {snippetOf(
                    visibleEdit.text,
                    visibleEdit.attachments[0]?.kind ?? null,
                    visibleEdit.attachments[0]?.name ?? null,
                  )}
                </span>
              </span>
              <button
                ref={cancelButton}
                type="button"
                className="reply-close"
                aria-label="отменить правку"
                onMouseDown={event => {
                  armComposerTap(event, fieldFocused(), cancelTap.current);
                }}
                onPointerDown={event => {
                  armComposerTap(event, fieldFocused(), cancelTap.current);
                  noteComposerTapPoint(cancelTap.current, event.clientX, event.clientY);
                  beginEditTap();
                  noteEditTap('pointerdown cancel');
                }}
                onPointerMove={event => {
                  noteComposerTapMove(cancelTap.current, event.clientX, event.clientY);
                }}
                onPointerUp={event => {
                  const node = composerTapNode(event.currentTarget);
                  const hit = document.elementFromPoint(event.clientX, event.clientY);
                  const hitInside = node !== null && hit instanceof Node && node.contains(hit);
                  const reason = node === null
                    ? 'NODE'
                    : composerTapReleaseReason(
                      cancelTap.current,
                      event.clientX,
                      event.clientY,
                      node.getBoundingClientRect(),
                      hitInside,
                    );
                  if (reason !== 'OK') {
                    if (!cancelTap.current.handled) {
                      onEditBlocked('Не удалось отменить правку.');
                    }
                    noteEditTap(`pointerup cancel reject ${reason}`);
                    rejectComposerTap(cancelTap.current);
                    failEditTap();
                    return;
                  }
                  releaseComposerTap(cancelTap.current, () => {
                    succeedEditTap();
                    onCancelEdit();
                  });
                }}
                onPointerCancel={() => {
                  if (cancelTap.current.armed && !cancelTap.current.handled) {
                    onEditBlocked('Отмена правки прервалась.');
                  }
                  noteEditTap('pointercancel cancel');
                  cancelComposerTap(cancelTap.current);
                  failEditTap();
                }}
                onClick={() => {
                  noteEditTap(cancelTap.current.handled ? 'click cancel skip' : 'click cancel');
                  clickComposerTap(cancelTap.current, () => {
                    succeedEditTap();
                    onCancelEdit();
                  });
                }}
              >
                <CloseOutlined />
              </button>
            </div>
          ) : null}
        </div>
      </div>
      <div
        className="reply-preview"
        data-open={Boolean(reply) && !editing}
        inert={!reply || Boolean(editing)}
      >
        <div className="reply-clip">
          {visibleReply && !editing ? (
            <div className="reply-bar">
              <span className="reply-copy">
                <span className="reply-author">
                  {replyAuthor(visibleReply.own, visibleReply.senderName)}
                </span>
                <span className="reply-snippet">
                  {snippetOf(
                    visibleReply.text,
                    visibleReply.attachments[0]?.kind ?? null,
                    visibleReply.attachments[0]?.name ?? null,
                  )}
                </span>
              </span>
              <button
                type="button"
                className="reply-close"
                aria-label="закрыть"
                onMouseDown={event => {
                  if (document.activeElement === sender.current?.inputElement) {
                    event.preventDefault();
                  }
                }}
                onClick={onCancelReply}
              >
                <CloseOutlined />
              </button>
            </div>
          ) : null}
        </div>
      </div>
      {voice.recording ? (
        <div className="rec-bar">
          <Button
            type="text"
            aria-label="отмена"
            icon={<DeleteOutlined />}
            onClick={dropVoice}
          />
          <span className="rec-dot" />
          <span>{durationLabel(voice.elapsed)}</span>
          <span className="rec-wave" aria-hidden="true">
            <canvas ref={voice.bindWave} />
          </span>
          {locked ? (
            <Button
              type="primary"
              shape="circle"
              aria-label="отправить"
              icon={<SendOutlined />}
              onClick={() => {
                finishVoice().catch(() => undefined);
              }}
            />
          ) : (
            <span className="rec-hint">влево — отмена, вверх — закрепить</span>
          )}
        </div>
      ) : null}
      {notice ? <p className="notice">{notice}</p> : null}
      <Sender
        ref={sender}
        value={text}
        loading={busy}
        disabled={busy}
        placeholder="Сообщение"
        autoSize={{ minRows: 1, maxRows: 4 }}
        submitType="shiftEnter"
        onChange={value => setText(value)}
        onSubmit={submit}
        header={
          <Attachments
            ref={attach}
            className={files.length === 0 ? 'clip-empty' : undefined}
            items={files}
            beforeUpload={() => false}
            onChange={onFiles}
          />
        }
        prefix={
          <span className="composer-tools">
            {editing ? null : (
              <Button
                type="text"
                aria-label="Вложение"
                icon={<PaperClipOutlined />}
                onClick={() =>
                  attach.current?.select({
                    accept: 'image/*,video/*,*/*',
                    multiple: true,
                  })
                }
              />
            )}
            <Button
              type="text"
              aria-label="эмодзи"
              onClick={() => setEmoji(open => !open)}
            >
              🙂
            </Button>
          </span>
        }
        suffix={
          editing
            ? () => (
                <Button
                  type="primary"
                  shape="circle"
                  aria-label="сохранить"
                  icon={<CheckOutlined />}
                  onMouseDown={event => {
                    armComposerTap(event, fieldFocused(), editTap.current);
                  }}
                  onPointerDown={event => {
                    armComposerTap(event, fieldFocused(), editTap.current);
                    noteComposerTapPoint(editTap.current, event.clientX, event.clientY);
                    beginEditTap();
                    noteEditTap('pointerdown save');
                  }}
                  onPointerMove={event => {
                    noteComposerTapMove(editTap.current, event.clientX, event.clientY);
                  }}
                  onPointerUp={event => {
                    const node = composerTapNode(event.currentTarget);
                    const hit = document.elementFromPoint(event.clientX, event.clientY);
                    const hitInside =
                      node !== null &&
                      hit instanceof Node &&
                      node.contains(hit);
                    const reason = node === null
                      ? 'NODE'
                      : composerTapReleaseReason(
                        editTap.current,
                        event.clientX,
                        event.clientY,
                        node.getBoundingClientRect(),
                        hitInside,
                      );
                    if (reason !== 'OK') {
                      if (!editTap.current.handled) {
                        onEditBlocked('Не удалось сохранить правку.');
                      }
                      noteEditTap(`pointerup reject ${reason}`);
                      rejectComposerTap(editTap.current);
                      failEditTap();
                      return;
                    }
                    noteEditTap('pointerup save');
                    releaseComposerTap(editTap.current, submit);
                  }}
                  onPointerCancel={() => {
                    if (editTap.current.armed && !editTap.current.handled) {
                      onEditBlocked('Сохранение правки прервалось.');
                    }
                    noteEditTap('pointercancel save');
                    cancelComposerTap(editTap.current);
                    failEditTap();
                  }}
                  onClick={() => {
                    noteEditTap(editTap.current.handled ? 'click save skip' : 'click save');
                    clickComposerTap(editTap.current, submit);
                  }}
                />
              )
            : ready
              ? undefined
              : () => (
                  <Button
                    ref={bindMic}
                    type="text"
                    className="mic"
                    aria-label="голосовое"
                    icon={<AudioOutlined />}
                    onPointerDown={pressMic}
                    onContextMenu={event => event.preventDefault()}
                  />
                )
        }
      />
      {emoji ? (
        <Suspense fallback={<p className="notice">эмодзи</p>}>
          <div className="emoji-panel">
            <EmojiPicker
              width="100%"
              height="42vh"
              labels={{ searchPlaceholder: 'Поиск', searchClear: 'Очистить' }}
              categories={emojiCategories as never}
              previewConfig={{
                showPreview: false,
                defaultCaption: 'Эмодзи',
                defaultEmoji: '1f60a',
              }}
              theme={
                (document.documentElement.dataset.theme === 'light'
                  ? 'light'
                  : 'dark') as never
              }
              onEmojiClick={picked =>
                setText(value => value + picked.emoji)
              }
            />
          </div>
        </Suspense>
      ) : null}
    </footer>
  );
};
