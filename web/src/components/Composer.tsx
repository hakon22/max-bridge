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
  const hold = useRef<{ x: number; active: boolean; } | null>(null);
  const attach = useRef<ComponentRef<typeof Attachments>>(null);
  const noticeTimer = useRef(0);

  useEffect(() => () => window.clearTimeout(noticeTimer.current), []);

  function flash(message: string): void {
    setNotice(message);
    window.clearTimeout(noticeTimer.current);
    noticeTimer.current = window.setTimeout(() => setNotice(''), 6000);
  }

  const onFiles: AttachmentsProps['onChange'] = info => {
    setFiles(info.fileList);
  };

  async function record(): Promise<boolean> {
    haptic('medium');
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
      flash(
        'Микрофон в Telegram на iPhone доступен только по HTTPS. Разрешите его в настройках Telegram.',
      );
      return false;
    }
    const ok = await voice.start();
    if (!ok) {
      flash(
        'Микрофон не разрешён. В настройках Telegram включите доступ к микрофону и откройте чаты снова.',
      );
    }
    return ok;
  }

  function pressMic(event: PointerEvent<HTMLButtonElement>): void {
    hold.current = { x: event.clientX, active: true };
    event.currentTarget.setPointerCapture(event.pointerId);
    record().then(ok => {
      if (!ok && hold.current) {
        hold.current.active = false;
      }
    });
  }

  function moveMic(event: PointerEvent<HTMLButtonElement>): void {
    const current = hold.current;
    if (!current?.active) {
      return;
    }
    if (event.clientX - current.x < -72) {
      current.active = false;
      voice.cancel();
    }
  }

  function releaseMic(): void {
    const current = hold.current;
    hold.current = null;
    if (!current?.active) {
      return;
    }
    finishVoice().catch(() => undefined);
  }

  async function finishVoice(): Promise<void> {
    const take = await voice.stop();
    if (!take) {
      return;
    }
    onSend('', [], take);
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

  if (voice.recording) {
    return (
      <footer className="composer recording">
        <Button
          type="text"
          aria-label="отмена"
          icon={<DeleteOutlined />}
          onClick={voice.cancel}
        />
        <span className="rec-dot" />
        <span>{durationLabel(voice.elapsed)}</span>
        <span className="rec-wave" aria-hidden="true">
          {(voice.bars.length > 0 ? voice.bars : [0.2]).map((level, index) => (
            <i key={index} style={{ height: `${4 + level * 16}px` }} />
          ))}
        </span>
        <Button
          type="primary"
          shape="circle"
          aria-label="отправить"
          icon={<SendOutlined />}
          onClick={() => finishVoice()}
        />
      </footer>
    );
  }

  const ready =
    Boolean(text.trim()) || files.some(item => item.originFileObj);

  return (
    <footer className="composer">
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
                  onPointerMove={moveMic}
                  onPointerUp={releaseMic}
                  onPointerCancel={() => {
                    hold.current = null;
                    voice.cancel();
                  }}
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
