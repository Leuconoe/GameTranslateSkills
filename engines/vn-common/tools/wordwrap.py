"""Word-boundary pre-wrap for engines that break lines per character (Korean and other space-separated scripts).

Many VN engines wrap a line at whatever character overflows the box width (optionally pulling one character back
when the next line would start with a closing mark, kinsoku). Korean then breaks inside words (내일이/면). wrap()
simulates that greedy layout with the engine's real advances and, where it would break inside a word, turns the
last space of the line into the engine's explicit break token instead.

  wrap(text, adv, width, token, brk)   adv(ch) -> advance; width in the same units
  token: compiled regex of zero-width engine tokens; it MUST also match `brk` (the explicit line-break token).
Lines that open with a bracket in `open_` get a hanging indent (continuation lines start under the first character
after the bracket); the same indent is assumed after an explicit break, which is the conservative choice when the
engine's behaviour there is unknown (it only makes lines shorter). The new break is never put before a character in
`no_start` (closing punctuation). Text that already fits, or whose overflowing word has no space before it, is
returned unchanged.

Engine entries: engines/shin/tools/msgwrap.py (Shin `@r`), MAGES adapter (`\\n`).
"""
NO_START = set('」』）)]】〉》、。，．・：；？！!?…‥ーぁぃぅぇぉっゃゅょァィゥェォッャュョ〜~')  # cannot start a line
OPEN = '「『（'


def _units(text, token):
    """-> [(char or token, is_token)]"""
    out, i = [], 0
    for m in token.finditer(text):
        out += [(c, False) for c in text[i:m.start()]]
        out.append((m.group(), True))
        i = m.end()
    return out + [(c, False) for c in text[i:]]


def layout(text, adv, width, token, brk, no_start=NO_START, open_=OPEN):
    """Engine-like greedy layout -> (units, lines); each line is a list of unit indexes. Tokens are zero width."""
    us = _units(text, token)
    first = next((u for u, t in us if not t), '')
    hang = adv(first) if first and first in open_ else 0  # continuation lines start after the bracket
    lines, cur, x = [], [], 0
    for i, (u, tok) in enumerate(us):
        if tok:
            if u == brk:  # explicit break: kept as the line's last unit
                lines.append(cur + [i])
                cur, x = [], hang
            else:
                cur.append(i)
            continue
        w = adv(u)
        if x + w > width and any(not us[j][1] for j in cur):
            back = []
            if u in no_start:  # pull the previous character (and its tokens) down with it
                while cur and us[cur[-1]][1]:
                    back.insert(0, cur.pop())
                if cur:
                    back.insert(0, cur.pop())
            lines.append(cur)
            cur, x = back, hang + sum(adv(us[j][0]) for j in back if not us[j][1])
        cur.append(i)
        x += w
    lines.append(cur)
    return us, lines


def wrap(text, adv, width, token, brk, no_start=NO_START, spaces=' 　', open_=OPEN, hard=False):
    """Replace the last usable space before each mid-word automatic break with `brk`. Returns text unchanged when the
    layout already breaks only at spaces or when a word alone is wider than the line.
    hard=True: every automatic break becomes an explicit `brk` (the space it falls on, else the last usable space),
    so the engine never re-flows the text - use it when the real box can be wider than `width` (several box types,
    measured lower bound): a natural break at a space is otherwise left to the engine, which then breaks elsewhere."""
    for _ in range(256):
        us, lines = layout(text, adv, width, token, brk, no_start, open_)

        def nxt(j):
            return next((us[k][0] for k in range(j + 1, len(us)) if not us[k][1]), '')

        bad = None
        for a, b in zip(lines, lines[1:]):
            chars_a = [j for j in a if not us[j][1]]
            if not chars_a or not b or us[a[-1]][0] == brk:
                continue
            last = us[chars_a[-1]][0]
            nj = next((j for j in b if not us[j][1]), None)
            if nj is None:
                continue
            if last in spaces:  # the engine breaks after this space anyway
                if hard:
                    bad = chars_a[-1]
                    break
                continue
            if us[nj][0] in spaces:  # the line would start with the space: break there instead
                bad = nj
                break
            sp = [j for j in chars_a if us[j][0] in spaces and nxt(j) not in no_start]  # kinsoku: no 」 at line start
            if not sp:
                if hard:
                    continue  # one word fills the line: the engine decides; later lines still get explicit breaks
                return text  # one word fills the line: leave it to the engine
            bad = sp[-1]
            break
        if bad is None:
            return text
        text = ''.join(brk if j == bad else u for j, (u, _) in enumerate(us))
    raise ValueError('wrap did not converge')


if __name__ == '__main__':
    import re
    tok = re.compile(r'\|')
    adv = lambda c: {' ': 1}.get(c, 2)  # noqa: E731
    assert wrap('가나 다라', adv, 20, tok, '|') == '가나 다라'               # fits
    assert wrap('가나 다라마', adv, 8, tok, '|') == '가나|다라마'              # moved to the space
    assert wrap('가 나 」다', adv, 8, tok, '|') == '가|나 」다'               # never a 」 at line start
    assert wrap('「가나 다라마」', adv, 10, tok, '|') == '「가나|다라마」'      # hanging indent after 「
    assert wrap('가나 다라 마바', adv, 10, tok, '|') == '가나 다라 마바'        # natural break on a space: engine's
    assert wrap('가나 다라 마바', adv, 10, tok, '|', hard=True) == '가나 다라|마바'  # hard: explicit at that space
    assert wrap('가나 다라마바', adv, 10, tok, '|', hard=True) == '가나|다라마바'   # mid-word: last space, as before
    assert wrap('가나다라마바사 아자', adv, 10, tok, '|', hard=True) == '가나다라마바사 아자'  # no usable space
    assert wrap('가나 다|라마 바사 아자', adv, 10, tok, '|', hard=True) == '가나 다|라마 바사|아자'  # after explicit
    print('wordwrap ok')
