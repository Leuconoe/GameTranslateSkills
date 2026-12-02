#!/usr/bin/env node
// Reusable imagegen broker: one call = one imagegen edit attempt on one image.
// usage: node scripts/codex-imagegen.mjs --src <png> --out <png> --ja "<JA>" --ko "<KO>"
//          [--style "<fill/outline/shadow notes>"] [--region x,y,w,h] [--receipt <jsonl>] [--attempt N]
//          [--timeout-sec 600] [--providers codex,agy,unity] [--codex codex] [--agy <agy.exe>]
//          [--unity unity] [--unity-model gpt-image-2-6-sunburst] [--pad edge|off] [--crop-margin PX]
// - Providers are tried in order until one returns an image (default codex -> agy -> unity). A provider that
//   returns no image (rate limit, login, missing tool, no spending limits) is a preflight failure, not an
//   attempt; the next one is tried. `unity` is Unity AI via the `unity ai` CLI plugin; it spends Unity Credits
//   and runs only within the user's `unity ai consent set` limits (agy has a small quota: prefer it for logos).
// - Runs each provider in a bracket-free temp dir (the Codex sandbox can't start a shell under [...] paths).
// - Resizes the result to the source canvas; with --region only that rectangle is taken from the result,
//   every other pixel (and the source alpha outside it) is kept byte-identical.
// - Codex/agy: a source whose aspect is not 1:1/3:2/2:3 is edge-padded to the nearest one and cropped back
//   (--pad off = old stretch). --crop-margin PX (with --region) sends only the region grown by PX: use it for
//   atlases, where a full-canvas redraw (Unity AI) would change the other sprites. The receipt records crop/pad
//   and full_canvas (no --region: nothing outside the text is protected).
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

// Codex/agy return 1024x1024, 1536x1024 or 1024x1536: a source of another aspect was squashed when resized back.
// gptFit picks the nearest of those aspects; padEdge extends the source to it by repeating the edge pixels (no new
// shapes for the model to "complete"), and cropBack takes the same box back from the result (s = 1).
export function gptFit(w, h) {
  const r = w / h;
  const A = [1, 1.5, 2 / 3].reduce((a, b) => (Math.abs(Math.log(r / b)) < Math.abs(Math.log(r / a)) ? b : a));
  const W = r > A ? w : Math.max(w, Math.round(h * A));
  const H = r > A ? Math.max(h, Math.round(w / A)) : h;
  return { W, H, s: 1, x: Math.floor((W - w) / 2), y: Math.floor((H - h) / 2) };
}

export function padEdge(img, fit) {
  const out = Buffer.alloc(fit.W * fit.H * 4);
  for (let y = 0; y < fit.H; y += 1) {
    const sy = Math.min(img.height - 1, Math.max(0, y - fit.y));
    for (let x = 0; x < fit.W; x += 1) {
      const sx = Math.min(img.width - 1, Math.max(0, x - fit.x));
      img.rgba.copy(out, (y * fit.W + x) * 4, (sy * img.width + sx) * 4, (sy * img.width + sx) * 4 + 4);
    }
  }
  return out;
}

// --crop-margin: only the --region rectangle grown by m px (clamped to the canvas) is sent to the provider, so a
// full-canvas redraw (Unity AI) cannot touch other sprites of an atlas; the result is pasted back at that offset.
export function cropBox(region, margin, width, height) {
  const [x, y, w, h] = region;
  const x0 = Math.max(0, x - margin);
  const y0 = Math.max(0, y - margin);
  return [x0, y0, Math.min(width, x + w + margin) - x0, Math.min(height, y + h + margin) - y0];
}

export function cropRgba(img, [x0, y0, w, h]) {
  const rgba = Buffer.alloc(w * h * 4);
  for (let y = 0; y < h; y += 1) img.rgba.copy(rgba, y * w * 4, ((y0 + y) * img.width + x0) * 4, ((y0 + y) * img.width + x0 + w) * 4);
  return { width: w, height: h, rgba };
}

export function pasteRgba(img, patch, [x0, y0, w, h]) {
  const out = Buffer.from(img.rgba);
  for (let y = 0; y < h; y += 1) patch.copy(out, ((y0 + y) * img.width + x0) * 4, y * w * 4, (y + 1) * w * 4);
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
  const padMode = option(args, 'pad') ?? 'edge';
  const cropMargin = option(args, 'crop-margin');
  if (!['edge', 'off'].includes(padMode)) throw new Error('--pad must be edge or off');
  if (cropMargin !== undefined && !region) throw new Error('--crop-margin needs --region');

  const srcBuf = fs.readFileSync(src);
  const srcImg = decodePngRgba(srcBuf);
  const crop = cropMargin !== undefined ? cropBox(region, Number(cropMargin), srcImg.width, srcImg.height) : null;
  const sendImg = crop ? cropRgba(srcImg, crop) : srcImg; // what the provider sees
  const gfit = gptFit(sendImg.width, sendImg.height);
  const gpad = padMode === 'edge' && (gfit.W !== sendImg.width || gfit.H !== sendImg.height);
  const base = { ja, ko, style, width: gpad ? gfit.W : sendImg.width, height: gpad ? gfit.H : sendImg.height };
  const tries = [];
  let work;
  let genName;
  let provider;
  let prompt;
  const fit = unityFit(sendImg.width, sendImg.height);
  for (const name of providers) {
    work = fs.mkdtempSync(path.join(os.tmpdir(), `gt-imagegen-${name}-`));
    if (name === 'unity') fs.writeFileSync(path.join(work, 'in.png'), encodePngRgba(fit.W, fit.H, padRgba(sendImg, fit)));
    else if (gpad) fs.writeFileSync(path.join(work, 'in.png'), encodePngRgba(gfit.W, gfit.H, padEdge(sendImg, gfit)));
    else if (crop) fs.writeFileSync(path.join(work, 'in.png'), encodePngRgba(sendImg.width, sendImg.height, sendImg.rgba));
    else fs.copyFileSync(src, path.join(work, 'in.png'));
    prompt = name === 'agy' ? buildAgyPrompt(base) : name === 'unity' ? buildUnityPrompt(base) : buildPrompt(base);
    const [cmd, argv] = providerCommand(name, { prompt, work, timeoutSec, codex, agy, unity, unityModel, fit,
      background: hasAlpha(sendImg) ? 'transparent' : 'opaque' });
    // unity's --wait covers polling only; leave room for its upload and download.
    const killAfter = (timeoutSec + (name === 'unity' ? 600 : 0)) * 1000;
    const run = spawnSync(cmd, argv, { cwd: work, encoding: 'utf8', timeout: killAfter, windowsHide: true });
    genName = newestPng(work);
    tries.push({ provider: name, exit: run.status, error: run.error?.message,
      tail: `${run.stdout ?? ''}${run.stderr ?? ''}`.slice(-600), work, image: Boolean(genName) });
    if (genName) { provider = name; break; }
  }
  const record = { time: new Date().toISOString(), src, src_sha256: sha256(srcBuf), ja, ko, style, region,
    crop, pad: gpad ? [gfit.W, gfit.H] : null, full_canvas: !region,
    attempt, providers, provider, prompt, tries, work };
  if (!genName) {
    record.result = 'no-image (preflight failure on every provider, not counted as an attempt)';
  } else {
    const genBuf = fs.readFileSync(path.join(work, genName));
    const gen = decodePngRgba(genBuf);
    const sw = sendImg.width;
    const sh = sendImg.height;
    let rgba = provider === 'unity' ? cropBack(gen, fit, sw, sh)
      : gpad ? cropBack(gen, gfit, sw, sh)
        : gen.width === sw && gen.height === sh ? Buffer.from(gen.rgba)
          : Buffer.from(resizeRgbaBilinear(gen.rgba, gen.width, gen.height, sw, sh));
    if (crop) rgba = pasteRgba(srcImg, rgba, crop);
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
