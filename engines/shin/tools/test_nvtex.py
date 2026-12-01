# python test_nvtex.py — synthetic RGBA8 '.tex' page: swizzle/deswizzle round trip (no game data, no BC7 deps).
import struct

import numpy as np

import nvtex


def demo():
    for w, h in ((128, 128), (64, 256), (512, 64)):
        hd = struct.pack('<4s8I', b'.tex', 37, 1, w, h, 1, 1, 256, w * h * 4).ljust(256, b'\0')
        rnd = np.random.default_rng(w + h).integers(0, 256, (h, w, 4), np.uint8)
        t = nvtex.put_rgba(hd + bytes(w * h * 4), rnd)
        assert len(t) == 256 + w * h * 4
        assert (nvtex.to_rgba(t) == rnd).all(), (w, h)
        assert nvtex.put_rgba(t, rnd) == t
        _, idx = nvtex.blocks(t)
        assert len(np.unique(idx)) == idx.size  # every texel maps to a distinct byte
    # uncompressed 32-bit BGRA DDS page inside a 2-page TXPL pool: decode, edit one page, rebuild in place
    w, h = 16, 8
    dds = bytearray(128)
    dds[:4] = b'DDS '
    struct.pack_into('<2I', dds, 12, h, w)
    struct.pack_into('<3I', dds, 80, 0x41, 0, 32)
    px = np.random.default_rng(1).integers(0, 256, (h, w, 4), np.uint8)
    page = bytes(dds) + px.tobytes()  # stored BGRA
    assert (nvtex.page_rgba(page) == px[..., [2, 1, 0, 3]]).all()
    assert nvtex.page_put(page, nvtex.page_rgba(page)) == page
    pool = struct.pack('<4s2I', b'TXPL', 0, 0) + struct.pack('<4I', 0x24, len(page), 0x24 + len(page), len(page))
    pool += struct.pack('<2I', 0, 0) + page + page
    assert [len(pool[o:o + s]) for o, s in nvtex.pool_pages(pool)] == [len(page)] * 2
    red = nvtex.page_rgba(page).copy()
    red[0, 0] = (255, 0, 0, 255)
    new = nvtex.pool_replace(pool, [None, nvtex.page_put(page, red)])
    o0, s0 = nvtex.pool_pages(new)[0]
    o1, s1 = nvtex.pool_pages(new)[1]
    assert new[o0:o0 + s0] == page and (nvtex.page_rgba(new[o1:o1 + s1])[0, 0] == (255, 0, 0, 255)).all()
    assert len(new) == len(pool)
    # BC7 re-encode of a changed block keeps channel order (needs etcpak + texture2ddecoder; skipped without them)
    try:
        import etcpak  # noqa: F401
        import texture2ddecoder  # noqa: F401
    except ImportError:
        print('nvtex ok (BC7 encode check skipped: etcpak/texture2ddecoder missing)')
        return
    w = h = 32
    hd = struct.pack('<4s8I', b'.tex', 77, 1, w, h, 1, 1, 256, w * h).ljust(256, bytes(1))
    t = hd + bytes(w * h)  # all-zero BC7 blocks
    base = nvtex.to_rgba(t)
    img = base.copy()
    img[4:12, 4:12] = (220, 30, 20, 255)  # saturated red: an R/B swap shows up as blue
    out = nvtex.to_rgba(nvtex.put_rgba(t, img, base))
    assert np.abs(out[4:12, 4:12].astype(int) - img[4:12, 4:12]).max() <= 8, out[6, 6]
    assert (out[16:, 16:] == base[16:, 16:]).all()  # untouched blocks keep their bytes
    print('nvtex ok')


if __name__ == '__main__':
    demo()
