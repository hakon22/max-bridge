/**
 * Проверяет выравнивание ленты в превью на ширине телефона.
 * Запуск из web/: npm run test:align (нужен уже открытый dev-сервер на 3021).
 */
import { mkdir } from 'node:fs/promises';

import { chromium } from 'playwright-core';

const base = process.env.ALIGN_URL ?? 'http://127.0.0.1:3021/?preview=1';
const outDir = process.env.ALIGN_OUT ?? '/opt/cursor/artifacts';
const kinds = ['text', 'reply', 'photo', 'video', 'sticker', 'voice', 'file'];

const browser = await chromium.launch({
  channel: 'chrome',
  args: [
    '--no-sandbox',
    '--disable-dev-shm-usage',
    '--use-fake-ui-for-media-stream',
    '--use-fake-device-for-media-stream',
  ],
});
const page = await browser.newPage({
  viewport: { width: 390, height: 844 },
  deviceScaleFactor: 2,
});

const failures = [];

try {
  await page.goto(base, { waitUntil: 'networkidle' });
  await page.getByText('Анна', { exact: true }).click();
  await page.locator('[data-kind="file"][data-side="own"]').waitFor();
  await page.waitForTimeout(400);

  const report = await page.evaluate(() => {
    const body = document.querySelector('.thread-body');
    const nodes = [...document.querySelectorAll('[data-kind]')];
    if (!body) {
      return { error: 'нет ленты', rows: [] };
    }
    const box = body.getBoundingClientRect();
    const rows = nodes.map((node, index) => {
      const rect = node.getBoundingClientRect();
      const previous = index > 0 ? nodes[index - 1].getBoundingClientRect() : null;
      const image = node.querySelector('.bubble-media, .video-card, .sticker');
      const imageRect = image ? image.getBoundingClientRect() : null;
      const button = node.querySelector('.voice-play');
      const glyph = node.querySelector('.voice-glyph');
      let playDx = null;
      let playDy = null;
      if (button && glyph) {
        const buttonBox = button.getBoundingClientRect();
        const glyphBox = glyph.getBoundingClientRect();
        playDx =
          glyphBox.left +
          glyphBox.width / 2 -
          (buttonBox.left + buttonBox.width / 2);
        playDy =
          glyphBox.top +
          glyphBox.height / 2 -
          (buttonBox.top + buttonBox.height / 2);
      }
      return {
        kind: node.getAttribute('data-kind'),
        side: node.getAttribute('data-side'),
        follow: node.getAttribute('data-follow'),
        left: rect.left,
        right: rect.right,
        top: rect.top,
        width: rect.width,
        gap: previous ? rect.top - previous.bottom : null,
        imageRight: imageRect ? imageRect.right - rect.right : null,
        imageLeft: imageRect ? imageRect.left - rect.left : null,
        imageWidth: imageRect ? imageRect.width : null,
        imageHeight: imageRect ? imageRect.height : null,
        playDx,
        playDy,
      };
    });
    const meta = document.querySelector('[data-kind="text"][data-side="own"] .meta');
    const checks = meta?.querySelector('.checks');
    let checkGap = null;
    let checkLines = 0;
    if (meta && checks) {
      const text = [...meta.childNodes].find(
        node => node.nodeType === Node.TEXT_NODE && node.textContent.trim(),
      );
      if (text) {
        const range = document.createRange();
        range.selectNodeContents(text);
        checkGap = checks.getBoundingClientRect().left - range.getBoundingClientRect().right;
      }
      checkLines = checks.querySelectorAll('polyline').length;
    }
    const voices = nodes
      .filter(node => node.getAttribute('data-kind') === 'voice')
      .map(node => node.querySelector('.voice')?.getBoundingClientRect().width ?? 0);
    return {
      bodyLeft: box.left,
      bodyRight: box.right,
      bodyWidth: box.width,
      rows,
      checkGap,
      checkLines,
      voices,
    };
  });

  if (report.error) {
    failures.push(report.error);
  } else {
    const seen = new Set(report.rows.map(row => `${row.kind}:${row.side}`));
    for (const kind of kinds) {
      for (const side of ['in', 'own']) {
        if (!seen.has(`${kind}:${side}`)) {
          failures.push(`нет ${kind} ${side}`);
        }
      }
    }
    if (!seen.has('service:service')) {
      failures.push('нет служебного сообщения');
    }
    for (const row of report.rows) {
      const label = `${row.kind}/${row.side}`;
      if (row.side === 'own' && Math.abs(row.right - report.bodyRight) > 2) {
        failures.push(
          `${label} не у правого края: right=${row.right.toFixed(1)} body=${report.bodyRight.toFixed(1)}`,
        );
      }
      if (row.side === 'in' && Math.abs(row.left - report.bodyLeft) > 2) {
        failures.push(
          `${label} не у левого края: left=${row.left.toFixed(1)} body=${report.bodyLeft.toFixed(1)}`,
        );
      }
      if (row.side === 'service') {
        const mid = row.left + row.width / 2;
        const center = report.bodyLeft + report.bodyWidth / 2;
        if (Math.abs(mid - center) > 8) {
          failures.push(`${label} не по центру`);
        }
      }
      if (row.kind !== 'service' && row.width > report.bodyWidth * 0.8 + 2) {
        failures.push(`${label} шире 80%: ${row.width.toFixed(0)} / ${report.bodyWidth.toFixed(0)}`);
      }
      if (row.follow === 'same' && row.gap !== null && (row.gap < 3 || row.gap > 7)) {
        failures.push(`${label} зазор той же стороны ${row.gap.toFixed(1)}px`);
      }
      if (row.follow === 'break' && row.gap !== null && (row.gap < 9 || row.gap > 16)) {
        failures.push(`${label} зазор смены стороны ${row.gap.toFixed(1)}px`);
      }
      if (
        (row.kind === 'photo' || row.kind === 'video') &&
        row.imageWidth !== null &&
        Math.abs(row.imageWidth - row.width) > 2
      ) {
        failures.push(
          `${label} медиа ${row.imageWidth.toFixed(0)}px в пузыре ${row.width.toFixed(0)}px`,
        );
      }
      if (
        row.kind === 'photo' &&
        row.imageWidth !== null &&
        row.imageHeight !== null &&
        Math.abs(row.height - row.imageHeight) > 16
      ) {
        failures.push(
          `${label} пузырь ${row.height.toFixed(0)}px выше картинки ${row.imageHeight.toFixed(0)}px`,
        );
      }
      if (row.imageRight !== null && (row.imageRight > 1 || row.imageLeft < -1)) {
        failures.push(
          `${label} медиа вылезает: left ${row.imageLeft.toFixed(1)} right ${row.imageRight.toFixed(1)}`,
        );
      }
      if (row.kind === 'sticker' && row.imageWidth !== null) {
        if (row.imageWidth < 160 || row.imageWidth > 200) {
          failures.push(`${label} стикер ${row.imageWidth.toFixed(0)}px`);
        }
      }
      if (row.playDx !== null && (row.playDx < 0 || row.playDx > 3 || Math.abs(row.playDy) > 1)) {
        failures.push(
          `${label} значок play dx=${row.playDx.toFixed(1)} dy=${row.playDy.toFixed(1)}`,
        );
      }
    }
    if (report.checkLines !== 2) {
      failures.push(`галочки: ${report.checkLines} линий`);
    }
    if (report.checkGap === null || report.checkGap < 0 || report.checkGap > 8) {
      failures.push(`зазор галочек ${report.checkGap}`);
    }
    if (report.voices.length >= 2 && report.voices[1] - report.voices[0] < 30) {
      failures.push(`ширина голосовых ${report.voices.join(', ')}`);
    }
    for (const width of report.voices) {
      if (width < 190 || width > report.bodyWidth * 0.75 + 4) {
        failures.push(`голосовое ${width.toFixed(0)}px`);
      }
    }
    console.log(JSON.stringify(report, null, 2));
  }

  await mkdir(outDir, { recursive: true });
  const thread = page.locator('.thread');
  await thread.hover();
  for (let step = 0; step < 12; step += 1) {
    await page.mouse.wheel(0, -500);
    await page.waitForTimeout(40);
  }
  await page.screenshot({ path: `${outDir}/r9-align-top.png` });
  for (let step = 0; step < 4; step += 1) {
    await page.mouse.wheel(0, 350);
    await page.waitForTimeout(40);
  }
  await page.screenshot({ path: `${outDir}/r9-align-mid.png` });
  for (let step = 0; step < 12; step += 1) {
    await page.mouse.wheel(0, 500);
    await page.waitForTimeout(40);
  }
  await page.screenshot({ path: `${outDir}/r9-align-bottom.png` });

  const mic = page.getByRole('button', { name: 'голосовое' });
  await mic.click();
  await page.getByText('Удерживайте, чтобы записать').waitFor();
  await page.screenshot({ path: `${outDir}/r10-mic-hint.png` });

  const chrome = await page.evaluate(() => {
    const button = document.querySelector('button.mic');
    const html = getComputedStyle(document.documentElement);
    const body = getComputedStyle(document.body);
    const root = document.getElementById('root');
    const rootStyle = root ? getComputedStyle(root) : null;
    const thread = document.querySelector('.thread');
    return {
      touch: button ? getComputedStyle(button).touchAction : '',
      overscroll: body.overscrollBehavior,
      htmlOverscroll: html.overscrollBehavior,
      htmlOverflow: html.overflow,
      bodyOverflow: body.overflow,
      rootOverflow: rootStyle ? rootStyle.overflow : '',
      threadOverscroll: thread ? getComputedStyle(thread).overscrollBehavior : '',
    };
  });
  if (chrome.touch !== 'none') {
    failures.push(`у микрофона touch-action ${chrome.touch}`);
  }
  if (
    chrome.overscroll !== 'none' ||
    chrome.htmlOverscroll !== 'none' ||
    chrome.threadOverscroll !== 'none'
  ) {
    failures.push('жест может всплыть в WebView');
  }
  if (chrome.htmlOverflow !== 'hidden' || chrome.bodyOverflow !== 'hidden' || chrome.rootOverflow !== 'hidden') {
    failures.push(
      `страница прокручивается: html ${chrome.htmlOverflow}, body ${chrome.bodyOverflow}, root ${chrome.rootOverflow}`,
    );
  }
  const safePad = await page.evaluate(() => {
    const bar =
      document.querySelector('.chat-float-head') ||
      document.querySelector('.topbar');
    const root = document.documentElement;
    root.style.setProperty('--tg-safe-area-inset-top', '10px');
    root.style.setProperty('--tg-content-safe-area-inset-top', '20px');
    const value = bar ? getComputedStyle(bar).paddingTop : '';
    root.style.removeProperty('--tg-safe-area-inset-top');
    root.style.removeProperty('--tg-content-safe-area-inset-top');
    return value;
  });
  if (safePad !== '38px') {
    failures.push(`шапка не учитывает безопасную зону: ${safePad}`);
  }

  const box = await mic.boundingBox();
  if (box) {
    const x = box.x + box.width / 2;
    const y = box.y + box.height / 2;
    const address = page.url();
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.waitForTimeout(700);
    const holding = await page.evaluate(
      () => document.body.classList.contains('voice-hold') && Boolean(document.querySelector('.rec-bar')),
    );
    if (!holding) {
      failures.push('удержание не начало запись');
    }
    await page.screenshot({ path: `${outDir}/r10-mic-hold.png` });
    await page.mouse.move(x, y - 120);
    await page.waitForTimeout(200);
    await page.mouse.up();
    await page.getByRole('button', { name: 'отправить' }).waitFor();
    await page.screenshot({ path: `${outDir}/r10-mic-lock.png` });
    if (page.url() !== address) {
      failures.push('сдвиг вверх закрыл страницу');
    }
    const lockedLog = await page.evaluate(() => sessionStorage.getItem('mb-voice-gesture') || '');
    if (!lockedLog.includes('lock')) {
      failures.push(`сдвиг вверх не попал в журнал: ${lockedLog}`);
    }
    await page.getByRole('button', { name: 'отмена' }).click();
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.waitForTimeout(700);
    await page.mouse.move(x - 160, y);
    await page.waitForTimeout(200);
    await page.mouse.up();
    await page.waitForTimeout(200);
    const cancelled = await page.evaluate(() => !document.querySelector('.rec-bar'));
    if (!cancelled) {
      failures.push('сдвиг влево не отменил запись');
    }
    if (page.url() !== address) {
      failures.push('сдвиг влево закрыл страницу');
    }
    const cancelLog = await page.evaluate(() => sessionStorage.getItem('mb-voice-gesture') || '');
    if (!cancelLog.includes('cancel')) {
      failures.push(`сдвиг влево не попал в журнал: ${cancelLog}`);
    }
    await page.getByRole('heading', { name: 'Анна' }).waitFor();
    await page.screenshot({ path: `${outDir}/r11-mic-cancel.png` });
  }

  await page.goto(`${base}&loading=1`, { waitUntil: 'networkidle' });
  await page.getByText('Анна', { exact: true }).click();
  await page.locator('.thread-loading .ant-spin').waitFor();
  await page.screenshot({ path: `${outDir}/r10-loading.png` });
} finally {
  await browser.close();
}

if (failures.length > 0) {
  console.error(failures.join('\n'));
  process.exit(1);
}
console.log('alignment ok');
