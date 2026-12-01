#!/usr/bin/env node
// Reusable imagegen broker: one call = one imagegen edit attempt on one image.
// usage: node scripts/codex-imagegen.mjs --src <png> --out <png> --ja "<JA>" --ko "<KO>"
//          [--style "<fill/outline/shadow notes>"] [--region x,y,w,h] [--receipt <jsonl>] [--attempt N]
//          [--timeout-sec 600] [--providers codex,agy,unity] [--codex codex] [--agy <agy.exe>]
//          [--unity unity] [--unity-model gpt-image-2-6-sunburst]
// - Providers are tried in order until one returns an image (default codex -> agy -> unity). A provider that
//   returns no image (rate limit, login, missing tool, no spending limits) is a preflight failure, not an
//   attempt; the next one is tried. `unity` is Unity AI via the `unity ai` CLI plugin; it spends Unity Credits
//   and runs only within the user's `unity ai consent set` limits (agy has a small quota: prefer it for logos).
// - Runs each provider in a bracket-free temp dir (the Codex sandbox can't start a shell under [...] paths).
// - Resizes the result to the source canvas; with --region only that rectangle is taken from the result,
//   every other pixel (and the source alpha outside it) is kept byte-identical.
// - Appends one JSON line to --receipt (provenance) and prints one JSON line. Exit 1 if no image came back
//   (that run is not an attempt; record it as a preflight failure).
import crypto from 'node:crypto';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { option, parseArgs, requiredOption } from './lib/args.mjs';
import { decodePngRgba, encodePngRgba, resizeRgbaBilinear } from './lib/png-rgba.mjs';

const sha256 = (b) => crypto.createHash('sha256').update(b).digest('hex');

export function buildPrompt({ ja, ko, style, width, height }) {
  return 'Use your built-in image generation tool to edit the attached image: replace ONLY the Japanese lettering '
    + `「${ja}」 with the Korean 「${ko}」 in exactly the same lettering style`
    + (style ? ` (${style})` : '')
    + `. Keep every non-text pixel, ornament, layout, colors, the ${width}x${height} canvas and transparency unchanged. `
    + 'Save the result as out.png in the current directory. Reply only with the saved path.';
}

// Antigravity CLI: its image-generator subagent does the edit; same task text, explicit input/output names.
export const buildAgyPrompt = (args) => `Use the image-generator subagent. The input image is ./in.png. ${buildPrompt(args)}`;

// Unity AI image model (`unity ai generate`): a plain edit instruction, no tool/file talk.
export const buildUnityPrompt = ({ ja, ko, style }) => 'Edit this image: replace ONLY the Japanese lettering '
  + `「${ja}」 with the Korean 「${ko}」 in exactly the same lettering style` + (style ? ` (${style})` : '')
  + '. Keep every other pixel, ornament, layout, colors, position and transparency unchanged. '
  + 'Where the Korean is shorter than the Japanese, fill the freed space with the plain surrounding background: '
  + 'add no new shapes, blobs, glows or highlights. '
  + 'Spell every Hangul syllable exactly as given and keep it clearly legible.';

// GPT-image limits on Unity AI: each side >= 256, aspect <= 3:1, sides multiples of 16. The source is scaled by
// an integer s and centred on a transparent canvas; the result is cropped back from the same box.
export function unityFit(w, h) {
  const s = Math.max(1, Math.ceil(256 / Math.min(w, h)));
  let W = w * s;
  let H = h * s;
  if (W > 3 * H) H = Math.ceil(W / 3);
  if (H > 3 * W) W = Math.ceil(H / 3);
  W = Math.ceil(W / 16) * 16;
  H = Math.ceil(H / 16) * 16;
  return { W, H, s, x: Math.floor((W - w * s) / 2), y: Math.floor((H - h * s) / 2) };
}

export function padRgba(img, fit) {
  const scaled = resizeRgbaBilinear(img.rgba, img.width, img.height, img.width * fit.s, img.height * fit.s);
  const out = Buffer.alloc(fit.W * fit.H * 4);
  const rowBytes = img.width * fit.s * 4;
  for (let y = 0; y < img.height * fit.s; y += 1) {
    Buffer.from(scaled.buffer, scaled.byteOffset + y * rowBytes, rowBytes).copy(out, ((fit.y + y) * fit.W + fit.x) * 4);
  }
  return out;
}

export function cropBack(gen, fit, width, height) {
  const full = gen.width === fit.W && gen.height === fit.H ? Buffer.from(gen.rgba)
    : Buffer.from(resizeRgbaBilinear(gen.rgba, gen.width, gen.height, fit.W, fit.H));
  const bw = width * fit.s;
  const bh = height * fit.s;
  const box = Buffer.alloc(bw * bh * 4);
  for (let y = 0; y < bh; y += 1) full.copy(box, y * bw * 4, ((fit.y + y) * fit.W + fit.x) * 4, ((fit.y + y) * fit.W + fit.x + bw) * 4);
  return Buffer.from(resizeRgbaBilinear(box, bw, bh, width, height));
}

const hasAlpha = (img) => img.rgba.some((v, i) => i % 4 === 3 && v < 255);

const DEFAULT_AGY = path.join(process.env.LOCALAPPDATA ?? '', 'agy', 'bin', 'agy.exe');

export function providerCommand(name, { prompt, work, timeoutSec, codex, agy, unity = 'unity', unityModel, fit, background }) {
  if (name === 'unity') {
    // No --yes: the run proceeds only within the user's `unity ai consent set` spending limits, else it is
    // refused before submission (no image -> preflight failure, nothing charged).
    return [unity, ['ai', 'generate', '--model', unityModel, '--prompt', prompt, '--ref', 'in.png',
      '--param', `width=${fit.W}`, '--param', `height=${fit.H}`, '--param', `background=${background}`,
      '--out', 'out.png', '--format', 'ndjson', '--wait', String(timeoutSec)]];
  }
  if (name === 'codex') {
    // -i is variadic and would swallow a trailing prompt, so the prompt goes first.
    return [codex, ['exec', '--skip-git-repo-check', '-s', 'workspace-write', '-C', work, prompt, '-i', path.join(work, 'in.png')]];
  }
  if (name === 'agy') {
    return [agy, ['-p', prompt, '--dangerously-skip-permissions', '--print-timeout', `${timeoutSec}s`]];
  }
  throw new Error(`unknown imagegen provider: ${name}`);
}

export function newestPng(work) {
  const pngs = fs.readdirSync(work).filter((f) => f.toLowerCase().endsWith('.png') && f !== 'in.png');
  return pngs.includes('out.png') ? 'out.png' : pngs.sort((a, b) =>
    fs.statSync(path.join(work, b)).mtimeMs - fs.statSync(path.join(work, a)).mtimeMs)[0];
}

export function compositeRegion(src, gen, region) {
  const out = Buffer.from(src.rgba);
  const [x0, y0, w, h] = region;
  for (let y = Math.max(0, y0); y < Math.min(src.height, y0 + h); y += 1) {
    const start = (y * src.width + Math.max(0, x0)) * 4;
    const end = (y * src.width + Math.min(src.width, x0 + w)) * 4;
    gen.copy(out, start, start, end);
  }
  return out;
}

function main() {
  const args = parseArgs(process.argv.slice(2));
  const src = path.resolve(requiredOption(args, 'src'));
  const out = path.resolve(requiredOption(args, 'out'));
  const ja = requiredOption(args, 'ja');
  const ko = requiredOption(args, 'ko');
  const style = option(args, 'style');
  const region = option(args, 'region')?.split(',').map(Number);
  const receipt = option(args, 'receipt');
  const attempt = Number(option(args, 'attempt') ?? 1);
  const timeoutSec = Number(option(args, 'timeout-sec') ?? 600);
  const providers = (option(args, 'providers') ?? 'codex,agy,unity').split(',').map((s) => s.trim()).filter(Boolean);
  const codex = option(args, 'codex') ?? 'codex';
  const agy = option(args, 'agy') ?? DEFAULT_AGY;
  const unity = option(args, 'unity') ?? 'unity';
  const unityModel = option(args, 'unity-model') ?? 'gpt-image-2-6-sunburst';

  const srcBuf = fs.readFileSync(src);
  const srcImg = decodePngRgba(srcBuf);
  const base = { ja, ko, style, width: srcImg.width, height: srcImg.height };
  const tries = [];
  let work;
  let genName;
  let provider;
  let prompt;
  const fit = unityFit(srcImg.width, srcImg.height);
  for (const name of providers) {
    work = fs.mkdtempSync(path.join(os.tmpdir(), `gt-imagegen-${name}-`));
    if (name === 'unity') fs.writeFileSync(path.join(work, 'in.png'), encodePngRgba(fit.W, fit.H, padRgba(srcImg, fit)));
    else fs.copyFileSync(src, path.join(work, 'in.png'));
    prompt = name === 'agy' ? buildAgyPrompt(base) : name === 'unity' ? buildUnityPrompt(base) : buildPrompt(base);
    const [cmd, argv] = providerCommand(name, { prompt, work, timeoutSec, codex, agy, unity, unityModel, fit,
      background: hasAlpha(srcImg) ? 'transparent' : 'opaque' });
    // unity's --wait covers polling only; leave room for its upload and download.
    const killAfter = (timeoutSec + (name === 'unity' ? 600 : 0)) * 1000;
    const run = spawnSync(cmd, argv, { cwd: work, encoding: 'utf8', timeout: killAfter, windowsHide: true });
    genName = newestPng(work);
    tries.push({ provider: name, exit: run.status, error: run.error?.message,
      tail: `${run.stdout ?? ''}${run.stderr ?? ''}`.slice(-600), work, image: Boolean(genName) });
    if (genName) { provider = name; break; }
  }
  const record = { time: new Date().toISOString(), src, src_sha256: sha256(srcBuf), ja, ko, style, region,
    attempt, providers, provider, prompt, tries, work };
  if (!genName) {
    record.result = 'no-image (preflight failure on every provider, not counted as an attempt)';
  } else {
    const genBuf = fs.readFileSync(path.join(work, genName));
    const gen = decodePngRgba(genBuf);
    let rgba = provider === 'unity' ? cropBack(gen, fit, srcImg.width, srcImg.height)
      : gen.width === srcImg.width && gen.height === srcImg.height ? Buffer.from(gen.rgba)
        : Buffer.from(resizeRgbaBilinear(gen.rgba, gen.width, gen.height, srcImg.width, srcImg.height));
    if (region) rgba = compositeRegion(srcImg, rgba, region);
    const outBuf = encodePngRgba(srcImg.width, srcImg.height, rgba);
    fs.mkdirSync(path.dirname(out), { recursive: true });
    fs.writeFileSync(`${out}.tmp`, outBuf);
    fs.renameSync(`${out}.tmp`, out);
    Object.assign(record, { result: 'ok', origin: 'imagegen', raw: path.join(work, genName),
      raw_sha256: sha256(genBuf), raw_size: [gen.width, gen.height], out, out_sha256: sha256(outBuf) });
  }
  if (receipt) fs.appendFileSync(receipt, `${JSON.stringify(record)}\n`);
  console.log(JSON.stringify({ result: record.result, provider, out: record.out, out_sha256: record.out_sha256 }));
  process.exit(record.result === 'ok' ? 0 : 1);
}

if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) main();
