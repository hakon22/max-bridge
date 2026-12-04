import {lazy, Suspense, useRef, useState} from "react";

import {durationLabel} from "../format";
import {useVoiceRecorder} from "../hooks/useVoiceRecorder";
import type {ChatMessage} from "../types";
import {haptic} from "../telegram";

const EmojiPicker = lazy(() => import("emoji-picker-react"));

const emojiCategories = [
  {category: "suggested", name: "Частые"},
  {category: "smileys_people", name: "Смайлы"},
  {category: "animals_nature", name: "Животные"},
  {category: "food_drink", name: "Еда"},
  {category: "travel_places", name: "Места"},
  {category: "activities", name: "Занятия"},
  {category: "objects", name: "Предметы"},
  {category: "symbols", name: "Символы"},
  {category: "flags", name: "Флаги"},
] as const;

/** Что пользователь уже выбрал, но ещё не отправил. */
export interface PendingFile {
  file: File;
  preview: string;
}

/** Поле ввода: текст, эмодзи, вложения и голосовые. */
export function Composer({
  reply,
  busy,
  onCancelReply,
  onSend,
}: {
  reply: ChatMessage | null;
  busy: boolean;
  onCancelReply: () => void;
  onSend: (text: string, files: File[], voice: {blob: Blob; durationMs: number} | null) => void;
}) {
  const [text, setText] = useState("");
  const [files, setFiles] = useState<PendingFile[]>([]);
  const [panel, setPanel] = useState<"emoji" | "attach" | null>(null);
  const [notice, setNotice] = useState("");
  const voice = useVoiceRecorder();
  const photo = useRef<HTMLInputElement>(null);
  const video = useRef<HTMLInputElement>(null);
  const file = useRef<HTMLInputElement>(null);

  function addFiles(list: FileList | null): void {
    if (!list) return;
    const next = [...files];
    for (const item of list) {
      next.push({file: item, preview: item.type.startsWith("image/") ? URL.createObjectURL(item) : ""});
    }
    setFiles(next);
    setPanel(null);
  }

  async function record(): Promise<void> {
    haptic("medium");
    const ok = await voice.start();
    if (!ok) setNotice("Микрофон недоступен");
  }

  async function finishVoice(): Promise<void> {
    const take = await voice.stop();
    if (!take) return;
    onSend("", [], take);
  }

  function submit(): void {
    const trimmed = text.trim();
    if (!trimmed && files.length === 0) return;
    haptic("light");
    onSend(
      trimmed,
      files.map((item) => item.file),
      null,
    );
    setText("");
    setFiles([]);
    setPanel(null);
  }

  if (voice.recording) {
    return (
      <footer className="composer recording">
        <button type="button" onClick={voice.cancel}>
          отмена
        </button>
        <span>запись {durationLabel(voice.elapsed)}</span>
        <button type="button" className="send" onClick={() => void finishVoice()}>
          отправить
        </button>
      </footer>
    );
  }

  return (
    <footer className="composer">
      {reply ? (
        <p className="reply-bar">
          <span>ответ: {reply.text || "вложение"}</span>
          <button type="button" onClick={onCancelReply}>
            закрыть
          </button>
        </p>
      ) : null}
      {files.length > 0 ? (
        <div className="pending">
          {files.map((item, index) => (
            <button
              key={`${item.file.name}-${index}`}
              type="button"
              onClick={() => setFiles(files.filter((_, at) => at !== index))}
            >
              {item.preview ? <img src={item.preview} alt="" /> : null}
              {item.file.name}
            </button>
          ))}
        </div>
      ) : null}
      {notice ? <p className="notice">{notice}</p> : null}
      <div className="composer-row">
        <button type="button" className="icon" onClick={() => setPanel(panel === "attach" ? null : "attach")}>
          +
        </button>
        <textarea
          rows={1}
          value={text}
          placeholder="Сообщение"
          disabled={busy}
          onChange={(event) => setText(event.target.value)}
        />
        <button type="button" className="icon" onClick={() => setPanel(panel === "emoji" ? null : "emoji")}>
          🙂
        </button>
        {text.trim() || files.length > 0 ? (
          <button type="button" className="send" disabled={busy} onClick={submit}>
            ↑
          </button>
        ) : (
          <button type="button" className="send" aria-label="голосовое" onClick={() => void record()}>
            <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true">
              <path
                fill="currentColor"
                d="M12 14a3 3 0 0 0 3-3V6a3 3 0 0 0-6 0v5a3 3 0 0 0 3 3zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.9V20H9v2h6v-2h-2v-2.1A7 7 0 0 0 19 11h-2z"
              />
            </svg>
          </button>
        )}
      </div>
      {panel === "attach" ? (
        <div className="sheet">
          <button type="button" onClick={() => photo.current?.click()}>
            Фото
          </button>
          <button type="button" onClick={() => video.current?.click()}>
            Видео
          </button>
          <button type="button" onClick={() => file.current?.click()}>
            Файл
          </button>
          <input ref={photo} type="file" accept="image/*" hidden multiple onChange={(event) => addFiles(event.target.files)} />
          <input ref={video} type="file" accept="video/*" hidden onChange={(event) => addFiles(event.target.files)} />
          <input ref={file} type="file" hidden onChange={(event) => addFiles(event.target.files)} />
        </div>
      ) : null}
      {panel === "emoji" ? (
        <Suspense fallback={<p className="notice">эмодзи</p>}>
          <EmojiPicker
            width="100%"
            height={280}
            searchPlaceHolder="Поиск"
            searchClearButtonLabel="Очистить"
            categories={emojiCategories as never}
            previewConfig={{showPreview: false, defaultCaption: "Эмодзи", defaultEmoji: "1f60a"}}
            theme={(document.documentElement.dataset.theme === "light" ? "light" : "dark") as never}
            onEmojiClick={(emoji) => setText((value) => value + emoji.emoji)}
          />
        </Suspense>
      ) : null}
    </footer>
  );
}
