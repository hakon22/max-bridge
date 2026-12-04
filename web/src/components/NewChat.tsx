import {Button, Input} from "antd";
import {useEffect, useState} from "react";

import {ApiError, api} from "../api";
import type {Contact} from "../types";
import {Avatar} from "./Avatar";

/** Новый диалог: контакт из MAX или номер, как у команды /new. */
export function NewChat({
  preview,
  onBack,
  onStart,
}: {
  preview: boolean;
  onBack: () => void;
  onStart: (body: {phone?: string; userId?: number}, title: string) => Promise<void>;
}) {
  const [query, setQuery] = useState("");
  const [phone, setPhone] = useState("");
  const [contacts, setContacts] = useState<Contact[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancel = false;
    const timer = window.setTimeout(() => {
      void (async () => {
        if (import.meta.env.DEV && preview) {
          const mod = await import("../preview");
          if (!cancel) setContacts(mod.previewContacts(query));
          return;
        }
        try {
          const page = await api<{contacts: Contact[]}>(`/api/contacts?q=${encodeURIComponent(query)}`);
          if (!cancel) setContacts(page.contacts);
        } catch {
          if (!cancel) setContacts([]);
        }
      })();
    }, 250);
    return () => {
      cancel = true;
      window.clearTimeout(timer);
    };
  }, [preview, query]);

  async function start(body: {phone?: string; userId?: number}, title: string): Promise<void> {
    setBusy(true);
    setError("");
    try {
      await onStart(body, title);
    } catch (reason) {
      setError(openError(reason));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="screen">
      <header className="topbar">
        <button type="button" className="back" onClick={onBack}>
          ‹
        </button>
        <h1>Новый чат</h1>
      </header>
      <label className="search">
        <input value={query} placeholder="Поиск контакта" onChange={(event) => setQuery(event.target.value)} />
      </label>
      <div className="phone-row">
        <Input
          value={phone}
          inputMode="tel"
          placeholder="Номер телефона"
          onChange={(event) => setPhone(event.target.value)}
        />
        <Button type="primary" disabled={busy || !phone.trim()} onClick={() => void start({phone}, phone.trim())}>
          Написать
        </Button>
      </div>
      {error ? <p className="notice">{error}</p> : null}
      <div className="list">
        {contacts.length === 0 ? (
          <p className="empty">{query ? "Никого не нашлось" : "Нет контактов"}</p>
        ) : (
          contacts.map((contact) => (
            <button
              key={contact.id}
              type="button"
              className="chat-row"
              onClick={() => void start({userId: contact.id}, contact.name)}
            >
              <Avatar
                title={contact.name}
                chatId={contact.id}
                hasAvatar={contact.hasAvatar}
                version={contact.avatarVersion}
                size={44}
              />
              <span className="chat-main">
                <span className="chat-title">{contact.name}</span>
                <span className="chat-preview">{contact.phone}</span>
              </span>
            </button>
          ))
        )}
      </div>
    </section>
  );
}

/** Русская причина, почему диалог не открылся. */
function openError(reason: unknown): string {
  if (reason instanceof ApiError) {
    if (reason.detail === "not_in_max") return "Этого номера нет в MAX.";
    if (reason.detail === "phone") return "Номер не похож на телефон.";
    if (reason.status === 409) return "Привяжите MAX командой /link в боте.";
  }
  return "Не удалось открыть чат.";
}
