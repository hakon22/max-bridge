/** Один звуковой контекст и один микрофон на страницу. Новый на каждое удержание быстро роняет окно. */

let context: AudioContext | null = null;
let microphone: MediaStream | null = null;
let opening: Promise<MediaStream> | null = null;
let busy = false;
const waiting: (() => void)[] = [];

/**
 * Контекст, который не закрывается между записями.
 * Повторный вызов возвращает тот же, даже если он на паузе.
 *
 * @returns Контекст или null, если браузер его не даёт.
 */
export const sharedAudioContext = (): AudioContext | null => {
  if (context && context.state !== 'closed') {
    return context;
  }
  const Context =
    window.AudioContext ||
    (window as Window & { webkitAudioContext?: typeof AudioContext; })
      .webkitAudioContext;
  if (!Context) {
    return null;
  }
  context = new Context();
  return context;
};

/** Просит контекст проснуться, пока жест ещё считается действием пользователя. */
export const warmAudio = (): void => {
  const current = sharedAudioContext();
  if (current && current.state === 'suspended') {
    current.resume().catch(() => undefined);
  }
};

/** Ставит контекст на паузу, не уничтожая его. */
export const suspendAudio = (): void => {
  if (context && context.state === 'running') {
    context.suspend().catch(() => undefined);
  }
};

/**
 * Сколько контекстов ещё живы. Для журнала перед перезагрузкой.
 *
 * @returns 0 или 1.
 */
export const liveAudioCount = (): number =>
  context && context.state !== 'closed' ? 1 : 0;

/**
 * Микрофон один на жест. Повтор, пока дорожка жива, не спрашивает разрешение снова.
 *
 * @returns Поток микрофона.
 */
export const openMicrophone = (): Promise<MediaStream> => {
  if (microphone && microphone.getTracks().some(track => track.readyState === 'live')) {
    return Promise.resolve(microphone);
  }
  if (opening) {
    return opening;
  }
  const request = navigator.mediaDevices
    .getUserMedia({ audio: true })
    .then(stream => {
      microphone = stream;
      return stream;
    })
    .finally(() => {
      opening = null;
    });
  opening = request;
  return request;
};

/**
 * Отпускает дорожки. Индикатор микрофона гаснет, следующий жест попросит поток заново.
 *
 * @param stream - Поток записи или null.
 */
export const releaseMicrophone = (stream: MediaStream | null): void => {
  const target = stream ?? microphone;
  target?.getTracks().forEach(track => {
    try {
      track.stop();
    } catch (error) {
      console.info('[voice] дорожка не остановилась', error);
    }
  });
  if (!stream || stream === microphone) {
    microphone = null;
  }
};

/**
 * Сколько потоков ещё с живой дорожкой.
 *
 * @returns Число.
 */
export const liveStreamCount = (): number => {
  if (!microphone) {
    return 0;
  }
  return microphone.getTracks().some(track => track.readyState === 'live') ? 1 : 0;
};

/**
 * Выполняет тяжёлое декодирование по одному, чтобы не копить буферы.
 *
 * @param job - Работа, которая сама ловит свои ошибки.
 */
export const runExclusive = (job: () => Promise<void>): void => {
  const run = (): void => {
    busy = true;
    job()
      .catch(() => undefined)
      .finally(() => {
        busy = false;
        const next = waiting.shift();
        if (next) {
          next();
        }
      });
  };
  if (busy) {
    waiting.push(run);
    return;
  }
  run();
};
