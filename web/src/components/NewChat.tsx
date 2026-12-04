import { Button } from 'antd';
import { useState } from 'react';
import PhoneInput from 'react-phone-number-input';
import ru from 'react-phone-number-input/locale/ru.json';
import 'react-phone-number-input/style.css';

import { ApiError } from '@/api';

/** Новый диалог по номеру. Адресную книгу Telegram отдать не может. */
export const NewChat = ({
  preview,
  onBack,
  onStart,
}: {
  preview: boolean;
  onBack: () => void;
  onStart: (
    body: { phone?: string; userId?: number; },
    title: string,
  ) => Promise<void>;
}) => {
  const [phone, setPhone] = useState<string | undefined>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function start(): Promise<void> {
    const value = phone?.trim() ?? '';
    if (!value) {
      return;
    }
    setBusy(true);
    setError('');
    try {
      await onStart({ phone: value }, value);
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
      <div className="phone-row">
        <PhoneInput
          international
          addInternationalOption={false}
          defaultCountry="RU"
          labels={ru}
          value={phone}
          placeholder="Номер телефона"
          onChange={setPhone}
        />
        <Button
          type="primary"
          disabled={busy || !phone}
          onClick={() => start()}
        >
          Написать
        </Button>
      </div>
      {preview ? (
        <p className="notice inset">Предпросмотр: номер никуда не уйдёт.</p>
      ) : null}
      {error ? <p className="toast">{error}</p> : null}
    </section>
  );
};

/** Текст, если MAX не открыл диалог. */
function openError(reason: unknown): string {
  if (reason instanceof ApiError) {
    if (reason.detail === 'phone') {
      return 'Нужен номер в международном виде.';
    }
    if (reason.detail === 'not_found') {
      return 'Такого пользователя в MAX нет.';
    }
    if (reason.detail === 'privacy') {
      return 'Пользователь запретил писать ему первым.';
    }
    if (reason.detail === 'max_offline') {
      return 'Аккаунт MAX сейчас не на связи.';
    }
  }
  return 'Не получилось открыть чат.';
}
