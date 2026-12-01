import assert from 'node:assert/strict';
import test from 'node:test';
import { buildAgyPrompt, buildPrompt, buildUnityPrompt, compositeRegion, cropBack, padRgba, providerCommand, unityFit }
  from '../scripts/codex-imagegen.mjs';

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
