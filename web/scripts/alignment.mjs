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
  args: ['--no-sandbox', '--disable-dev-shm-usage'],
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
    return {
      bodyLeft: box.left,
      bodyRight: box.right,
      bodyWidth: box.width,
      rows,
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
} finally {
  await browser.close();
}

if (failures.length > 0) {
  console.error(failures.join('\n'));
  process.exit(1);
}
console.log('alignment ok');
