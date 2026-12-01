#!/usr/bin/env python3
"""tid_finalize.py - write edited PNGs back into game TID textures / TID containers and QA them (shared tool).
Promoted 2026-11-30 from the VARIABLE BARRICADE title-local vb_typeset_finalize.py (second user: Sullyland).

  python -I -X utf8 tid_finalize.py <IT> [--out <dir>]... [--order <key>=<rgba|bgra|argb|abgr>]...
  python -I -X utf8 tid_finalize.py prep <IT> <P>/10_extract <key ...> | @<IMAGE_PLAN.tsv>
        reference/<C> byte copies + source_png/<key>.png (decoded) for typeset/imagegen keys; romfs/<rel>.png keys
        become ROMFS/<rel> (loose romfs PNG)
  python -I -X utf8 tid_finalize.py selftest

<IT> = image_translation root holding reference/<C> (byte-exact source containers), source_png/<key>.png (decoded
source), final/ (written here; a previous final/ moves to superseded/final-<stamp>), reports/TYPESET_QA.tsv.
--out dirs hold edited PNGs (earlier dirs win per key): <key> = <C> for a TID, <C>@<offset> for a TID inside a
container (.CL3), ROMFS/<rel> for a loose romfs PNG (reference ROMFS/<rel>.png, saved in the source PNG mode).
A sibling <dir>/../reports/<key>.json (typeset_spec report) adds its residual / changed-outside-roi checks;
keys without one (imagegen output) get them as n/a. Default --out: typeset/out.
QA per key: same canvas/format/file size; untouched 4x4 blocks and every byte outside the edited TID payloads
identical to the reference container; round-trip decode error over edited pixels (premultiplied p99 <= 64);
the report (when present) has residual_rows == [] and changed_outside_roi_px == 0. Exit 1 on any QA failure.
"""
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tid_image as T  # noqa: E402


def finalize(IT, outs, order=None):
    IT, order = Path(IT), order or {}
    REF, SRC, FIN, REPD = IT / 'reference', IT / 'source_png', IT / 'final', IT / 'reports'
    if FIN.exists():
        dst = IT / 'superseded' / f'final-{time.strftime("%Y%m%d_%H%M%S")}'
        dst.parent.mkdir(parents=True, exist_ok=True)
        FIN.rename(dst)
    pick = {}  # key -> (png, report or None)
    for od in map(Path, outs):
        for p in od.rglob('*.png'):
            k = p.relative_to(od).as_posix()[:-4]
            rp = od.parent / 'reports' / f'{k}.json'
            pick.setdefault(k, (p, rp if rp.exists() else None))
    groups = defaultdict(list)
    for k in sorted(pick):
        c, _, off = k.partition('@') if not k.startswith('ROMFS/') else (k, '', '')
        groups[c].append((int(off) if off else 0, k))
    rows, bad = [], 0

    def rep_of(k):
        rp = pick[k][1]
        return json.loads(rp.read_text(encoding='utf-8')) if rp else None

    for c, items in sorted(groups.items()):
        romfs = c.startswith('ROMFS/')
        if romfs or (REF / c).read_bytes()[:4] == b'\x89PNG':  # loose romfs PNG, or a PNG entry inside a CPK
            k = items[0][1]
            src = REF / (c + '.png' if romfs else c)
            mode = Image.open(src).mode
            o = Image.open(pick[k][0]).convert(mode)
            dst = FIN / (f'{k}.png' if romfs else c)
            dst.parent.mkdir(parents=True, exist_ok=True)
            o.save(dst)
            err = int(np.abs(np.array(Image.open(dst).convert('RGBA')).astype(int) -
                             np.array(o.convert('RGBA')).astype(int)).max())
            rep = rep_of(k)
            ok = err == 0 and Image.open(dst).size == Image.open(src).size and (
                rep is None or (not rep['residual_rows'] and rep['changed_outside_roi_px'] == 0))
            rows.append([k, f'final/{dst.relative_to(FIN).as_posix()}', f'PNG {mode} {o.size[0]}x{o.size[1]}', 'same', 0, err, err,
                         len(rep['rows']) if rep else 'n/a', str(rep['residual_rows']) if rep else 'n/a',
                         rep['changed_outside_roi_px'] if rep else 'n/a', 'n/a', 'pass' if ok else 'FAIL'])
            bad += not ok
            continue
        b0 = (REF / c).read_bytes()
        b, spans = b0, []
        for off, k in items:
            hd = T.header(b0[off:])
            a = np.array(Image.open(pick[k][0]).convert('RGBA'))
            nb = T.put_rgba(b[off:], a, order=order.get(k))
            b = b[:off] + nb
            spans.append((off + hd['off'], off + hd['off'] + hd['size']))
        dst = FIN / c
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(b)
        outside, other = bytearray(b0), bytearray(b)
        for s, e in spans:
            outside[s:e] = other[s:e] = b'\0' * (e - s)
        same_outside = len(b) == len(b0) and outside == other
        for off, k in items:
            hd = T.header(b[off:])
            got = T.to_rgba(b[off:], order=order.get(k)).astype(int)
            want = np.array(Image.open(pick[k][0]).convert('RGBA')).astype(int)
            orig = np.array(Image.open(SRC / f'{k}.png').convert('RGBA')).astype(int)
            ch = (want != orig).any(2)
            if ch.any():  # premultiplied error (what is visible on screen) over the edited pixels
                e = np.abs(got[..., :3] * got[..., 3:] - want[..., :3] * want[..., 3:]) / 255
                e = np.maximum(e.max(2), np.abs(got[..., 3] - want[..., 3]))[ch]
                emax, e99 = int(e.max()), int(np.percentile(e, 99))
            else:
                emax = e99 = 0
            unchanged = int(np.abs(got - orig)[~ch].max()) if (~ch).any() else 0
            rep = rep_of(k)
            ok = same_outside and got.shape == orig.shape and e99 <= 64 and (
                rep is None or (not rep['residual_rows'] and rep['changed_outside_roi_px'] == 0))
            fmt = hd['fmt'] if isinstance(hd['fmt'], str) else hd['fmt'].decode()
            rows.append([k, f'final/{c}', f'TID {fmt} {hd["w"]}x{hd["h"]}', 'same' if len(b) == len(b0) else 'DIFF',
                         unchanged, e99, emax, len(rep['rows']) if rep else 'n/a',
                         str(rep['residual_rows']) if rep else 'n/a', rep['changed_outside_roi_px'] if rep else 'n/a',
                         'identical' if same_outside else 'DIFF', 'pass' if ok else 'FAIL'])
            bad += not ok
    hdr = ['key', 'final_path', 'format', 'file_size', 'unchanged_px_max_err', 'edited_px_p99_err',
           'edited_px_max_err', 'spec_rows', 'residual_rows', 'changed_outside_roi_px', 'bytes_outside_payload', 'qa']
    REPD.mkdir(parents=True, exist_ok=True)
    (REPD / 'TYPESET_QA.tsv').write_text('\t'.join(hdr) + '\n' + ''.join('\t'.join(map(str, r)) + '\n' for r in rows),
                                         encoding='utf-8')
    print(f'final textures: {len(groups)} containers, {len(rows)} edited images, QA fail {bad}')
    return bad


def selftest():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        IT = Path(d)
        img = np.zeros((32, 64, 4), np.uint8)
        img[...] = (200, 40, 10, 255)
        t1, t2 = T._make(64, 32, b'DXT5', img), T._make(8, 8, 'raw', np.zeros((8, 8, 4), np.uint8))
        cont = b'CL3L' + bytes(12) + t1 + b'TIDx' + t2
        (IT / 'reference/G').mkdir(parents=True)
        (IT / 'reference/G/a.tid').write_bytes(t1)
        (IT / 'reference/G/b.CL3').write_bytes(cont)
        for k, b in (('G/a.tid', t1), ('G/b.CL3@16', t1)):
            for sub in ('source_png', 'typeset/out'):
                (IT / sub / k).parent.mkdir(parents=True, exist_ok=True)
                Image.fromarray(T.to_rgba(b)).save(IT / sub / f'{k}.png')
        e = T.to_rgba(t1).copy()
        e[4:8, 8:12] = (255, 255, 255, 255)
        Image.fromarray(e).save(IT / 'typeset/out/G/b.CL3@16.png')
        (IT / 'typeset/reports/G').mkdir(parents=True)
        (IT / 'typeset/reports/G/b.CL3@16.json').write_text(
            json.dumps(dict(rows=[1], residual_rows=[], changed_outside_roi_px=0)), encoding='utf-8')
        assert finalize(IT, [IT / 'typeset/out']) == 0
        assert (IT / 'final/G/a.tid').read_bytes() == t1  # unedited PNG -> byte-identical TID
        nb = (IT / 'final/G/b.CL3').read_bytes()
        assert len(nb) == len(cont) and nb[:16 + 0x80] == cont[:16 + 0x80] and nb[16 + len(t1):] == cont[16 + len(t1):]
        assert (T.to_rgba(nb[16:])[4:8, 8:12, :3] > 240).all()
        assert finalize(IT, [IT / 'typeset/out']) == 0 and (IT / 'superseded').exists()  # old final/ kept
        EXT = IT / 'ext'  # prep: CL3 sub-TID + loose romfs PNG
        (EXT / 'cpk/G').mkdir(parents=True); (EXT / 'romfs_original/S').mkdir(parents=True)
        (EXT / 'cpk/G/b.CL3').write_bytes(cont)
        Image.fromarray(img).save(EXT / 'romfs_original/S/x.png')
        I2 = IT / 'it2'
        Image.fromarray(img).save(EXT / 'cpk/G/t.png')  # PNG entry inside a CPK
        prep(I2, EXT, ['G/b.CL3@16', 'romfs/S/x.png', 'G/t.png'])
        (I2 / 'typeset/out/G').mkdir(parents=True)
        Image.fromarray(e[:32, :64]).save(I2 / 'typeset/out/G/t.png.png')
        assert finalize(I2, [I2 / 'typeset/out']) == 0
        assert (np.array(Image.open(I2 / 'final/G/t.png')) == e[:32, :64]).all()
        assert (I2 / 'reference/G/b.CL3').read_bytes() == cont
        assert (np.array(Image.open(I2 / 'source_png/G/b.CL3@16.png')) == T.to_rgba(t1)).all()
        assert (I2 / 'source_png/ROMFS/S/x.png').read_bytes() == (I2 / 'reference/ROMFS/S/x.png').read_bytes()
        qa = (IT / 'reports/TYPESET_QA.tsv').read_text(encoding='utf-8')
        assert qa.count('\tpass') == 2 and 'n/a' in qa
    print('tid_finalize selftest ok: TID + CL3 sub-TID write-back, untouched bytes identical, superseded kept')


def prep(IT, EXT, keys):
    """byte-exact reference/<C> copies + decoded source_png/<key>.png for each key (finalize's inputs).
    key: <C> (TID) | <C>@<offset> (TID in a container) | romfs/<rel>.png or ROMFS/<rel> (loose romfs PNG);
    <C> resolves under <EXT>/cpk/, romfs keys under <EXT>/romfs_original/. Existing reference bytes must match."""
    IT, EXT, n = Path(IT), Path(EXT), 0
    for key in keys:
        if key.lower().startswith('romfs/'):
            rel = key[6:].removesuffix('.png')
            src, c, k = EXT / 'romfs_original' / f'{rel}.png', f'ROMFS/{rel}.png', f'ROMFS/{rel}'
        else:
            c, _, off = key.partition('@')
            src, k = EXT / 'cpk' / c, key
        b = src.read_bytes()
        ref = IT / 'reference' / c
        if ref.exists():
            assert ref.read_bytes() == b, f'{ref} differs from {src}'
        else:
            ref.parent.mkdir(parents=True, exist_ok=True)
            ref.write_bytes(b)
        out = IT / 'source_png' / f'{k}.png'
        out.parent.mkdir(parents=True, exist_ok=True)
        if k.startswith('ROMFS/') or b[:4] == b'\x89PNG':  # PNG entries (romfs or inside a CPK) are their own source
            out.write_bytes(b)
        else:
            Image.fromarray(T.to_rgba(b[int(off or 0):])).save(out)
        n += 1
    print(f'prep {n} keys -> {IT}/reference + source_png')


def main(a):
    if a[:1] == ['selftest']:
        return selftest()
    if a[:1] == ['prep']:  # prep <IT> <10_extract> <key ...> | @<IMAGE_PLAN.tsv> (stable_key column, method != skip)
        keys = []
        for x in a[3:]:
            if x.startswith('@'):
                rows = [l.split('\t') for l in Path(x[1:]).read_text(encoding='utf-8-sig').splitlines()[1:] if l.strip()]
                keys += [r[0] for r in rows if len(r) > 3 and r[3] in ('typeset', 'imagegen')]
            else:
                keys.append(x)
        return prep(a[1], a[2], list(dict.fromkeys(keys)))
    outs = [a[i + 1] for i, x in enumerate(a) if x == '--out']
    order = dict(a[i + 1].split('=', 1) for i, x in enumerate(a) if x == '--order')
    return 1 if finalize(a[0], outs or [str(Path(a[0]) / 'typeset' / 'out')], order) else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
