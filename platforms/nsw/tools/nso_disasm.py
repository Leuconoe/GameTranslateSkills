"""Disassemble an NSW exefs NSO (`main`) at module RVAs (AArch64; A32 modules use ARM mode). Segments are
lz4-decompressed by nso_strings.Nso. Needs capstone (E:\\NSW\\_tools\\.venv).

  python -I nso_disasm.py <main> <rva> [<rva> ...] [-n COUNT] [--ret]
      rva: hex (0x1BB18A0) or decimal; -n = max instructions per rva (default 200);
      --ret = stop at the first `ret` (function end) instead of after COUNT.
  Il2CppDumper RVAs (dump.cs `// RVA: 0x...`) are module addresses here (text segment memory offset 0).
  Branch targets are printed as `bl #0x...`; feed them back as further rvas to follow calls.
"""
import argparse, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))  # -I drops the script dir
from nso_strings import Nso


def disasm(nso, rva, count=200, stop_at_ret=False):
    import capstone
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_ARM) if nso.arm32 else \
        capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM)
    i, o = nso.seg_of(rva)
    assert i is not None, f'rva {rva:#x} outside the module'
    code = bytes(nso.segs[i][o:o + count * 4])
    out = []
    for ins in md.disasm(code, rva):
        out.append(f'{ins.address:#010x}  {ins.mnemonic:8s} {ins.op_str}')
        if len(out) >= count or (stop_at_ret and ins.mnemonic == 'ret'):
            break
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('main'); ap.add_argument('rva', nargs='+')
    ap.add_argument('-n', type=int, default=200); ap.add_argument('--ret', action='store_true')
    a = ap.parse_args()
    nso = Nso(Path(a.main).read_bytes())
    for r in a.rva:
        print(f'; ---- {r}')
        print('\n'.join(disasm(nso, int(r, 0), a.n, a.ret)))


if __name__ == '__main__':
    main()
