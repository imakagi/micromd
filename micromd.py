#!/usr/bin/env python3
"""micromd - GitHub-style Markdown rendering for your terminal.

    micromd README.md
    micromd https://github.com/user/repo
    cat notes.md | micromd

Colors, tables, syntax-highlighted code, task lists, alerts, hyperlinks and
inline images (rendered with true-color half-block pixels) -- all in the terminal.
Images need Pillow (the installer sets it up); everything else is pure stdlib.
"""
import argparse
import base64
import hashlib
import html as htmllib
import io
import os
import re
import shutil
import string
import subprocess
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor

__version__ = "1.0.0"

# ----------------------------------------------------------------------------
# environment / theme
# ----------------------------------------------------------------------------


class _Env:
    color = True
    truecolor = True
    osc8 = True
    images = True


ENV = _Env()

DARK = dict(
    muted=(139, 148, 158), link=(88, 166, 255), border=(68, 76, 86),
    code_bg=(22, 27, 34), inline_bg=(52, 59, 68), inline_fg=(230, 237, 243),
    chip_bg=(33, 38, 45), chip_fg=(121, 192, 255), page_bg=(13, 17, 23),
    h1=(255, 255, 255), h2=(240, 246, 252), h3=(121, 192, 255), h4=(210, 168, 255),
    h5=(165, 214, 255), h6=(139, 148, 158), accent=(31, 111, 235),
    ok=(63, 185, 80), bad=(248, 81, 73), kbd_bg=(52, 59, 68),
    code_plain=(230, 237, 243),
    syn=dict(kw=(255, 123, 114), str=(165, 214, 255), com=(125, 133, 144),
             num=(121, 192, 255), fn=(210, 168, 255), cls=(255, 166, 87),
             key=(126, 231, 135), tag=(126, 231, 135)),
)
LIGHT = dict(
    muted=(87, 96, 106), link=(9, 105, 218), border=(172, 180, 190),
    code_bg=(240, 243, 246), inline_bg=(222, 227, 232), inline_fg=(31, 35, 40),
    chip_bg=(221, 244, 255), chip_fg=(9, 105, 218), page_bg=(255, 255, 255),
    h1=(31, 35, 40), h2=(31, 35, 40), h3=(9, 105, 218), h4=(130, 80, 223),
    h5=(5, 80, 174), h6=(87, 96, 106), accent=(9, 105, 218),
    ok=(26, 127, 55), bad=(207, 34, 46), kbd_bg=(222, 227, 232),
    code_plain=(31, 35, 40),
    syn=dict(kw=(207, 34, 46), str=(10, 48, 105), com=(110, 119, 129),
             num=(5, 80, 174), fn=(130, 80, 223), cls=(149, 56, 0),
             key=(17, 99, 41), tag=(17, 99, 41)),
)
T = DARK

Fmt = namedtuple(
    "Fmt", "bold italic strike under code fg bg link dim",
    defaults=(False, False, False, False, False, None, None, None, False),
)
RST = "\x1b[0m"


def to256(r, g, b):
    if abs(r - g) < 10 and abs(g - b) < 10:
        gray = (r + g + b) // 3
        if gray < 8:
            return 16
        if gray > 248:
            return 231
        return 232 + (gray - 8) * 24 // 247
    return 16 + 36 * round(r / 255 * 5) + 6 * round(g / 255 * 5) + round(b / 255 * 5)


def _c(rgb, bg=False):
    r, g, b = rgb
    if ENV.truecolor:
        return "%d;2;%d;%d;%d" % (48 if bg else 38, r, g, b)
    return "%d;5;%d" % (48 if bg else 38, to256(r, g, b))


def sgr(f):
    if not ENV.color:
        return ""
    p = []
    if f.bold:
        p.append("1")
    if f.dim:
        p.append("2")
    if f.italic:
        p.append("3")
    if f.under:
        p.append("4")
    if f.strike:
        p.append("9")
    if f.fg:
        p.append(_c(f.fg))
    if f.bg:
        p.append(_c(f.bg, True))
    return "\x1b[" + ";".join(p) + "m" if p else ""


def S(text, fg=None, bg=None, bold=False, italic=False, dim=False, under=False, strike=False):
    if not text:
        return ""
    if not ENV.color:
        return text
    s = sgr(Fmt(bold=bold, italic=italic, dim=dim, under=under, strike=strike, fg=fg, bg=bg))
    return s + text + RST if s else text


# ----------------------------------------------------------------------------
# text width helpers
# ----------------------------------------------------------------------------

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m|\x1b\]8;;[^\x1b]*\x1b\\")


def swidth(s):
    w = 0
    for ch in s:
        o = ord(ch)
        if ch == "\u00a0":
            w += 1
            continue
        if o < 32 or 0x7F <= o < 0xA0:
            continue
        if unicodedata.category(ch) in ("Mn", "Me", "Cf"):
            continue
        w += 2 if unicodedata.east_asian_width(ch) in "WF" else 1
    return w


def vlen(s):
    return swidth(ANSI_RE.sub("", s))


# ----------------------------------------------------------------------------
# inline parsing
# ----------------------------------------------------------------------------

EMOJI = {
    "tada": "🎉", "rocket": "🚀", "sparkles": "✨", "fire": "🔥", "star": "⭐", "zap": "⚡",
    "warning": "⚠️", "bug": "🐛", "memo": "📝", "book": "📖", "books": "📚", "bulb": "💡",
    "heart": "❤️", "+1": "👍", "-1": "👎", "thumbsup": "👍", "thumbsdown": "👎", "eyes": "👀",
    "white_check_mark": "✅", "heavy_check_mark": "✔️", "x": "❌", "check": "✔️", "lock": "🔒",
    "key": "🔑", "package": "📦", "wrench": "🔧", "hammer": "🔨", "gear": "⚙️", "link": "🔗",
    "computer": "💻", "globe_with_meridians": "🌐", "smile": "😄", "wave": "👋", "bell": "🔔",
    "construction": "🚧", "boom": "💥", "gift": "🎁", "trophy": "🏆", "chart_with_upwards_trend": "📈",
    "point_right": "👉", "pushpin": "📌", "shield": "🛡️", "money_with_wings": "💸", "moneybag": "💰",
    "coffee": "☕", "beer": "🍺", "robot": "🤖", "gem": "💎", "mag": "🔍", "pencil2": "✏️",
    "arrow_right": "➡️", "arrow_up": "⬆️", "arrow_down": "⬇️", "hourglass": "⌛", "100": "💯",
}

BADGE_RE = re.compile(
    r"//(?:img\.)?shields\.io|//badgen\.net|\.svg(?:[?#]|$)|travis-ci\.(?:org|com)/|circleci\.com/.*(?:status|badge)|"
    r"codecov\.io/.*\.(?:svg)|coveralls\.io/repos/.*badge|github\.com/[^/]+/[^/]+/(?:actions|workflows)/.*badge|"
    r"api\.codacy\.com/project/badge|snyk\.io/test/.*badge|visitor-badge|komarev\.com/ghpvc|github-readme-stats|"
    r"/badge[/?.]",
    re.I,
)
_BT = re.compile(r"`+")


def match_bracket(s, i, o="[", c="]"):
    depth, j, n = 0, i, len(s)
    while j < n:
        ch = s[j]
        if ch == "\\":
            j += 2
            continue
        if ch == "`":
            m = _BT.match(s, j)
            k = s.find(m.group(), j + len(m.group()))
            j = k + len(m.group()) if k != -1 else j + len(m.group())
            continue
        if ch == o:
            depth += 1
        elif ch == c:
            depth -= 1
            if depth == 0:
                return j
        j += 1
    return -1


def find_close(s, start, d):
    n, j, L = len(s), start, len(d)
    while j < n:
        c = s[j]
        if c == "\\":
            j += 2
            continue
        if c == "`":
            m = _BT.match(s, j)
            k = s.find(m.group(), j + len(m.group()))
            j = k + len(m.group()) if k != -1 else j + len(m.group())
            continue
        if s.startswith(d, j) and j > start:
            if L == 1 and j + 1 < n and s[j + 1] == d:
                j += 2
                continue
            ok = not s[j - 1].isspace()
            if d == "_" and j + L < n and s[j + L].isalnum():
                ok = False
            if ok:
                return j
        j += 1
    return -1


def parse_dest(raw):
    raw = raw.strip()
    if raw.startswith("<") and ">" in raw:
        return raw[1 : raw.index(">")]
    return raw.split()[0] if raw.split() else ""


def attr(tag, name):
    m = re.search(r"\b%s\s*=\s*(\"([^\"]*)\"|'([^']*)'|([^\s>]+))" % name, tag, re.I)
    if not m:
        return None
    return htmllib.unescape(next(g for g in m.groups()[1:] if g is not None))


def plain_text(atoms):
    out = []
    for a in atoms:
        if a[0] == "t":
            out.append(a[1])
        elif a[0] == "img":
            out.append(a[1])
    return "".join(out).replace("\u00a0", " ")


def parse_inline(s, fmt=Fmt(), defs=None):
    defs = defs or {}
    atoms, buf = [], []
    n = len(s)

    def flush():
        if buf:
            atoms.append(("t", htmllib.unescape("".join(buf)), fmt))
            buf.clear()

    def sub(text, **kw):
        return parse_inline(text, fmt._replace(**kw), defs)

    def add_link(inner_atoms, url):
        atoms.extend(inner_atoms)
        if not ENV.osc8 and re.match(r"(https?://|mailto:)", url) and plain_text(inner_atoms).strip() != url:
            atoms.append(("t", " (" + url + ")", Fmt(dim=True, fg=T["muted"])))

    i = 0
    while i < n:
        c = s[i]
        if c == "\\" and i + 1 < n and s[i + 1] in string.punctuation:
            buf.append(s[i + 1])
            i += 2
            continue
        if c == "\x01":
            flush()
            atoms.append(("br",))
            i += 1
            continue
        if c == "`":
            m = _BT.match(s, i)
            run = m.group()
            mm = re.compile(r"(?<!`)`{%d}(?!`)" % len(run)).search(s, i + len(run))
            if mm:
                flush()
                code = s[i + len(run) : mm.start()].replace("\n", " ")
                if len(code) > 2 and code[0] == " " and code[-1] == " " and code.strip():
                    code = code[1:-1]
                atoms.append(("t", "\u00a0" + code + "\u00a0", fmt._replace(code=True)))
                i = mm.end()
                continue
            buf.append(run)
            i += len(run)
            continue
        if c == "!" and s.startswith("![", i):
            e = match_bracket(s, i + 1)
            if e != -1:
                alt = re.sub(r"[*_`\\]", "", s[i + 2 : e])
                src = None
                if s.startswith("(", e + 1):
                    pe = match_bracket(s, e + 1, "(", ")")
                    if pe != -1:
                        src = parse_dest(s[e + 2 : pe])
                        nxt = pe + 1
                elif s.startswith("[", e + 1):
                    pe = match_bracket(s, e + 1)
                    if pe != -1:
                        ref = (s[e + 2 : pe] or alt).lower()
                        if ref in defs:
                            src, nxt = defs[ref], pe + 1
                elif alt.lower() in defs:
                    src, nxt = defs[alt.lower()], e + 1
                if src is not None:
                    flush()
                    atoms.append(("img", alt, src, fmt))
                    i = nxt
                    continue
        if c == "[" and not s.startswith("[^", i):
            e = match_bracket(s, i)
            if e != -1:
                url, nxt = None, e + 1
                if s.startswith("(", e + 1):
                    pe = match_bracket(s, e + 1, "(", ")")
                    if pe != -1:
                        url, nxt = parse_dest(s[e + 2 : pe]), pe + 1
                elif s.startswith("[", e + 1):
                    pe = match_bracket(s, e + 1)
                    if pe != -1:
                        ref = (s[e + 2 : pe] or s[i + 1 : e]).lower()
                        if ref in defs:
                            url, nxt = defs[ref], pe + 1
                elif s[i + 1 : e].lower() in defs:
                    url = defs[s[i + 1 : e].lower()]
                if url is not None:
                    flush()
                    add_link(sub(s[i + 1 : e], link=url), url)
                    i = nxt
                    continue
        if c == "<":
            m = re.compile(r"<(https?://[^\s>]+|[\w.+-]+@[\w-]+\.[\w.-]+)>").match(s, i)
            if m:
                flush()
                u = m.group(1)
                href = u if "@" not in u or u.startswith("http") else "mailto:" + u
                atoms.append(("t", u, fmt._replace(link=href)))
                i = m.end()
                continue
            m = re.compile(r"<(/?)([A-Za-z][\w-]*)([^>]*)>").match(s, i)
            if m:
                closing, name, rest = m.group(1) == "/", m.group(2).lower(), m.group(3)
                end = m.end()
                if name == "br":
                    flush()
                    atoms.append(("br",))
                    i = end
                    continue
                if name == "img" and not closing:
                    src = attr(rest, "src")
                    if src:
                        flush()
                        atoms.append(("img", attr(rest, "alt") or "", src, fmt))
                    i = end
                    continue
                if not closing and name in ("a", "b", "strong", "i", "em", "code", "kbd", "del", "s", "strike", "u", "mark", "sub", "sup"):
                    cm = re.compile(r"</%s\s*>" % name, re.I).search(s, end)
                    if cm:
                        flush()
                        inner = s[end : cm.start()]
                        if name == "a":
                            href = attr(rest, "href")
                            if href:
                                add_link(sub(inner, link=href), href)
                            else:
                                atoms.extend(sub(inner))
                        elif name in ("b", "strong"):
                            atoms.extend(sub(inner, bold=True))
                        elif name in ("i", "em"):
                            atoms.extend(sub(inner, italic=True))
                        elif name == "code":
                            atoms.append(("t", "\u00a0" + htmllib.unescape(re.sub(r"<[^>]+>", "", inner)) + "\u00a0", fmt._replace(code=True)))
                        elif name == "kbd":
                            atoms.append(("t", "\u00a0" + re.sub(r"<[^>]+>", "", inner) + "\u00a0", fmt._replace(bg=T["kbd_bg"], fg=T["inline_fg"], bold=True)))
                        elif name in ("del", "s", "strike"):
                            atoms.extend(sub(inner, strike=True))
                        elif name == "u":
                            atoms.extend(sub(inner, under=True))
                        elif name == "mark":
                            atoms.extend(sub(inner, bold=True, fg=(255, 214, 10)))
                        else:
                            atoms.extend(sub(inner))
                        i = cm.end()
                        continue
                # unknown / unmatched tag: drop it
                flush()
                i = end
                continue
            if s.startswith("<!--", i):
                e = s.find("-->", i)
                i = e + 3 if e != -1 else n
                continue
        if c in "*_~":
            if s.startswith("***", i) and c == "*":
                e = find_close(s, i + 3, "***")
                if e != -1 and not s[i + 3 : i + 4].isspace():
                    flush()
                    atoms.extend(sub(s[i + 3 : e], bold=True, italic=True))
                    i = e + 3
                    continue
            if s.startswith(c * 2, i) and c in "*_~":
                d = c * 2
                e = find_close(s, i + 2, d)
                if e != -1 and not s[i + 2 : i + 3].isspace() and (c != "_" or i == 0 or not s[i - 1].isalnum()):
                    flush()
                    if c == "~":
                        atoms.extend(sub(s[i + 2 : e], strike=True))
                    else:
                        atoms.extend(sub(s[i + 2 : e], bold=True))
                    i = e + 2
                    continue
            if c in "*_" and i + 1 < n and not s[i + 1].isspace():
                if c == "*" or i == 0 or not s[i - 1].isalnum():
                    e = find_close(s, i + 1, c)
                    if e != -1:
                        flush()
                        atoms.extend(sub(s[i + 1 : e], italic=True))
                        i = e + 1
                        continue
        if c == ":" and (i == 0 or not s[i - 1].isalnum()):
            m = re.compile(r":([a-z0-9_+-]+):").match(s, i)
            if m and m.group(1) in EMOJI:
                buf.append(EMOJI[m.group(1)])
                i = m.end()
                continue
        if c == "h" and (s.startswith("http://", i) or s.startswith("https://", i)) and (i == 0 or not s[i - 1].isalnum()):
            m = re.compile(r"https?://[^\s<>\x01]+").match(s, i)
            url = m.group()
            while url and url[-1] in ".,;:!?'\"" or (url.endswith(")") and url.count(")") > url.count("(")):
                url = url[:-1]
            if len(url) > 8:
                flush()
                atoms.append(("t", url, fmt._replace(link=url)))
                i += len(url)
                continue
        buf.append(c)
        i += 1
    flush()
    return atoms


# ----------------------------------------------------------------------------
# word wrapping
# ----------------------------------------------------------------------------


def render_segs(segs):
    out = []
    for text, f in segs:
        if not text:
            continue
        if not ENV.color:
            out.append(text)
            continue
        f2 = f
        if f.code:
            f2 = f2._replace(fg=f.fg if f.fg else T["inline_fg"], bg=T["inline_bg"])
        if f.link:
            f2 = f2._replace(under=True, fg=f2.fg if (f2.fg and f.code) else T["link"])
        s = sgr(f2)
        pre = ("\x1b]8;;%s\x1b\\" % f.link) if (f.link and ENV.osc8) else ""
        post = "\x1b]8;;\x1b\\" if pre else ""
        out.append(pre + s + text + (RST if s else "") + post)
    return "".join(out)


def chip_atom(alt, src):
    label = alt.strip() or os.path.basename(urllib.parse.urlparse(src).path) or "image"
    return "\u00a0" + label + "\u00a0"


def split_words(atoms):
    toks, cur = [], []
    for a in atoms:
        if a[0] == "br":
            if cur:
                toks.append(("w", cur))
                cur = []
            toks.append(("br",))
            continue
        if a[0] == "img":
            text, fmt = chip_atom(a[1], a[2]), a[3]._replace(fg=T["chip_fg"], bg=T["chip_bg"])
        else:
            text, fmt = a[1], a[2]
        for part in re.findall(r"[ \t\n]+|[^ \t\n]+", text):
            if part[0] in " \t\n":
                if cur:
                    toks.append(("w", cur))
                    cur = []
                toks.append(("s", fmt))
            else:
                cur.append((part, fmt))
    if cur:
        toks.append(("w", cur))
    return toks


def flow(atoms, width, center=False):
    width = max(width, 4)
    lines, cur, curw, pend = [], [], 0, None

    def flush():
        nonlocal cur, curw, pend
        line = render_segs(cur)
        if center and curw < width:
            line = " " * ((width - curw) // 2) + line
        lines.append(line)
        cur, curw, pend = [], 0, None

    had = False
    for tok in split_words(atoms):
        if tok[0] == "br":
            flush()
            had = False
            continue
        if tok[0] == "s":
            if cur:
                pend = tok[1]
            continue
        word = tok[1]
        ww = sum(swidth(t) for t, _ in word)
        sp = 1 if (cur and pend is not None) else 0
        if cur and curw + sp + ww > width:
            flush()
            sp = 0
        if ww > width:  # hard-split long words
            for text, f in word:
                for ch in text:
                    cw = swidth(ch)
                    if curw + cw > width:
                        flush()
                    cur.append((ch, f))
                    curw += cw
            had = True
            continue
        if sp:
            sf = pend if (pend.code or pend.bg) else Fmt()
            cur.append((" ", sf))
            curw += 1
        cur.extend(word)
        curw += ww
        pend = None
        had = True
    if cur:
        flush()
    return lines


# ----------------------------------------------------------------------------
# syntax highlighting
# ----------------------------------------------------------------------------

KEYWORDS = set(
    """def class return if elif else for while in not and or is import from as with try except finally raise
lambda yield pass break continue global nonlocal async await None True False self function const let var new
this typeof instanceof delete void export default extends implements interface type enum struct impl trait fn
pub mod use match mut ref static final public private protected abstract package namespace using int float
double bool string char long short unsigned signed null nil true false undefined switch case do goto defer go
chan range select fi then esac echo local readonly unset contract library event emit require revert modifier
payable view pure returns mapping address uint uint256 uint8 bytes storage memory calldata external internal
throw catch begin end elsif unless puts func foreach endif endforeach endwhile fun val when object companion
override open data sealed where dyn crate super unsafe loop in_ constructor get set readonly keyof of
FROM WHERE INSERT UPDATE DELETE JOIN ON GROUP BY ORDER LIMIT CREATE TABLE ALTER DROP INTO VALUES AND OR NOT NULL AS IN
SELECT LEFT RIGHT INNER OUTER HAVING DISTINCT UNION INDEX PRIMARY KEY SET
""".split()
)
SQL_LANGS = {"sql", "mysql", "postgres", "postgresql", "plsql", "lua"}
HASH_LANGS = {"python", "py", "sh", "bash", "shell", "zsh", "fish", "yaml", "yml", "toml", "ruby", "rb", "perl", "pl",
              "dockerfile", "makefile", "make", "ini", "conf", "r", "console", "powershell", "ps1", "env", "vyper"}
SLASH_LANGS = {"js", "javascript", "jsx", "mjs", "ts", "typescript", "tsx", "c", "cpp", "c++", "cc", "h", "hpp", "java",
               "go", "golang", "rust", "rs", "php", "swift", "kotlin", "kt", "scala", "cs", "csharp", "solidity", "sol",
               "tolk", "func", "funcc", "dart", "groovy", "json", "jsonc", "json5", "objc", "zig", "move", "css", "scss",
               "less", "proto", "graphql"}
MARKUP_LANGS = {"html", "xml", "svg", "vue", "xhtml"}
YAMLISH = {"yaml", "yml", "toml", "ini", "conf", "env"}
COM = {"hash": r"#.*", "slash": r"//.*|/\*.*?\*/|/\*.*$", "dash": r"--.*"}


def _mk(c):
    return re.compile(
        r"(?P<com>%s)|(?P<str>\"(?:\\.|[^\"\\])*\"?|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`?)"
        r"|(?P<num>\b(?:0x[0-9a-fA-F_]+|\d[\d_]*(?:\.\d+)?(?:e[+-]?\d+)?)\b)|(?P<id>[A-Za-z_$][\w$]*)" % COM[c]
    )


TOKRE = {k: _mk(k) for k in COM}
TAGRE = re.compile(r"(?P<com><!--.*?-->)|(?P<tag></?[A-Za-z][\w:-]*)|(?P<str>\"[^\"]*\"|'[^']*')|(?P<num>\b\d+\b)")


def family(lang):
    lang = (lang or "").lower()
    if lang in HASH_LANGS:
        return "hash"
    if lang in SLASH_LANGS:
        return "slash"
    if lang in SQL_LANGS:
        return "dash"
    if lang in MARKUP_LANGS:
        return "markup"
    if lang in ("diff", "patch"):
        return "diff"
    return None


def highlight_line(line, lang, fam, state):
    syn = T["syn"]
    if fam == "diff":
        if line.startswith("+") and not line.startswith("+++"):
            return [(line, T["ok"])], state
        if line.startswith("-") and not line.startswith("---"):
            return [(line, T["bad"])], state
        if line.startswith("@@"):
            return [(line, syn["fn"])], state
        return [(line, syn["com"] if line.startswith(("diff ", "index ", "+++", "---")) else None)], state
    if fam == "markup":
        segs, pos = [], 0
        for m in TAGRE.finditer(line):
            if m.start() > pos:
                segs.append((line[pos : m.start()], None))
            k = m.lastgroup
            segs.append((m.group(), {"com": syn["com"], "tag": syn["tag"], "str": syn["str"], "num": syn["num"]}[k]))
            pos = m.end()
        if pos < len(line):
            segs.append((line[pos:], None))
        return segs, state
    rx = TOKRE[fam]
    segs, pos = [], 0
    low = (lang or "").lower()
    if low in YAMLISH:
        km = re.match(r"^(\s*-?\s*)([\w.\-\"']+)(\s*[:=])", line)
        if km:
            segs.extend([(km.group(1), None), (km.group(2), syn["key"]), (km.group(3), None)])
            pos = km.end()
    if state == "block":
        e = line.find("*/")
        if e == -1:
            return [(line, syn["com"])], state
        segs.append((line[: e + 2], syn["com"]))
        pos, state = e + 2, None
    for m in rx.finditer(line, pos):
        if m.start() > pos:
            segs.append((line[pos : m.start()], None))
        k, txt = m.lastgroup, m.group()
        col = None
        if k == "com":
            col = syn["com"]
            if fam == "slash" and txt.startswith("/*") and not txt.endswith("*/"):
                state = "block"
        elif k == "str":
            col = syn["str"]
            if low in ("json", "jsonc", "json5") and re.match(r"\s*:", line[m.end() :]):
                col = syn["key"]
        elif k == "num":
            col = syn["num"]
        else:
            if txt in KEYWORDS or (fam == "dash" and txt.upper() in KEYWORDS):
                col = syn["kw"]
            elif line[m.end() : m.end() + 1] == "(":
                col = syn["fn"]
            elif txt[0].isupper() and len(txt) > 1 and not txt.isupper():
                col = syn["cls"]
            elif low in ("json", "jsonc") and txt in ("true", "false", "null"):
                col = syn["kw"]
        segs.append((txt, col))
        pos = m.end()
    if pos < len(line):
        segs.append((line[pos:], None))
    return segs, state


def chunk_segs(segs, w):
    lines, cur = [[]], 0
    for text, col in segs:
        buf = ""
        for ch in text:
            cw = swidth(ch)
            if cur + cw > w and cur > 0:
                if buf:
                    lines[-1].append((buf, col))
                    buf = ""
                lines.append([])
                cur = 0
            buf += ch
            cur += cw
        if buf:
            lines[-1].append((buf, col))
    return lines


# ----------------------------------------------------------------------------
# images
# ----------------------------------------------------------------------------

UA = "Mozilla/5.0 (X11; Linux x86_64) micromd/" + __version__
CACHE = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "micromd")


DEBUG = bool(os.environ.get("MICROMD_DEBUG"))
LAST_ERR = {}


def _ssl_contexts():
    import ssl
    ctxs = [ssl.create_default_context()]
    try:
        import certifi
        ctxs.append(ssl.create_default_context(cafile=certifi.where()))
    except Exception:
        pass
    for f in ("/etc/ssl/cert.pem", "/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt",
              "/opt/homebrew/etc/ca-certificates/cert.pem", "/usr/local/etc/openssl/cert.pem"):
        if os.path.exists(f):
            try:
                ctxs.append(ssl.create_default_context(cafile=f))
            except Exception:
                pass
    return ctxs


def http_get(url, timeout=15, limit=15_000_000):
    key = os.path.join(CACHE, hashlib.sha1(url.encode()).hexdigest())
    try:
        if os.path.exists(key) and time.time() - os.path.getmtime(key) < 7 * 86400:
            with open(key, "rb") as f:
                return f.read()
    except OSError:
        pass
    url = urllib.parse.quote(url, safe=":/?#[]@!$&'()*+,;=%~-._")
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "image/*,text/*,*/*;q=0.8"})
    data, err = None, None
    for ctx in _ssl_contexts():  # try verified contexts first
        for _ in range(2):
            try:
                with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
                    data = r.read(limit + 1)
                err = None
                break
            except Exception as e:
                err = e
                if "CERTIFICATE" in str(e).upper() or "SSL" in str(e).upper():
                    break
        if data is not None or (err is not None and not ("CERTIFICATE" in str(err).upper() or "SSL" in str(err).upper())):
            break
    if data is None and err is not None and ("CERTIFICATE" in str(err).upper() or "SSL" in str(err).upper()):
        import ssl  # last resort for read-only image bytes: skip verification
        ctx = ssl._create_unverified_context()
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
                data = r.read(limit + 1)
            err = None
        except Exception as e:
            err = e
    if data is None:
        LAST_ERR[url] = repr(err)
        if DEBUG:
            sys.stderr.write("micromd: fetch failed %s: %r\n" % (url, err))
        raise err or OSError("fetch failed")
    if len(data) > limit:
        return None
    try:
        os.makedirs(CACHE, exist_ok=True)
        with open(key, "wb") as f:
            f.write(data)
    except OSError:
        pass
    return data


class Images:
    def __init__(self, base):
        self.base = base  # local directory or http(s) URL of the document
        self.data = {}

    def resolve(self, src):
        src = src.strip()
        if src.startswith("data:"):
            return ("data", src)
        if src.startswith("//"):
            return ("url", "https:" + src)
        if re.match(r"https?://", src):
            return ("url", src)
        if self.base and re.match(r"https?://", self.base):
            return ("url", urllib.parse.urljoin(self.base, src))
        path = urllib.parse.unquote(re.split(r"[?#]", src)[0])
        if not os.path.isabs(path):
            path = os.path.join(self.base or ".", path)
        return ("file", path)

    def fetch(self, src):
        if src in self.data:
            return self.data[src]
        data = None
        try:
            kind, val = self.resolve(src)
            if kind == "data":
                head, _, payload = val.partition(",")
                data = base64.b64decode(payload) if ";base64" in head else urllib.parse.unquote_to_bytes(payload)
            elif kind == "url":
                data = http_get(val)
            else:
                with open(val, "rb") as f:
                    data = f.read()
        except Exception as e:
            data = None
            if DEBUG:
                sys.stderr.write("micromd: image %s: %r\n" % (src, e))
        self.data[src] = data
        return data


def render_image(data, max_cols, max_rows):
    """Bytes -> list of ANSI lines using half-block pixels, or None."""
    if not data or data.lstrip()[:5] in (b"<svg ", b"<?xml") or b"<svg" in data[:300]:
        return None
    try:
        from PIL import Image
    except ImportError:
        return None
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
        im = im.convert("RGBA")
    except Exception as e:
        if DEBUG:
            sys.stderr.write("micromd: cannot decode image (%d bytes): %r\n" % (len(data), e))
        return None
    w, h = im.size
    if w < 1 or h < 1:
        return None
    scale = min(max_cols / w, (max_rows * 2) / h, 1.0)
    nw, nh = max(1, int(w * scale)), max(1, int(h * scale))
    resample = Image.Resampling.LANCZOS if hasattr(Image, "Resampling") else Image.LANCZOS
    im = im.resize((nw, nh), resample)
    if nh % 2:
        canvas = Image.new("RGBA", (nw, nh + 1), (0, 0, 0, 0))
        canvas.paste(im, (0, 0))
        im, nh = canvas, nh + 1
    px = im.load()
    pg = T["page_bg"]

    def pix(x, y):
        r, g, b, a = px[x, y]
        if a < 40:
            return None
        if a < 255:
            f = a / 255
            r, g, b = (int(r * f + pg[0] * (1 - f)), int(g * f + pg[1] * (1 - f)), int(b * f + pg[2] * (1 - f)))
        return (r, g, b)

    rows = []
    for y in range(0, nh, 2):
        out, last = [], (None, None)
        for x in range(nw):
            top, bot = pix(x, y), pix(x, y + 1)
            if top is None and bot is None:
                cell, fg, bg = " ", None, None
            elif bot is None:
                cell, fg, bg = "▀", top, None
            elif top is None:
                cell, fg, bg = "▄", bot, None
            else:
                cell, fg, bg = "▀", top, bot
            if (fg, bg) != last:
                codes = []
                if bg is None:
                    codes.append("49")
                else:
                    codes.append(_c(bg, True))
                if fg is not None:
                    codes.append(_c(fg))
                out.append("\x1b[" + ";".join(codes) + "m")
                last = (fg, bg)
            out.append(cell)
        out.append(RST)
        rows.append("".join(out))
    return rows


# ----------------------------------------------------------------------------
# block parsing
# ----------------------------------------------------------------------------

HR_RE = re.compile(r"^ {0,3}([-*_])(\s*\1){2,}\s*$")
LIST_RE = re.compile(r"^( {0,3})([-*+]|\d{1,9}[.)])( +|$)(.*)$")
FENCE_RE = re.compile(r"^( {0,3})(`{3,}|~{3,})\s*([^`\s]*)[^`]*$")
ATX_RE = re.compile(r"^ {0,3}(#{1,6})(?:\s+(.*?))?(?:\s+#+)?\s*$")
HTML_BLOCK = re.compile(
    r"^ {0,3}</?(div|p|center|details|summary|table|thead|tbody|tr|td|th|ul|ol|li|h[1-6]|hr|section|pre|"
    r"blockquote|picture|figure|figcaption|dl|dt|dd|nav|header|footer|main|article|aside)\b",
    re.I,
)
SEP_RE = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")


def indent_of(l):
    return len(l) - len(l.lstrip(" "))


def is_block_start(l):
    if re.match(r"^ {0,3}(#{1,6}(\s|$)|>|```|~~~)", l) or HR_RE.match(l):
        return True
    m = LIST_RE.match(l)
    if m and (not m.group(2)[0].isdigit() or m.group(2).startswith("1")) and m.group(4).strip():
        return True
    return bool(HTML_BLOCK.match(l))


def split_row(line):
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|") and not line.endswith("\\|"):
        line = line[:-1]
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", line)]


def parse_blocks(lines):
    nodes, i, n = [], 0, len(lines)
    while i < n:
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        if line.lstrip().startswith("<!--"):
            while i < n and "-->" not in lines[i]:
                i += 1
            i += 1
            continue
        m = FENCE_RE.match(line)
        if m:
            ind, fence, lang = len(m.group(1)), m.group(2), m.group(3)
            body, i = [], i + 1
            while i < n:
                cl = re.match(r"^ {0,3}(%s{%d,})\s*$" % (re.escape(fence[0]), len(fence)), lines[i])
                if cl:
                    i += 1
                    break
                body.append(lines[i][ind:] if lines[i][:ind].strip() == "" else lines[i])
                i += 1
            nodes.append({"t": "code", "lang": lang, "text": "\n".join(body)})
            continue
        m = ATX_RE.match(line)
        if m:
            nodes.append({"t": "h", "level": len(m.group(1)), "text": (m.group(2) or "").strip(), "center": False})
            i += 1
            continue
        if HR_RE.match(line):
            nodes.append({"t": "hr"})
            i += 1
            continue
        if re.match(r"^ {0,3}>", line):
            q = []
            while i < n and lines[i].strip():
                l = lines[i]
                if re.match(r"^ {0,3}>", l):
                    q.append(re.sub(r"^ {0,3}> ?", "", l))
                elif is_block_start(l) and not l.lstrip().startswith("<"):
                    break
                else:
                    q.append(l)
                i += 1
            nodes.append({"t": "quote", "nodes": parse_blocks(q)})
            continue
        m = LIST_RE.match(line)
        if m:
            node, i = parse_list(lines, i)
            nodes.append(node)
            continue
        if "|" in line and i + 1 < n and SEP_RE.match(lines[i + 1]) and "-" in lines[i + 1]:
            head = split_row(line)
            sep = split_row(lines[i + 1])
            if len(head) == len(sep):
                aligns = []
                for c in sep:
                    aligns.append("c" if c.startswith(":") and c.endswith(":") else "r" if c.endswith(":") else "l")
                rows, i = [], i + 2
                while i < n and lines[i].strip() and "|" in lines[i] and not is_block_start(lines[i]):
                    rows.append(split_row(lines[i]))
                    i += 1
                nodes.append({"t": "table", "head": head, "aligns": aligns, "rows": rows})
                continue
        if HTML_BLOCK.match(line):
            chunk = []
            while i < n and lines[i].strip():
                chunk.append(lines[i])
                i += 1
            nodes.extend(html_to_nodes("\n".join(chunk)))
            continue
        if indent_of(line) >= 4:
            body = []
            while i < n and (not lines[i].strip() or indent_of(lines[i]) >= 4):
                body.append(lines[i][4:])
                i += 1
            while body and not body[-1].strip():
                body.pop()
            nodes.append({"t": "code", "lang": "", "text": "\n".join(body)})
            continue
        # paragraph (+ setext headings)
        para = [line]
        i += 1
        setext = None
        while i < n and lines[i].strip():
            l = lines[i]
            sm = re.match(r"^ {0,3}(=+|-+)\s*$", l)
            if sm:
                setext = 1 if sm.group(1)[0] == "=" else 2
                i += 1
                break
            if is_block_start(l):
                break
            para.append(l)
            i += 1
        text = join_para(para)
        if setext:
            nodes.append({"t": "h", "level": setext, "text": text, "center": False})
        else:
            nodes.append({"t": "p", "text": text, "center": False})
    return nodes


def join_para(lines):
    out = []
    for k, l in enumerate(lines):
        s = l.strip()
        last = k == len(lines) - 1
        hard = (l.endswith("  ") or l.endswith("\\")) and not last
        if l.endswith("\\") and not last:
            s = s[:-1]
        out.append(s + ("\x01" if hard else ("" if last else " ")))
    return "".join(out).strip()


def parse_list(lines, i):
    n = len(lines)
    m = LIST_RE.match(lines[i])
    ordered = m.group(2)[0].isdigit()
    start = int(m.group(2)[:-1]) if ordered else 1
    mark = m.group(2)[-1] if ordered else m.group(2)
    items = []
    while i < n:
        m = LIST_RE.match(lines[i])
        if not m or HR_RE.match(lines[i]):
            break
        if (m.group(2)[0].isdigit()) != ordered or (m.group(2)[-1] if ordered else m.group(2)) != mark:
            break
        ind, marker = len(m.group(1)), m.group(2)
        sp = len(m.group(3)) if m.group(4).strip() else 1
        if sp > 4:
            sp = 1
        co = ind + len(marker) + sp
        body = [m.group(4)]
        i += 1
        while i < n:
            l = lines[i]
            if not l.strip():
                k = i
                while k < n and not lines[k].strip():
                    k += 1
                if k < n and indent_of(lines[k]) >= co:
                    body.extend([""] * (k - i))
                    i = k
                    continue
                break
            if indent_of(l) >= co:
                body.append(l[co:])
                i += 1
                continue
            if body[-1].strip() and not LIST_RE.match(l) and not is_block_start(l) and not HR_RE.match(l):
                body.append(l.strip())
                i += 1
                continue
            break
        task = None
        nodes = parse_blocks(body)
        if nodes and nodes[0]["t"] == "p":
            tm = re.match(r"^\[( |x|X)\]\s+", nodes[0]["text"])
            if tm:
                task = tm.group(1) != " "
                nodes[0]["text"] = nodes[0]["text"][tm.end() :]
        items.append({"nodes": nodes, "task": task})
        k = i
        while k < n and not lines[k].strip():
            k += 1
        if k < n and k > i:
            m2 = LIST_RE.match(lines[k])
            if m2 and not HR_RE.match(lines[k]) and (m2.group(2)[0].isdigit()) == ordered:
                i = k
                continue
        if i < n and lines[i].strip() == "":
            break
    return {"t": "list", "ordered": ordered, "start": start, "items": items}, i


def html_to_nodes(text):
    center = bool(re.search(r"align\s*=\s*[\"']?center|<center", text, re.I))
    nodes = []
    # <pre><code>…</code></pre>
    parts = re.split(r"(<pre[^>]*>.*?</pre>|<h[1-6][^>]*>.*?</h[1-6]>)", text, flags=re.S | re.I)
    for part in parts:
        pm = re.match(r"<pre[^>]*>(.*?)</pre>$", part, re.S | re.I)
        hm = re.match(r"<h([1-6])([^>]*)>(.*?)</h\1>$", part, re.S | re.I)
        if pm:
            code = htmllib.unescape(re.sub(r"</?code[^>]*>", "", pm.group(1)))
            nodes.append({"t": "code", "lang": "", "text": code.strip("\n")})
        elif hm:
            nodes.append({"t": "h", "level": int(hm.group(1)), "text": re.sub(r"\s+", " ", hm.group(3)).strip(),
                          "center": center or bool(re.search(r"align\s*=\s*[\"']?center", hm.group(2), re.I))})
        else:
            t = part
            t = re.sub(r"<summary[^>]*>(.*?)</summary>", r"\n\n**▸ \1**\n\n", t, flags=re.S | re.I)
            t = re.sub(r"<hr[^>]*>", "\n\n---\n\n", t, flags=re.I)
            t = re.sub(r"<li[^>]*>", "\n- ", t, flags=re.I)
            t = re.sub(r"</?(div|p|center|details|table|thead|tbody|tr|ul|ol|li|section|figure|figcaption|blockquote|picture|dl|dt|dd|nav|header|footer|main|article|aside)[^>]*>", "\n\n", t, flags=re.I)
            t = re.sub(r"</?t[dh][^>]*>", " ", t, flags=re.I)
            sub = [l.strip() for l in t.split("\n")]
            for nd in parse_blocks(sub):
                if center and nd["t"] in ("p", "h"):
                    nd["center"] = True
                nodes.append(nd)
    return nodes


def collect_defs(text):
    defs, out, fence = {}, [], None
    for l in text.split("\n"):
        fm = re.match(r"^ {0,3}(`{3,}|~{3,})", l)
        if fm:
            if fence is None:
                fence = fm.group(1)[0]
            elif l.strip().startswith(fence):
                fence = None
        if fence is None:
            dm = re.match(r"^ {0,3}\[([^\]^][^\]]*)\]:\s*(<[^>]+>|\S+)(?:\s+.*)?$", l)
            if dm:
                defs[dm.group(1).strip().lower()] = dm.group(2).strip("<>")
                continue
        out.append(l)
    return defs, "\n".join(out)


# ----------------------------------------------------------------------------
# block rendering
# ----------------------------------------------------------------------------

ALERTS = {
    "NOTE": ("ⓘ Note", (88, 166, 255)), "TIP": ("✦ Tip", (63, 185, 80)),
    "IMPORTANT": ("✱ Important", (163, 113, 247)), "WARNING": ("▲ Warning", (210, 153, 34)),
    "CAUTION": ("✖ Caution", (248, 81, 73)),
}


class Renderer:
    def __init__(self, width, defs, images, max_img_cols=72, max_img_rows=22):
        self.width, self.defs, self.images = width, defs, images
        self.fg = None
        self.depth = 0
        self.max_img_cols, self.max_img_rows = max_img_cols, max_img_rows

    def inline(self, text, **kw):
        return parse_inline(text, Fmt(fg=self.fg, **kw), self.defs)

    def blocks(self, nodes, width, tight=False):
        out = []
        for k, node in enumerate(nodes):
            lines = self.block(node, width)
            if not lines:
                continue
            if out and not (tight and node["t"] == "list"):
                out.append("")
            out.extend(lines)
        return out

    def block(self, node, width):
        return getattr(self, "r_" + node["t"])(node, width)

    # -- leaf blocks --
    def r_h(self, node, width):
        lvl = node["level"]
        color = T["h%d" % lvl]
        atoms = self.inline(node["text"], bold=lvl <= 5, italic=lvl == 6)
        atoms = [(a[0], a[1], a[2]._replace(fg=a[2].fg if (a[2].code or a[2].link) else color)) if a[0] == "t" else a for a in atoms]
        lines = flow(atoms, width, center=node.get("center"))
        if not lines:
            return []
        if lvl == 1:
            lines = [S("█ ", fg=T["accent"]) + l if not node.get("center") else l for l in lines] if ENV.color else lines
            if not node.get("center"):
                lines.append(S("━" * width, fg=T["accent"]))
        elif lvl == 2:
            if not node.get("center"):
                lines.append(S("─" * width, fg=T["border"]))
        elif lvl == 3 and ENV.color and not node.get("center"):
            lines = [S("▍", fg=color) + " " + l if k == 0 else "  " + l for k, l in enumerate(lines)]
        return lines

    def r_hr(self, node, width):
        return [S("─" * width, fg=T["border"])]

    def r_p(self, node, width):
        atoms = self.inline(node["text"])
        center = node.get("center")
        out, run = [], []

        def emit_run():
            nonlocal run
            if any((a[0] != "t" or a[1].strip()) for a in run):
                out.extend(flow(run, width, center))
            run = []

        for a in atoms:
            if a[0] == "img" and ENV.images and not BADGE_RE.search(a[2]):
                rows = render_image(self.images.fetch(a[2]), min(self.max_img_cols, width), self.max_img_rows)
                if rows:
                    emit_run()
                    for r in rows:
                        pad = (width - vlen(r)) // 2 if center and vlen(r) < width else 0
                        out.append(" " * pad + r)
                    continue
            run.append(a)
        emit_run()
        return out

    def r_code(self, node, width):
        lang, text = node["lang"], node["text"].replace("\t", "    ")
        fam = family(lang)
        inner = max(width - 2, 8)
        bg = T["code_bg"]
        raw = text.split("\n") if text else [""]
        body, state = [], None
        for ln in raw:
            if fam:
                segs, state = highlight_line(ln, lang, fam, state)
            else:
                segs = [(ln, None)]
            for chunk in chunk_segs(segs, inner) if ln else [[]]:
                w = sum(swidth(t) for t, _ in chunk)
                if ENV.color:
                    s = "".join(S(t, fg=c or T["code_plain"], bg=bg) for t, c in chunk)
                    body.append(S(" ", bg=bg) + s + S(" " * (inner - w + 1), bg=bg))
                else:
                    body.append("  " + "".join(t for t, _ in chunk))
        if not ENV.color:
            return ([("  [" + lang + "]")] if lang else []) + body
        label = ""
        if lang:
            lw = swidth(lang)
            label = S(" " * (width - lw - 1), bg=bg) + S(lang, fg=T["muted"], bg=bg, italic=True) + S(" ", bg=bg)
        blank = S(" " * width, bg=bg)
        return [label or blank] + body + [blank]

    def r_quote(self, node, width):
        nodes = [dict(n) for n in node["nodes"]]
        color, title = T["border"], None
        if nodes and nodes[0]["t"] == "p":
            m = re.match(r"^\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]\s*", nodes[0]["text"], re.I)
            if m:
                label, color = ALERTS[m.group(1).upper()]
                title = S(label, fg=color, bold=True)
                nodes[0]["text"] = nodes[0]["text"][m.end() :].lstrip("\x01 ")
                if not nodes[0]["text"].strip():
                    nodes.pop(0)
        old = self.fg
        self.fg = None if title else T["muted"]
        inner = self.blocks(nodes, width - 2)
        self.fg = old
        if title:
            inner = [title] + inner
        bar = S("┃ ", fg=color) if ENV.color else "> "
        return [bar + l for l in inner] or [bar]

    def r_list(self, node, width):
        self.depth += 1
        bullets = ["•", "◦", "▪"]
        nums = [str(node["start"] + k) + "." for k in range(len(node["items"]))]
        nw = max((len(x) for x in nums), default=2)
        out = []
        for k, item in enumerate(node["items"]):
            if item["task"] is not None:
                marker = S("☑", fg=T["ok"]) if item["task"] else S("☐", fg=T["muted"])
                if not ENV.color:
                    marker = "[x]" if item["task"] else "[ ]"
            elif node["ordered"]:
                marker = S(nums[k].rjust(nw), fg=T["muted"])
            else:
                marker = S(bullets[(self.depth - 1) % 3], fg=T["muted"])
            mw = vlen(marker) + 1
            kids = self.blocks(item["nodes"], width - mw, tight=True)
            if not kids:
                out.append(marker)
                continue
            for j, l in enumerate(kids):
                out.append((marker + " " if j == 0 else " " * mw) + l)
        self.depth -= 1
        return out

    def r_table(self, node, width):
        head, rows, aligns = node["head"], node["rows"], node["aligns"]
        nc = len(head)
        grid = [[self.inline(c, bold=True) for c in head]]
        for r in rows:
            grid.append([self.inline(r[c] if c < len(r) else "") for c in range(nc)])
        nat = []
        for c in range(nc):
            mx = 1
            for r in grid:
                for l in flow(r[c], 10**6):
                    mx = max(mx, vlen(l))
            nat.append(mx)
        avail = width - (3 * nc + 1)
        if avail < nc * 3:
            return [" | ".join(plain_text(a) for a in r) for r in grid]
        ws = nat[:]
        while sum(ws) > avail:
            k = ws.index(max(ws))
            if ws[k] <= 4:
                break
            ws[k] -= 1
        b = lambda s: S(s, fg=T["border"])
        def rule(l, m, r):
            return b(l + m.join("─" * (w + 2) for w in ws) + r)
        out = [rule("┌", "┬", "┐")]
        for ri, r in enumerate(grid):
            cells = [flow(r[c], ws[c]) or [""] for c in range(nc)]
            h = max(len(x) for x in cells)
            for ln in range(h):
                parts = []
                for c in range(nc):
                    txt = cells[c][ln] if ln < len(cells[c]) else ""
                    pad = ws[c] - vlen(txt)
                    al = aligns[c]
                    if al == "r":
                        txt = " " * pad + txt
                    elif al == "c":
                        txt = " " * (pad // 2) + txt + " " * (pad - pad // 2)
                    else:
                        txt = txt + " " * pad
                    parts.append(" " + txt + " ")
                out.append(b("│") + b("│").join(parts) + b("│"))
            if ri == 0:
                out.append(rule("├", "┼", "┤"))
        out.append(rule("└", "┴", "┘"))
        return out


# ----------------------------------------------------------------------------
# driver
# ----------------------------------------------------------------------------


def detect_color_depth():
    if os.environ.get("MICROMD_COLOR") == "256":
        return False
    if os.environ.get("MICROMD_COLOR") == "truecolor":
        return True
    if os.environ.get("COLORTERM", "").lower() in ("truecolor", "24bit"):
        return True
    if os.environ.get("TERM_PROGRAM") or os.environ.get("WT_SESSION") or os.environ.get("KITTY_WINDOW_ID"):
        return True
    t = os.environ.get("TERM", "")
    return any(x in t for x in ("kitty", "alacritty", "direct", "wezterm", "ghostty", "foot"))


def github_raw(url):
    """Map github.com URLs to raw markdown URLs."""
    u = urllib.parse.urlparse(url)
    if u.netloc not in ("github.com", "www.github.com"):
        return url
    p = [x for x in u.path.split("/") if x]
    if len(p) >= 5 and p[2] == "blob":
        return "https://raw.githubusercontent.com/%s/%s/%s/%s" % (p[0], p[1], p[3], "/".join(p[4:]))
    if len(p) >= 2 and (len(p) == 2 or p[2] == "tree"):
        return "https://raw.githubusercontent.com/%s/%s/HEAD/README.md" % (p[0], p[1])
    return url


def load_source(arg):
    """-> (text, base, label)"""
    if arg == "-":
        return sys.stdin.read(), os.getcwd(), "stdin"
    if re.match(r"https?://", arg):
        url = github_raw(arg)
        data = http_get(url, timeout=15, limit=5_000_000)
        return data.decode("utf-8", "replace"), url.rsplit("/", 1)[0] + "/", arg
    with open(arg, "rb") as f:
        return f.read().decode("utf-8", "replace"), os.path.dirname(os.path.abspath(arg)), arg


def prefetch(text, images):
    srcs = set(re.findall(r"!\[[^\]]*\]\(\s*<?([^)\s>]+)", text))
    srcs |= set(re.findall(r"<img\b[^>]*?\bsrc\s*=\s*[\"']([^\"']+)", text, re.I))
    srcs = {s for s in srcs if not BADGE_RE.search(s)}
    if not srcs:
        return
    with ThreadPoolExecutor(max_workers=8) as ex:
        list(ex.map(images.fetch, srcs))


def less_version():
    try:
        out = subprocess.run(["less", "--version"], capture_output=True, text=True, timeout=3).stdout
        m = re.search(r"less (\d+)", out)
        return int(m.group(1)) if m else 0
    except Exception:
        return -1


def main(argv=None):
    global T
    ap = argparse.ArgumentParser(prog="micromd", description="Render Markdown in the terminal, GitHub style.")
    ap.add_argument("files", nargs="*", help="markdown file(s), URL(s), or - for stdin")
    ap.add_argument("-w", "--width", type=int, help="content width (default: terminal width, max 110)")
    ap.add_argument("--no-images", action="store_true", help="don't fetch/render images")
    ap.add_argument("--no-pager", action="store_true", help="never use a pager")
    ap.add_argument("--light", action="store_true", help="light theme")
    ap.add_argument("--dark", action="store_true", help="dark theme")
    ap.add_argument("--color", action="store_true", help="force color even when piped")
    ap.add_argument("--256", dest="c256", action="store_true", help="use 256-color palette instead of truecolor")
    ap.add_argument("--img-width", type=int, default=72, help="max image width in columns (default 72)")
    ap.add_argument("--img-height", type=int, default=22, help="max image height in rows (default 22)")
    ap.add_argument("--debug", action="store_true", help="print image fetch/decode errors to stderr")
    ap.add_argument("-v", "--version", action="version", version="micromd " + __version__)
    a = ap.parse_args(argv)
    global DEBUG
    DEBUG = DEBUG or a.debug

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    files = a.files
    if not files:
        if sys.stdin.isatty():
            ap.print_help()
            return 0
        files = ["-"]

    tty = sys.stdout.isatty()
    ENV.color = (tty or a.color) and "NO_COLOR" not in os.environ
    ENV.truecolor = False if a.c256 else detect_color_depth()
    ENV.images = ENV.color and not a.no_images
    term = os.environ.get("TERM", "")
    ENV.osc8 = ENV.color and term not in ("linux", "dumb") and os.environ.get("TERM_PROGRAM") != "Apple_Terminal"
    light = a.light or (not a.dark and os.environ.get("MICROMD_THEME") == "light")
    if not a.light and not a.dark and not os.environ.get("MICROMD_THEME"):
        fb = os.environ.get("COLORFGBG", "")
        light = fb.split(";")[-1] in ("7", "15") if fb else False
    T = LIGHT if light else DARK

    cols, rows = shutil.get_terminal_size((100, 30))
    margin = 2 if cols >= 50 else 0
    width = a.width or min(cols - margin * 2, 110)
    width = max(width, 20)

    def build(osc8):
        ENV.osc8 = osc8
        out = []
        for idx, f in enumerate(files):
            try:
                text, base, label = load_source(f)
            except Exception as e:
                sys.stderr.write("micromd: cannot read %s: %s\n" % (f, e))
                continue
            if len(files) > 1:
                out += ([""] if idx else []) + [S("── %s " % label + "─" * max(0, width - len(label) - 4), fg=T["muted"], bold=True), ""]
            lines = render_document_cfg(text, base, width, ENV.images, a)
            out += lines
        return [(" " * margin + l) if l else l for l in out]

    def render_document_cfg(text, base, w, imgs, args):
        text = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff").expandtabs(4)
        front = None
        fm = re.match(r"^---\n(.*?\n)---\n", text, re.S)
        if fm and re.search(r"^\w[\w-]*:", fm.group(1), re.M):
            front, text = fm.group(1).rstrip("\n"), text[fm.end() :]
        defs, text = collect_defs(text)
        images = Images(base)
        if imgs:
            if tty:
                sys.stderr.write("\r\x1b[2mfetching images…\x1b[0m")
                sys.stderr.flush()
            prefetch(text, images)
            if tty:
                sys.stderr.write("\r\x1b[2K")
                sys.stderr.flush()
        nodes = parse_blocks(text.split("\n"))
        if front:
            nodes.insert(0, {"t": "code", "lang": "yaml", "text": front})
        rd = Renderer(w, defs, images, args.img_width, args.img_height)
        return rd.blocks(nodes, w)

    pager = None
    if tty and not a.no_pager and shutil.which("less"):
        pager = less_version()
    lines = build(ENV.osc8)
    use_pager = bool(pager is not None and pager >= 0 and len(lines) + 1 > rows)
    if use_pager and pager < 590 and ENV.osc8:
        lines = build(False)
    output = "\n".join(lines).rstrip("\n") + "\n"
    if not ENV.color:
        output = ANSI_RE.sub("", output)
    try:
        if use_pager:
            env = dict(os.environ, LESSCHARSET="utf-8")
            p = subprocess.Popen(["less", "-R", "-K"], stdin=subprocess.PIPE, env=env)
            try:
                p.stdin.write(("\n" + output).encode("utf-8", "replace"))
                p.stdin.close()
            except BrokenPipeError:
                pass
            try:
                p.wait()
            except KeyboardInterrupt:
                pass
        else:
            sys.stdout.write("\n" + output if tty else output)
            sys.stdout.flush()
    except BrokenPipeError:
        try:
            sys.stdout = None
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
