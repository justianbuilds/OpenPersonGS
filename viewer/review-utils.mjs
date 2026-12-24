import fs from 'node:fs';
import {homedir} from 'node:os';
import {join, basename} from 'node:path';
import {chromium} from 'playwright-core';

export function executable() {
  const base =
    process.env.PLAYWRIGHT_BROWSERS_PATH ||
    (process.platform === 'darwin'
      ? join(homedir(), 'Library/Caches/ms-playwright')
      : join(homedir(), '.cache/ms-playwright'));
  const bins = process.env.PW_SHELL
    ? [process.env.PW_SHELL]
    : fs
        .readdirSync(base)
        .filter((n) => n.startsWith('chromium_headless_shell-'))
        .sort((a, b) => b.localeCompare(a, 'en', {numeric: true}))
        .map((d) =>
          join(
            base,
            d,
            process.platform === 'darwin'
              ? 'chrome-headless-shell-mac-' + (process.arch === 'arm64' ? 'arm64' : 'x64')
              : 'chrome-headless-shell-linux64',
            'chrome-headless-shell',
          ),
        );
  for (const b of bins) if (fs.existsSync(b) && basename(b) === 'chrome-headless-shell') return b;
  throw Error('Specify a standalone Playwright Chromium headless shell via PW_SHELL.');
}

export const launch = () =>
  chromium.launch({
    executablePath: executable(),
    headless: true,
    args:
      process.platform === 'darwin'
        ? ['--enable-gpu', '--use-angle=metal']
        : ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'],
  });
