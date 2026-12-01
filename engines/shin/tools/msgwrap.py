"""Word-boundary pre-wrap for Shin message text (Korean and other space-separated scripts).

The Shin message layout breaks a line at whatever character overflows the box width and pulls one character
back when the next line would start with a closing mark (kinsoku, e.g. 」). Korean then breaks inside words
(같/고) and can leave `!」` alone on a line. wrap() simulates that layout with the font's real advances and,
where it would break inside a word, turns the last space of the line into the explicit break token instead.

  wrap(text, adv, width, token=..., brk='@r')   adv(ch) -> advance in font units; width in the same units
Lines that open with a bracket get a hanging indent (continuation lines start under the first character after
the bracket), as the engine does. Zero-width engine tokens (voice, wait, colour...) are matched by `token`.
The layout core is shared: engines/vn-common/tools/wordwrap.py. This module keeps the Shin defaults.
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'vn-common' / 'tools'))
import wordwrap  # noqa: E402
from wordwrap import NO_START, OPEN, _units  # noqa: E402,F401

TOKEN = re.compile(r'@[vxzcsw][^.@]*\.|@[r|\-yck<>]|@b[^.@]*\.')


def layout(text, adv, width, token=TOKEN, brk='@r', no_start=NO_START):
    return wordwrap.layout(text, adv, width, token, brk, no_start)


def wrap(text, adv, width, token=TOKEN, brk='@r', no_start=NO_START, spaces=' 　'):
    return wordwrap.wrap(text, adv, width, token, brk, no_start, spaces)


if __name__ == '__main__':
    a = {'「': 96, '」': 96, ' ': 34, '!': 32}.get
    adv = lambda c: a(c) or 96  # noqa: E731
    t = '「가나 다라마 바사」'
    assert wrap(t, adv, 10 * 96) == t                      # fits
    assert wrap(t, adv, 6 * 96) == '「가나@r다라마@r바사」'   # breaks moved to the spaces (hanging indent)
    assert wrap('「가나다라마바사아」', adv, 4 * 96) == '「가나다라마바사아」'  # no space: engine decides
    assert wrap('가나 다라마!」', adv, 5 * 96 + 34 + 10) == '가나@r다라마!」'  # kinsoku pull-back is mid-word too
    assert wrap('@v1.「가나 다라」', adv, 4 * 96) == '@v1.「가나 다라」'  # engine already breaks at the space
    assert wrap('「가나다 라」', adv, 4 * 96) == '「가나다@r라」'  # no line starting with a space
    assert wrap('@v1.「가나 다라마」', adv, 5 * 96) == '@v1.「가나@r다라마」'
    print('msgwrap ok')
