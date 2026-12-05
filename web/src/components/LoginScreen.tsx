import { Input, Spin } from 'antd';
import { useCallback, useEffect, useState } from 'react';

import { linkErrorText } from '@/api';
import { PhoneField } from '@/components/PhoneField';
import { LoginStepEnum } from '@/LoginStepEnum';
import {
  useCancelMaxAuthMutation,
  useLazyGetMaxAuthStatusQuery,
  useStartMaxAuthMutation,
  useSubmitMaxCodeMutation,
  useSubmitMaxPasswordMutation,
} from '@/store/api';
import {
  backButtonAvailable,
  bindBack,
  bindMainButton,
  haptic,
  mainButtonAvailable,
  type TelegramColorsInterface,
} from '@/telegram';

import type { LinkStatusInterface } from '@/types';

/** Экран входа в MAX: номер, код, пароль 2FA. */
export const LoginScreen = ({
  colors,
  onLinked,
}: {
  colors: TelegramColorsInterface;
  onLinked: () => Promise<void>;
}) => {
  const [step, setStep] = useState<LoginStepEnum>(LoginStepEnum.Phone);
  const [phone, setPhone] = useState<string | undefined>();
  const [codeLength, setCodeLength] = useState(6);
  const [phoneMasked, setPhoneMasked] = useState('');
  const [otp, setOtp] = useState('');
  const [password, setPassword] = useState('');
  const [passwordHint, setPasswordHint] = useState<string | null>(null);
  const [resendIn, setResendIn] = useState(0);
  const [busy, setBusy] = useState(false);
  const [booting, setBooting] = useState(true);
  const [error, setError] = useState('');
  const nativeMain = mainButtonAvailable();
  const devFallback = import.meta.env.DEV && !nativeMain;
  const devBack = import.meta.env.DEV && !backButtonAvailable();
  const [fetchStatus] = useLazyGetMaxAuthStatusQuery();
  const [startAuth] = useStartMaxAuthMutation();
  const [submitCode] = useSubmitMaxCodeMutation();
  const [submitPassword] = useSubmitMaxPasswordMutation();
  const [cancelAuth] = useCancelMaxAuthMutation();

  /**
   * Кладёт ответ /status в локальное состояние экрана.
   *
   * @param status - Снимок с сервера.
   * @returns Тот же объект.
   */
  const applyStatus = useCallback((status: LinkStatusInterface): LinkStatusInterface => {
    if (!status.linked) {
      if (status.step === LoginStepEnum.Code || status.step === LoginStepEnum.Password) {
        setStep(status.step);
      } else if (status.step === 'idle' && !status.error) {
        setStep(LoginStepEnum.Phone);
      }
      if (status.phoneMasked) {
        setPhoneMasked(status.phoneMasked);
      }
      if (status.codeLength) {
        setCodeLength(status.codeLength);
      }
      setPasswordHint(status.passwordHint);
      setResendIn(status.resendIn);
      if (status.error) {
        setError(linkErrorText(status.error));
        haptic('error');
      }
    }
    return status;
  }, []);

  /** Опрашивает сервер о шаге входа MAX. */
  const refreshStatus = useCallback(async (): Promise<LinkStatusInterface | null> => {
    const status = await fetchStatus(undefined, false).unwrap();
    return applyStatus(status);
  }, [applyStatus, fetchStatus]);

  useEffect(() => {
    let cancel = false;
    (async () => {
      try {
        const status = await refreshStatus();
        if (cancel) {
          return;
        }
        if (status?.linked) {
          await onLinked();
        }
      } catch (reason) {
        if (!cancel) {
          setError(linkErrorText(reason));
        }
      } finally {
        if (!cancel) {
          setBooting(false);
        }
      }
    })();
    return () => {
      cancel = true;
    };
  }, [onLinked, refreshStatus]);

  useEffect(() => {
    if (step !== LoginStepEnum.Code && step !== LoginStepEnum.Password) {
      return;
    }
    const timer = window.setInterval(() => {
      setResendIn(value => Math.max(0, value - 1));
    }, 1000);
    return () => {
      window.clearInterval(timer);
    };
  }, [step]);

  useEffect(() => {
    if (step === LoginStepEnum.Code) {
      return bindBack(() => {
        backToPhone().catch(() => undefined);
      });
    }
    if (step === LoginStepEnum.Password) {
      return bindBack(() => {
        backToPhone().catch(() => undefined);
      });
    }
    return undefined;
  }, [step]);

  useEffect(() => {
    if (step === LoginStepEnum.Phone) {
      const ready = Boolean(phone?.trim());
      return bindMainButton(
        'Продолжить',
        () => {
          sendPhone().catch(() => undefined);
        },
        ready && !busy,
        busy,
      );
    }
    if (step === LoginStepEnum.Password) {
      const ready = password.trim().length > 0;
      return bindMainButton(
        'Войти',
        () => {
          sendPassword().catch(() => undefined);
        },
        ready && !busy,
        busy,
      );
    }
    return bindMainButton('', null, false);
    // sendPhone и sendPassword стабильны по смыслу; в deps их нет, чтобы не мигала MainButton.
    // eslint-disable-next-line react-hooks/exhaustive-deps -- намеренно step, phone, password, busy
  }, [step, phone, password, busy]);

  /** Запрашивает SMS на введённый номер. */
  async function sendPhone(): Promise<void> {
    const value = phone?.trim() ?? '';
    if (!value) {
      return;
    }
    setBusy(true);
    setError('');
    try {
      const result = await startAuth({ phone: value }).unwrap();
      if (result.phoneMasked) {
        setPhoneMasked(result.phoneMasked);
      }
      setStep(LoginStepEnum.Code);
      setOtp('');
      haptic('light');
      const status = await refreshStatus();
      if (status?.codeLength) {
        setCodeLength(status.codeLength);
      }
    } catch (reason) {
      setError(linkErrorText(reason));
      haptic('error');
    } finally {
      setBusy(false);
    }
  }

  /** Отправляет SMS-код на сервер. */
  async function sendCode(digits: string): Promise<void> {
    if (digits.length !== codeLength) {
      return;
    }
    setBusy(true);
    setError('');
    try {
      await submitCode({ code: digits }).unwrap();
      await pollUntilDone();
    } catch (reason) {
      setError(linkErrorText(reason));
      setOtp('');
      haptic('error');
    } finally {
      setBusy(false);
    }
  }

  /** Отправляет пароль облачной 2FA. */
  async function sendPassword(): Promise<void> {
    const value = password.trim();
    if (!value) {
      return;
    }
    setBusy(true);
    setError('');
    try {
      await submitPassword({ password: value }).unwrap();
      await pollUntilDone();
    } catch (reason) {
      setError(linkErrorText(reason));
      haptic('error');
    } finally {
      setBusy(false);
    }
  }

  /** Ждёт linked, password или ошибку после кода или пароля. */
  async function pollUntilDone(): Promise<void> {
    for (let attempt = 0; attempt < 90; attempt += 1) {
      await sleep(700);
      const status = await refreshStatus();
      if (status === null) {
        continue;
      }
      if (status.linked) {
        haptic('success');
        await onLinked();
        return;
      }
      if (status.step === LoginStepEnum.Password) {
        setStep(LoginStepEnum.Password);
        setOtp('');
        return;
      }
      if (status.error) {
        if (status.step === LoginStepEnum.Code) {
          setOtp('');
        }
        return;
      }
      if (status.verifying) {
        continue;
      }
      if (status.step === 'idle' && !status.error) {
        return;
      }
    }
    setError('MAX долго не отвечает. Попробуйте ещё раз.');
    haptic('error');
  }

  /** Сбрасывает вход и возвращает поле номера. */
  async function backToPhone(): Promise<void> {
    setBusy(true);
    setError('');
    try {
      await cancelAuth().unwrap();
    } catch {
      return;
    } finally {
      setBusy(false);
    }
    setStep(LoginStepEnum.Phone);
    setOtp('');
    setPassword('');
    setPasswordHint(null);
  }

  /** Повторно запрашивает SMS на тот же номер. */
  async function resendCode(): Promise<void> {
    if (resendIn > 0 || !phone) {
      return;
    }
    await sendPhone();
  }

  if (booting) {
    return (
      <section className="screen login-screen">
        <p className="gate">Проверяю вход…</p>
      </section>
    );
  }

  return (
    <section className="screen login-screen">
      <header className="topbar login-topbar">
        {step === LoginStepEnum.Phone ? <h1>Вход в MAX</h1> : null}
        {step === LoginStepEnum.Code ? (
          <>
            {devBack ? (
              <button type="button" className="back" onClick={() => backToPhone()}>
                ‹
              </button>
            ) : null}
            <div className="login-heading">
              <h1>Код из SMS</h1>
              <p className="login-sub">
                {phoneMasked ? `Отправили на ${phoneMasked}` : 'Введите код подтверждения'}
              </p>
            </div>
          </>
        ) : null}
        {step === LoginStepEnum.Password ? (
          <>
            {devBack ? (
              <button type="button" className="back" onClick={() => backToPhone()}>
                ‹
              </button>
            ) : null}
            <div className="login-heading">
              <h1>Пароль MAX</h1>
              <p className="login-sub">Двухфакторная защита аккаунта</p>
            </div>
          </>
        ) : null}
      </header>
      <div className="login-body">
        {step === LoginStepEnum.Phone ? (
          <>
            <p className="login-lead">
              Войдите номером телефона MAX. Код придёт в SMS, привязка к Telegram сохранится
              на сервере.
            </p>
            <div className="phone-row login-phone">
              <PhoneField value={phone} disabled={busy} onChange={setPhone} />
            </div>
          </>
        ) : null}
        {step === LoginStepEnum.Code ? (
          <div className="login-otp">
            <Input.OTP
              autoFocus
              length={codeLength}
              size="large"
              disabled={busy}
              value={otp}
              onChange={value => {
                setOtp(value);
                setError('');
                if (value.length === codeLength) {
                  sendCode(value).catch(() => undefined);
                }
              }}
            />
            <button
              type="button"
              className="login-link"
              disabled={busy || resendIn > 0}
              onClick={() => resendCode()}
            >
              {resendIn > 0 ? `Отправить снова через ${resendIn} с` : 'Отправить код снова'}
            </button>
            <button type="button" className="login-link" onClick={() => backToPhone()}>
              Изменить номер
            </button>
          </div>
        ) : null}
        {step === LoginStepEnum.Password ? (
          <div className="login-password">
            {passwordHint ? <p className="login-hint">Подсказка: {passwordHint}</p> : null}
            <input
              className="login-password-input"
              type="password"
              autoComplete="current-password"
              placeholder="Облачный пароль"
              disabled={busy}
              value={password}
              onChange={event => setPassword(event.target.value)}
              onKeyDown={event => {
                if (event.key === 'Enter' && password.trim()) {
                  sendPassword().catch(() => undefined);
                }
              }}
            />
          </div>
        ) : null}
        {busy && !nativeBodySpinner(step, nativeMain) ? (
          <div className="login-spinner">
            <Spin />
          </div>
        ) : null}
        {error ? <p className="toast login-error">{error}</p> : null}
      </div>
      {devFallback && step === LoginStepEnum.Phone ? (
        <button
          type="button"
          className="login-fallback"
          style={{
            background: colors.button,
            color: colors.buttonText,
          }}
          disabled={busy || !phone}
          onClick={() => sendPhone()}
        >
          Продолжить
        </button>
      ) : null}
      {devFallback && step === LoginStepEnum.Password ? (
        <button
          type="button"
          className="login-fallback"
          style={{
            background: colors.button,
            color: colors.buttonText,
          }}
          disabled={busy || !password.trim()}
          onClick={() => sendPassword()}
        >
          Войти
        </button>
      ) : null}
    </section>
  );
};

/**
 * На шагах с MainButton индикатор в теле не дублирует showProgress.
 *
 * @param step - Текущий шаг.
 * @param nativeMain - Доступна ли MainButton.
 * @returns Показывать ли Spin в разметке.
 */
function nativeBodySpinner(step: LoginStepEnum, nativeMain: boolean): boolean {
  if (!nativeMain) {
    return false;
  }
  if (step === LoginStepEnum.Phone || step === LoginStepEnum.Password) {
    return true;
  }
  return false;
}

/** Пауза для опроса статуса входа. */
function sleep(ms: number): Promise<void> {
  return new Promise(resolve => {
    window.setTimeout(resolve, ms);
  });
}