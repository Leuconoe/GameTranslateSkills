import assert from 'node:assert/strict';
import test from 'node:test';
import { buildAgyPrompt, buildPrompt, buildUnityPrompt, compositeRegion, cropBack, cropBox, cropRgba, gptFit, padEdge,
  padRgba, pasteRgba, providerCommand, unityFit } from '../scripts/codex-imagegen.mjs';

test('unity fit meets the GPT-image limits and pad/crop round-trips the source', () => {
  for (const [w, h] of [[432, 88], [620, 144], [1920, 1088], [40, 40], [3000, 200]]) {
    const f = unityFit(w, h);
    assert.ok(f.W >= 256 && f.H >= 256 && f.W % 16 === 0 && f.H % 16 === 0, `${w}x${h}`);
    assert.ok(Math.max(f.W, f.H) / Math.min(f.W, f.H) <= 3 + 1e-9, `${w}x${h} aspect`);
    assert.ok(f.x >= 0 && f.y >= 0 && f.x + w * f.s <= f.W && f.y + h * f.s <= f.H, `${w}x${h} box`);
  }
  assert.deepEqual(unityFit(432, 88), { W: 1296, H: 432, s: 3, x: 0, y: 84 });
  const img = { width: 4, height: 2, rgba: Buffer.from(Array.from({ length: 32 }, (_, i) => i * 7 % 256)) };
  const fit = unityFit(4, 2);
  const back = cropBack({ width: fit.W, height: fit.H, rgba: padRgba(img, fit) }, fit, 4, 2);
  assert.equal(back.length, 32);
  assert.ok(back.every((v, i) => Math.abs(v - img.rgba[i]) <= 40));
});

test('unity provider runs `unity ai generate` on the padded canvas without --yes', () => {
  const [c, a] = providerCommand('unity', { prompt: 'P', work: 'W', timeoutSec: 600, unity: 'unity',
    unityModel: 'gpt-image-2-6-sunburst', fit: { W: 1296, H: 432 }, background: 'transparent' });
  assert.equal(c, 'unity');
  assert.deepEqual(a.slice(0, 4), ['ai', 'generate', '--model', 'gpt-image-2-6-sunburst']);
  assert.ok(a.includes('width=1296') && a.includes('height=432') && a.includes('background=transparent'));
  assert.ok(!a.includes('--yes'));
  assert.match(buildUnityPrompt({ ja: 'あ', ko: '아' }), /「あ」 with the Korean 「아」.*Hangul/s);
});

test('each provider gets its own command; agy is told to use its image subagent on in.png', () => {
  const opts = { prompt: 'P', work: 'W', timeoutSec: 600, codex: 'codex', agy: 'agy.exe' };
  const [c, cargs] = providerCommand('codex', opts);
  assert.equal(c, 'codex');
  assert.deepEqual(cargs.slice(0, 1), ['exec']);
  assert.ok(cargs.indexOf('P') < cargs.indexOf('-i'));
  const [a, aargs] = providerCommand('agy', opts);
  assert.equal(a, 'agy.exe');
  assert.deepEqual(aargs, ['-p', 'P', '--dangerously-skip-permissions', '--print-timeout', '600s']);
  assert.throws(() => providerCommand('nope', opts), /unknown imagegen provider/);
  assert.match(buildAgyPrompt({ ja: 'あ', ko: '아', width: 8, height: 8 }), /image-generator subagent.*in\.png.*out\.png/s);
});

test('prompt names the text swap, canvas and output file', () => {
  const p = buildPrompt({ ja: 'ノーマルED', ko: '노멀 ED', style: 'white outline', width: 64, height: 32 });
  assert.match(p, /「ノーマルED」 with the Korean 「노멀 ED」/);
  assert.match(p, /64x32 canvas/);
  assert.match(p, /out\.png/);
});

test('only the region comes from the generated image', () => {
  const src = { width: 4, height: 2, rgba: Buffer.alloc(4 * 2 * 4, 1) };
  const gen = Buffer.alloc(4 * 2 * 4, 9);
  const out = compositeRegion(src, gen, [1, 0, 2, 1]);
  const px = (x, y) => out[(y * 4 + x) * 4];
  assert.deepEqual([px(0, 0), px(1, 0), px(2, 0), px(3, 0), px(1, 1)], [1, 9, 9, 1, 1]);
});

test('codex/agy: non-3:2 sources are edge-padded to the nearest GPT aspect and cropped back, not squashed', () => {
  assert.deepEqual(gptFit(400, 100), { W: 400, H: 267, s: 1, x: 0, y: 83 }); // 4:1 -> 3:2
  assert.deepEqual(gptFit(100, 100), { W: 100, H: 100, s: 1, x: 0, y: 0 });
  assert.deepEqual(gptFit(90, 300), { W: 200, H: 300, s: 1, x: 55, y: 0 }); // tall -> 2:3
  const img = { width: 3, height: 1, rgba: Buffer.from([1, 2, 3, 255, 4, 5, 6, 255, 7, 8, 9, 255]) };
  const f = gptFit(3, 1);
  const padded = padEdge(img, f);
  assert.equal(padded.length, f.W * f.H * 4);
  assert.deepEqual([...padded.subarray(0, 4)], [1, 2, 3, 255]); // top rows repeat the edge, no transparent band
  const back = cropBack({ width: f.W * 2, height: f.H * 2, rgba: padEdge(img, { ...f, W: f.W * 2, H: f.H * 2 }) }, f, 3, 1);
  assert.equal(back.length, 12);
});

test('--crop-margin sends only the grown region and pastes the result back', () => {
  assert.deepEqual(cropBox([5, 5, 4, 2], 3, 10, 8), [2, 2, 8, 6]); // clamped to the canvas
  const src = { width: 4, height: 3, rgba: Buffer.from(Array.from({ length: 48 }, (_, i) => i)) };
  const c = cropRgba(src, [1, 1, 2, 2]);
  assert.deepEqual([...c.rgba.subarray(0, 4)], [20, 21, 22, 23]);
  const out = pasteRgba(src, Buffer.alloc(16, 200), [1, 1, 2, 2]);
  assert.equal(out[(1 * 4 + 1) * 4], 200);
  assert.equal(out[0], 0);
  assert.equal(out[(2 * 4 + 3) * 4], 44);
});
