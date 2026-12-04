import {
  AudioOutlined,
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
  useRef,
  useState,
  type ComponentRef,
  type PointerEvent,
} from 'react';

import { durationLabel } from '@/format';
import { useVoiceRecorder } from '@/hooks/useVoiceRecorder';
import { haptic } from '@/telegram';

import type { ChatMessageInterface } from '@/types';
import type { AttachmentsProps } from '@ant-design/x';
import type { UploadFile } from 'antd';

const EmojiPicker = lazy(() => import('emoji-picker-react'));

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
  busy,
  onCancelReply,
  onSend,
}: {
  reply: ChatMessageInterface | null;
  busy: boolean;
  onCancelReply: () => void;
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
  const voice = useVoiceRecorder();
  const [locked, setLocked] = useState(false);
  const attach = useRef<ComponentRef<typeof Attachments>>(null);
  const noticeTimer = useRef(0);

  useEffect(() => () => window.clearTimeout(noticeTimer.current), []);

  function flash(message: string, holdMs = 2500): void {
    setNotice(message);
    window.clearTimeout(noticeTimer.current);
    noticeTimer.current = window.setTimeout(() => setNotice(''), holdMs);
  }

  const onFiles: AttachmentsProps['onChange'] = info => {
    setFiles(info.fileList);
  };

  async function record(): Promise<boolean> {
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
  }

  /**
   * Короткое нажатие только показывает подсказку.
   * Удержание пишет, отпуск отправляет, влево отменяет, вверх закрепляет.
   *
   * @param event - Нажатие на микрофон.
   */
  function pressMic(event: PointerEvent<HTMLButtonElement>): void {
    const pointerId = event.pointerId;
    const startX = event.clientX;
    const startY = event.clientY;
    let phase: 'pending' | 'arming' | 'recording' | 'locked' | 'dead' = 'pending';
    let released = false;
    const arm = window.setTimeout(() => {
      if (released) {
        return;
      }
      phase = 'arming';
      record().then(ok => {
        if (!ok || released || phase === 'dead') {
          voice.cancel();
          setLocked(false);
          return;
        }
        phase = 'recording';
      });
    }, 280);

    const finishGesture = (send: boolean): void => {
      window.clearTimeout(arm);
      released = true;
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      window.removeEventListener('pointercancel', onCancel);
      if (phase === 'pending') {
        flash('Удерживайте, чтобы записать');
        return;
      }
      if (phase === 'locked' || phase === 'dead' || phase === 'arming') {
        return;
      }
      if (!send) {
        voice.cancel();
        setLocked(false);
        return;
      }
      finishVoice().catch(() => undefined);
    };

    const onMove = (move: globalThis.PointerEvent): void => {
      if (move.pointerId !== pointerId || phase === 'dead' || phase === 'locked') {
        return;
      }
      if (move.clientX - startX < -72) {
        phase = 'dead';
        window.clearTimeout(arm);
        voice.cancel();
        setLocked(false);
        return;
      }
      if (phase === 'recording' && move.clientY - startY < -72) {
        phase = 'locked';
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
      finishGesture(false);
    };

    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
    window.addEventListener('pointercancel', onCancel);
  }

  async function finishVoice(): Promise<void> {
    const take = await voice.stop();
    setLocked(false);
    if (!take || take.durationMs < 1000) {
      flash('Слишком короткое');
      return;
    }
    onSend('', [], take);
  }

  function dropVoice(): void {
    voice.cancel();
    setLocked(false);
  }

  function submit(): void {
    const trimmed = text.trim();
    const picked = files.flatMap(item =>
      item.originFileObj ? [item.originFileObj] : [],
    );
    if (!trimmed && picked.length === 0) {
      return;
    }
    haptic('light');
    onSend(trimmed, picked, null);
    setText('');
    setFiles([]);
    setEmoji(false);
  }

  const ready =
    Boolean(text.trim()) || files.some(item => item.originFileObj);

  return (
    <footer className="composer">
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
            {(voice.bars.length > 0 ? voice.bars : [0.2]).map((level, index) => (
              <i key={index} style={{ height: `${4 + level * 16}px` }} />
            ))}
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
      {reply ? (
        <p className="reply-bar">
          <span>ответ: {reply.text || 'вложение'}</span>
          <button type="button" onClick={onCancelReply}>
            закрыть
          </button>
        </p>
      ) : null}
      {notice ? <p className="notice">{notice}</p> : null}
      <Sender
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
          ready
            ? undefined
            : () => (
                <Button
                  type="text"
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
