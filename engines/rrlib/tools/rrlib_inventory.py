#!/usr/bin/env python3
"""rrlib image inventory: every RTEX inside *.memfs(+membody) and every loose .rtex/.webp/.png under a romfs root.

  python -I rrlib_inventory.py <romfs root> <out.tsv>

Columns: container, entry, kind, width, height, rtex_fmt, bytes, candidate, reason.
candidate is a filename-level hint only (UI/menu/title-card containers = yes, scenario CG/sprites/frames = no);
the visual decision belongs to gt-image-analyze.
"""
import os
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rrlib_adapter import MemfsIndex  # noqa: E402

NO = re.compile(r'(^|/)(image/scenario/|image/backlog/|image/evthumb/|CG002_loop|bg_loop|kagee_sozai|hotaru|kari_bg)|/cg\d+\.rtex$|_pic_chr|'
                r'facepic|bgpic|_nml_|_org_|evt_cg|mat_bgm_bgpic|/(cg|bg)\d', re.I)


def rtex_info(b):
    if b[:4] != b'RTEX':
        return '', '', ''
    w, h = struct.unpack_from('<HH', b, 8)
    return w, h, b[0x10]


def main(root, out):
    root = Path(root)
    lines = ['container\tentry\tkind\twidth\theight\trtex_fmt\tbytes\tcandidate\treason']
    for dp, _, fs in os.walk(root):
        for f in sorted(fs):
            p = Path(dp) / f
            rel = p.relative_to(root).as_posix()
            if f.endswith('.memfs'):
                data = p.read_bytes()
                body = p.with_suffix('.membody')
                if body.exists():
                    b = body.read_bytes()
                    try:
                        idx = MemfsIndex(data)
                    except (AssertionError, ValueError, IndexError) as e:  # index layout not covered: list for review
                        lines.append(f'{rel}\t*\tunparsed_index\t\t\t\t{len(b)}\tcheck\t'
                                     f'{b.count(b"RTEX")} RTEX in body; index parse: {type(e).__name__} {e}')
                        continue
                    for (_, _, o, s), q in zip(idx.ents, idx.paths):
                        if not q.endswith('.rtex'):
                            continue
                        w, h, fmt = rtex_info(b[o:o + 32])
                        name = rel + ':' + q
                        cand = 'no' if NO.search(name) else 'yes'
                        lines.append(f'{rel}\t{q}\trtex\t{w}\t{h}\t{fmt}\t{s}\t{cand}\t'
                                     f'{"scenario/CG/sprite name" if cand == "no" else "UI container entry"}')
                else:  # inline memfs (fonts/effects): count embedded RTEX only
                    n = data.count(b'RTEX')
                    kind = 'font_atlas' if f.endswith('.font.memfs') else 'inline_rtex'
                    lines.append(f'{rel}\t*\t{kind}\t\t\t\t{len(data)}\t{"font" if kind == "font_atlas" else "check"}\t'
                                 f'{n} embedded RTEX')
            elif f.endswith(('.rtex', '.webp', '.png')):
                b = p.read_bytes()
                w, h, fmt = rtex_info(b[:32]) if f.endswith('.rtex') else ('', '', '')
                cand = 'no' if NO.search(rel) else 'yes'
                lines.append(f'{rel}\t\t{f.rsplit(".", 1)[1]}\t{w}\t{h}\t{fmt}\t{len(b)}\t{cand}\t'
                             f'{"scenario/CG/sprite path" if cand == "no" else "loose UI image"}')
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text('\n'.join(lines) + '\n', encoding='utf-8', newline='\n')
    c = [l.split('\t')[7] for l in lines[1:]]
    print(f'rows={len(c)} candidate_yes={c.count("yes")} no={c.count("no")} font={c.count("font")} check={c.count("check")}')


if __name__ == '__main__':
    main(*sys.argv[1:3])
