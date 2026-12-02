#!/usr/bin/env python3
"""tid_finalize.py - write edited PNGs back into game TID textures / TID containers and QA them (shared tool).
Promoted 2026-11-30 from the VARIABLE BARRICADE title-local vb_typeset_finalize.py (second user: Sullyland).

  python -I -X utf8 tid_finalize.py <IT> [--out <dir>]... [--order <key>=<rgba|bgra|argb|abgr>]...
  python -I -X utf8 tid_finalize.py prep <IT> <P>/10_extract <key ...> | @<IMAGE_PLAN.tsv> [--order <key>=<order>]...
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
the report (when present) has residual_rows == [] and changed_outside_roi_px == 0. Raw (32 bpp) TIDs also need
source_png == the reference decoded in the byte order used (default from the flag, or --order) and untouched pixels
exact; without --order a key fails when the stored bytes look like alpha sits in another byte (e.g. ARGB with flag
0x82): a wrong order round-trips cleanly yet shows channel-swapped in game. Column byte_order records the order.
Exit 1 on any QA failure.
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


def byte_order(tid, src, explicit, key):
    """(TSV cell, ok) for a raw TID's byte order. FAIL when the source PNG is not the decode of the reference bytes in
    the order used (it was decoded in another order: the edit would be written back channel-swapped while the
    round-trip still matches), or when no --order was given and the stored bytes look like alpha sits elsewhere."""
    hd = T.header(tid)
    if hd['fmt'] != 'raw':
        return 'n/a', True
    used = explicit or T._order(hd, None, None)
    if not np.array_equal(T.to_rgba(tid, order=used), src):
        fit = [o for o in T.ORDER if np.array_equal(T.to_rgba(tid, order=o), src)]
        print(f'FAIL {key}: source_png is not the {used} decode of the reference; matches {fit or "no order"} '
              f'-> --order {key}={fit[0] if fit else "?"}')
        return f'{used} (source_png matches {"/".join(fit) or "none"})', False
    ap = T.alpha_pos(tid)
    if explicit is None and ap is not None and ap != T.ORDER[used][3]:
        print(f'FAIL {key}: default {used} keeps alpha in stored byte {T.ORDER[used][3]}, but byte {ap} looks like '
              f'alpha; check a known-coloured sprite and pass --order {key}=<order> (explicit order accepted)')
        return f'{used} (alpha looks like byte {ap})', False
    return used + (' explicit' if explicit else ''), True


def finalize(IT, outs, order=None):
    IT, order = Path(IT), order or {}
    REF, SRC, FIN, REPD = IT / 'reference', IT / 'source_png', IT / 'final', IT / 'reports'
    if FIN.exists():
        dst = IT / 'superseded' / f'final-{time.strftime("%Y%m%d_%H%M%S")}'
        dst.parent.mkdir(parents=True, exist_ok=True)
        n = 1
        while dst.exists():  # two runs within one second
            dst, n = dst.with_name(f'{dst.name.split("~")[0]}~{n}'), n + 1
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
                         rep['changed_outside_roi_px'] if rep else 'n/a', 'n/a', 'pass' if ok else 'FAIL', 'n/a'])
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
            bo, bo_ok = byte_order(b0[off:], orig, order.get(k), k)
            ch = (want != orig).any(2)
            if ch.any():  # premultiplied error (what is visible on screen) over the edited pixels
                e = np.abs(got[..., :3] * got[..., 3:] - want[..., :3] * want[..., 3:]) / 255
                e = np.maximum(e.max(2), np.abs(got[..., 3] - want[..., 3]))[ch]
                emax, e99 = int(e.max()), int(np.percentile(e, 99))
            else:
                emax = e99 = 0
            unchanged = int(np.abs(got - orig)[~ch].max()) if (~ch).any() else 0
            rep = rep_of(k)
            ok = same_outside and got.shape == orig.shape and e99 <= 64 and bo_ok and (
                hd['fmt'] != 'raw' or unchanged == 0) and (
                rep is None or (not rep['residual_rows'] and rep['changed_outside_roi_px'] == 0))
            fmt = hd['fmt'] if isinstance(hd['fmt'], str) else hd['fmt'].decode()
            rows.append([k, f'final/{c}', f'TID {fmt} {hd["w"]}x{hd["h"]}', 'same' if len(b) == len(b0) else 'DIFF',
                         unchanged, e99, emax, len(rep['rows']) if rep else 'n/a',
                         str(rep['residual_rows']) if rep else 'n/a', rep['changed_outside_roi_px'] if rep else 'n/a',
                         'identical' if same_outside else 'DIFF', 'pass' if ok else 'FAIL', bo])
            bad += not ok
    hdr = ['key', 'final_path', 'format', 'file_size', 'unchanged_px_max_err', 'edited_px_p99_err',
           'edited_px_max_err', 'spec_rows', 'residual_rows', 'changed_outside_roi_px', 'bytes_outside_payload', 'qa',
           'byte_order']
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
        # raw ARGB TID behind flag 0x82 (which claims RGBA): default order fails, explicit --order passes
        I3 = IT / 'it3'
        spr = np.zeros((8, 8, 4), np.uint8)
        spr[2:6, 2:6] = (200, 40, 10, 255)
        ta = T.put_rgba(T._make(8, 8, 'raw'), spr, order='argb')
        (I3 / 'reference/G').mkdir(parents=True)
        (I3 / 'reference/G/w.tid').write_bytes(ta)
        ed = spr.copy()
        ed[3, 3] = (255, 255, 255, 255)
        for sub, im in (('source_png', spr), ('typeset/out', ed)):  # source decoded correctly (as ARGB)
            (I3 / sub / 'G').mkdir(parents=True)
            Image.fromarray(im).save(I3 / sub / 'G/w.tid.png')
        assert finalize(I3, [I3 / 'typeset/out']) == 1  # source_png != default-order decode
        assert finalize(I3, [I3 / 'typeset/out'], {'G/w.tid': 'argb'}) == 0
        assert (T.to_rgba((I3 / 'final/G/w.tid').read_bytes(), order='argb') == ed).all()
        Image.fromarray(T.to_rgba(ta)).save(I3 / 'source_png/G/w.tid.png')  # both decoded wrong: alpha heuristic
        Image.fromarray(T.to_rgba(ta)).save(I3 / 'typeset/out/G/w.tid.png')
        assert finalize(I3, [I3 / 'typeset/out']) == 1
        assert 'alpha looks like byte 0' in (I3 / 'reports/TYPESET_QA.tsv').read_text(encoding='utf-8')
        assert main(['--help']) == 0 and not Path('--help').exists()
    print('tid_finalize selftest ok: TID + CL3 sub-TID write-back, untouched bytes identical, superseded kept')


def prep(IT, EXT, keys, order=None):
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
            t = b[int(off or 0):]
            Image.fromarray(T.to_rgba(t, order=(order or {}).get(k))).save(out)
            ap, hd = T.alpha_pos(t), T.header(t)
            used = (order or {}).get(k) or T._order(hd, None, None)
            if ap is not None and ap != T.ORDER[used][3]:
                print(f'WARN {k}: decoded as {used} but stored byte {ap} looks like alpha; check the PNG colours '
                      f'and re-run prep with --order {k}=<order> (finalize fails this key otherwise)')
        n += 1
    print(f'prep {n} keys -> {IT}/reference + source_png')


def main(a):
    if not a or a[0] in ('-h', '--help', 'help'):  # never treat a flag as the <IT> root
        print(__doc__)
        return 0
    if a[:1] == ['selftest']:
        return selftest()
    order = dict(a[i + 1].split('=', 1) for i, x in enumerate(a) if x == '--order')
    assert all(v in T.ORDER for v in order.values()), order
    a = [x for i, x in enumerate(a) if x != '--order' and (i == 0 or a[i - 1] != '--order')]
    if a[:1] == ['prep']:  # prep <IT> <10_extract> <key ...> | @<IMAGE_PLAN.tsv> (stable_key column, method != skip)
        keys = []
        for x in a[3:]:
            if x.startswith('@'):
                rows = [l.split('\t') for l in Path(x[1:]).read_text(encoding='utf-8-sig').splitlines()[1:] if l.strip()]
                keys += [r[0] for r in rows if len(r) > 3 and r[3] in ('typeset', 'imagegen')]
            else:
                keys.append(x)
        return prep(a[1], a[2], list(dict.fromkeys(keys)), order)
    outs = [a[i + 1] for i, x in enumerate(a) if x == '--out']
    assert not a[0].startswith('-'), f'<IT> expected first, got {a[0]}'
    return 1 if finalize(a[0], outs or [str(Path(a[0]) / 'typeset' / 'out')], order) else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
