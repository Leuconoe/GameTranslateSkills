"""unity_inventory.py - entry-level inventory of every Unity serialized file / AssetBundle under a romfs Data dir:
Texture2D (name, size, format), Sprite, Font, TMP font assets (MonoBehaviour with m_FaceInfo/m_fontInfo), TextAsset,
plus the Addressables/ResourceManager container path of each object when the file exposes one.

  py -3.13 -I unity_inventory.py <romfs_root> <out.tsv> [--data Data]
  py -3.13 -I unity_inventory.py selftest

Columns: file, container, path_id, type, name, width, height, format, size, note. Image-candidate marking is by name
only (`text_hint`=1 when the name matches logo/title/menu/btn/button/txt/text/font/caption/label/tab/window/
option/config/tutorial/msg/word/name/date/credit/staff/ui; case-insensitive); visual triage belongs to gt-image-analyze.
A file that fails to load is listed with type=ERROR (never silently skipped).
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # -I drops the script dir
from ucommon import UnityPy, load_env  # noqa: E402

HINT = re.compile(r'logo|title|menu|btn|button|txt|text|font|caption|label|tab|window|option|config|tutorial|msg|'
                  r'word|name|date|credit|staff|ui', re.I)
KEEP = {'Texture2D', 'Sprite', 'Font', 'TextAsset', 'MonoBehaviour'}


def is_unity(p):
    if p.suffix in ('.assets', '.bundle', '.unity3d') or re.fullmatch(r'globalgamemanagers|level\d+|data', p.name):
        return True
    with open(p, 'rb') as f:
        return f.read(7) == b'UnityFS'


def rows_of(path, rel, rom=None):
    # loose player files (levelN/sharedassetsN/resources) have stripped typetrees: load_env adds the DummyDll generator
    env = load_env(path, rel, rom) if rom else UnityPy.load(str(path))
    cont = {}
    for f in env.files.values():
        for k, v in (getattr(f, 'container', None) or {}).items():
            try:
                cont[v.path_id] = k
            except AttributeError:
                pass
    for o in env.objects:
        t = o.type.name
        if t not in KEEP:
            continue
        d = o.read() if t != 'MonoBehaviour' else None  # an unreadable MonoBehaviour must not drop the whole file
        name = getattr(d, 'm_Name', '') or ''
        w = h = fmt = size = note = ''
        if t == 'Texture2D':
            w, h, fmt = d.m_Width, d.m_Height, getattr(d.m_TextureFormat, 'name', d.m_TextureFormat)
        elif t == 'TextAsset':
            size = len(d.m_Script.encode('utf-8', 'surrogateescape')) if isinstance(d.m_Script, str) else len(d.m_Script)
        elif t == 'MonoBehaviour':
            try:
                tt = o.read_typetree()
            except Exception:
                continue
            if not ('m_FaceInfo' in tt or 'm_fontInfo' in tt):
                continue
            t, name = 'TMP_FontAsset', tt.get('m_Name', name)
            fi = tt.get('m_FaceInfo') or tt.get('m_fontInfo') or {}
            note = f"family={fi.get('m_FamilyName', fi.get('Name', ''))};glyphs={len(tt.get('m_GlyphTable', tt.get('m_glyphInfoList', [])))}"
        hint = int(bool(HINT.search(name) or HINT.search(cont.get(o.path_id, ''))))
        yield [rel, cont.get(o.path_id, ''), o.path_id, t, name, w, h, fmt, size, note + (';text_hint' if hint else '')]


def main(argv):
    if argv[:1] == ['selftest']:
        assert HINT.search('UI_Title_Logo') and not HINT.search('bg_001')
        print('unity_inventory selftest OK')
        return 0
    rom, out = Path(argv[0]), Path(argv[1])
    data = rom / (argv[argv.index('--data') + 1] if '--data' in argv else 'Data')
    files = [p for p in sorted(data.rglob('*')) if p.is_file() and is_unity(p)]
    lines = ['file\tcontainer\tpath_id\ttype\tname\twidth\theight\tformat\tsize\tnote']
    for i, p in enumerate(files):
        rel = p.relative_to(rom).as_posix()
        try:
            lines += ['\t'.join(str(x).replace('\t', ' ') for x in r) for r in rows_of(p, rel, rom)]
        except Exception as e:  # listed, not skipped
            lines.append(f'{rel}\t\t\tERROR\t{type(e).__name__}: {str(e)[:120]}\t\t\t\t\t')
        if i % 200 == 0:
            print(f'{i}/{len(files)}', flush=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(f'files={len(files)} rows={len(lines) - 1} -> {out}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
