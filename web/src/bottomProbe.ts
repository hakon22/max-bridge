import { api } from '@/api';
import { telegramApp } from '@/telegram';

import type { LoginStepEnum } from '@/LoginStepEnum';

const PROBE_PREFIX = 'bottom-probe';
const BOTTOM_OFFSETS = [20, 60, 100, 140] as const;
const MAX_STACK = 3;

/** Короткая запись одного узла в лог зондирования. */
interface ProbeNodeInterface {
  tag: string;
  id: string;
  classes: string;
  position: string;
  background: string;
  borderRadius: string;
  rect: string;
}

/**
 * После отрисовки логина снимает стек под нижней кромкой и шлёт на сервер.
 * По пустому стеку (только html/body/root) видно, что пилюля — хром Telegram.
 *
 * @param step - Шаг LoginScreen.
 */
export const scheduleLoginBottomProbe = (step: LoginStepEnum): void => {
  requestAnimationFrame(() => {
    requestAnimationFrame(() => {
      emitLoginBottomProbe(step).catch(() => undefined);
    });
  });
};

/**
 * Собирает отчёт и POST /api/client-log.
 *
 * @param step - Текущий шаг входа.
 */
const emitLoginBottomProbe = async (step: LoginStepEnum): Promise<void> => {
  const lines = buildProbeLines(step);
  if (lines.length === 0) {
    return;
  }
  try {
    await api<void>('/api/client-log', {
      method: 'POST',
      body: JSON.stringify({ lines: lines.slice(0, 24) }),
    });
  } catch {
    return;
  }
};

/**
 * Формирует строки bottom-probe для бэкенда.
 *
 * @param step - Шаг LoginScreen.
 * @returns До 24 коротких строк.
 */
const buildProbeLines = (step: LoginStepEnum): string[] => {
  const lines: string[] = [metaLine(step)];
  const x = Math.round(window.innerWidth * 0.5);
  for (const offset of BOTTOM_OFFSETS) {
    const y = Math.round(window.innerHeight - offset);
    const stack = elementsFromPoint(x, y);
    for (let index = 0; index < stack.length; index += 1) {
      const node = formatNode(stack[index]);
      lines.push(
        `${PROBE_PREFIX} b${offset} i=${index} ${node.tag}${node.id}${node.classes} pos=${node.position} bg=${node.background} br=${node.borderRadius} r=${node.rect}`,
      );
    }
  }
  return lines.map(trimLine);
};

/**
 * Метаданные WebView и кнопок Telegram.
 *
 * @param step - Шаг экрана входа.
 * @returns Одна строка meta.
 */
const metaLine = (step: LoginStepEnum): string => {
  const app = telegramApp();
  const extended = app as (typeof app) & {
    version?: string;
    platform?: string;
  };
  const safe = app?.safeAreaInset;
  const contentSafe = app?.contentSafeAreaInset;
  const sec = app?.SecondaryButton?.isVisible === true ? 1 : 0;
  const main = app?.MainButton?.isVisible === true ? 1 : 0;
  return trimLine(
    `${PROBE_PREFIX} meta step=${step} sec=${sec} main=${main} plat=${extended?.platform ?? '-'} ver=${extended?.version ?? '-'} ih=${window.innerHeight} vh=${app?.viewportHeight ?? '-'} vsh=${app?.viewportStableHeight ?? '-'} sa=${insetLabel(safe)} csa=${insetLabel(contentSafe)}`,
  );
};

/**
 * Сжимает отступы safe area в короткую метку.
 *
 * @param inset - Отступы WebApp.
 * @returns top,right,bottom,left.
 */
const insetLabel = (
  inset: { top: number; bottom: number; left: number; right: number; } | undefined,
): string => {
  if (!inset) {
    return '-';
  }
  return `t${inset.top},r${inset.right},b${inset.bottom},l${inset.left}`;
};

/**
 * Берёт верхние уникальные узлы в точке (x, y).
 *
 * @param x - Горизонталь.
 * @param y - Вертикаль.
 * @returns До трёх элементов.
 */
const elementsFromPoint = (x: number, y: number): Element[] => {
  const raw = document.elementsFromPoint(x, y);
  const unique: Element[] = [];
  for (const item of raw) {
    if (!(item instanceof Element)) {
      continue;
    }
    if (unique.includes(item)) {
      continue;
    }
    unique.push(item);
    if (unique.length >= MAX_STACK) {
      break;
    }
  }
  return unique;
};

/**
 * Сводка computed style и геометрии элемента.
 *
 * @param element - Узел под курсором зондирования.
 * @returns Короткие поля для лога.
 */
const formatNode = (element: Element): ProbeNodeInterface => {
  const style = window.getComputedStyle(element);
  const rect = element.getBoundingClientRect();
  const classes = element.classList.length
    ? `.${Array.from(element.classList).slice(0, 3).join('.')}`
    : '';
  const id = element.id ? `#${element.id}` : '';
  return {
    tag: element.tagName.toLowerCase(),
    id,
    classes,
    position: shortStyle(style.position),
    background: shortColor(style.backgroundColor),
    borderRadius: shortStyle(style.borderRadius),
    rect: `${Math.round(rect.x)},${Math.round(rect.y)},${Math.round(rect.width)},${Math.round(rect.height)}`,
  };
};

/**
 * Укорачивает цвет для лога.
 *
 * @param value - backgroundColor из getComputedStyle.
 * @returns rgb(...) или прочерк.
 */
const shortColor = (value: string): string => {
  const trimmed = value.replace(/\s+/g, '');
  if (!trimmed || trimmed === 'rgba(0,0,0,0)') {
    return '-';
  }
  return trimmed.length > 28 ? trimmed.slice(0, 28) : trimmed;
};

/**
 * Укорачивает значение CSS.
 *
 * @param value - Строка из getComputedStyle.
 * @returns Обрезанное значение.
 */
const shortStyle = (value: string): string => {
  const trimmed = value.trim();
  if (!trimmed) {
    return '-';
  }
  return trimmed.length > 16 ? trimmed.slice(0, 16) : trimmed;
};

/**
 * Ограничивает длину строки под серверный лимит.
 *
 * @param line - Исходная строка.
 * @returns До 180 символов без переводов строк.
 */
const trimLine = (line: string): string => {
  return line.replace(/\s+/g, ' ').trim().slice(0, 180);
};