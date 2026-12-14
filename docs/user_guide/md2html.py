"""Minimal Markdown -> HTML (and PDF) for the Trellis Cam user guide. No dependencies.

Supports what docs/USER_MANUAL.md uses: headings (with GitHub-style anchor ids, so internal
links work in the PDF), paragraphs, bullet/numbered lists (one nesting level), tables,
images, fenced code blocks (also indented inside list items), > quotes (warnings/notes),
bold/italic/code/links, raw <a id="..."></a> anchor lines, and <!-- pagebreak --> comments.

Build the printable guide (Windows, from the repository root):

    python docs\\user_guide\\md2html.py docs\\USER_MANUAL.md docs\\user_guide\\Trellis_Cam_User_Guide.pdf

A .pdf output first writes <name>.html next to it, then prints it with headless Microsoft Edge
(--headless --disable-gpu --no-pdf-header-footer --print-to-pdf=...). A .html output stops there.
Check a few pages afterwards, e.g. with poppler:  pdftoppm -png -r 60 -f 1 -l 4 <pdf> page
"""
import html
import os
import re
import subprocess
import sys

EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
TITLE = "Trellis Cam user guide"


def slug(text, seen):
    """GitHub's heading anchor: lowercase, drop punctuation except - and _, spaces -> -."""
    s = re.sub(r"<[^>]+>", "", text)
    s = re.sub(r"[`*]", "", s)
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    s = s.strip().lower()
    s = re.sub(r"[^\w\- ]", "", s, flags=re.UNICODE)
    s = s.replace(" ", "-")
    base, n = s, seen.get(s, 0)
    if n:
        s = "%s-%d" % (base, n)
    seen[base] = n + 1
    return s


def inline(s):
    codes = []

    def keep(m):
        codes.append("<code>" + html.escape(m.group(1)) + "</code>")
        return "\x00%d\x00" % (len(codes) - 1)

    s = re.sub(r"`([^`]+)`", keep, s)
    s = html.escape(s, quote=False)
    s = s.replace("&lt;br&gt;", "<br>")
    s = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", lambda m: '<img alt="%s" src="%s">' % (m.group(1), m.group(2)), s)
    s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<![\w*])\*([^*\s][^*]*)\*(?![\w*])", r"<em>\1</em>", s)
    s = re.sub(r"\x00(\d+)\x00", lambda m: codes[int(m.group(1))], s)
    return s


def cells(row):
    row = row.strip()
    if row.startswith("|"):
        row = row[1:]
    if row.endswith("|"):
        row = row[:-1]
    parts, cur, esc, in_code = [], "", False, False
    for ch in row:  # split on | that is neither escaped nor inside `code`
        if ch == "`":
            in_code = not in_code
        if ch == "|" and not esc and not in_code:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
        esc = ch == "\\"
    parts.append(cur)
    return [p.strip().replace("\\|", "|") for p in parts]


def convert(lines):
    out, para, seen = [], [], {}
    i = 0

    def flush():
        if para:
            txt = " ".join(para)
            if re.fullmatch(r"!\[[^\]]*\]\([^)]+\)", txt.strip()):
                out.append("<figure>" + inline(txt) + "</figure>")
            else:
                out.append("<p>" + inline(txt) + "</p>")
            del para[:]

    def code_block(start):
        """Fenced block starting at lines[start] (fence may be indented). Returns (html, next)."""
        indent = len(lines[start]) - len(lines[start].lstrip())
        j, buf = start + 1, []
        while j < len(lines) and not lines[j].strip().startswith("```"):
            ln = lines[j]
            buf.append(ln[indent:] if ln[:indent].strip() == "" else ln)
            j += 1
        return "<pre><code>" + html.escape("\n".join(buf)) + "</code></pre>", j + 1

    while i < len(lines):
        ln = lines[i]
        if ln.strip().startswith("```"):
            flush()
            block, i = code_block(i)
            out.append(block)
            continue
        m = re.match(r"(#{1,4})\s+(.*)", ln)
        if m:
            flush()
            n = len(m.group(1))
            t = m.group(2).strip()
            cls = ' class="pb"' if n == 2 else ""
            out.append('<h%d id="%s"%s>%s</h%d>' % (n, slug(t, seen), cls, inline(t), n))
            i += 1
            continue
        if re.match(r'^\s*<a id="[^"]+"></a>\s*$', ln):
            flush()
            out.append(ln.strip())
            i += 1
            continue
        if ln.strip().startswith("<!--"):
            flush()
            if "pagebreak" in ln:
                out.append('<div class="pb"></div>')
            while i < len(lines) and "-->" not in lines[i]:
                i += 1
            i += 1
            continue
        if ln.startswith(">"):
            flush()
            buf = []
            while i < len(lines) and lines[i].startswith(">"):
                buf.append(lines[i][1:].strip())
                i += 1
            inner = convert(buf)
            kind = "warn" if re.match(r"^\*\*(⚠|Warning|Caution)", buf[0] or "") else (
                "spec" if "being finalised" in " ".join(buf) else "note")
            out.append('<blockquote class="%s">%s</blockquote>' % (kind, inner))
            continue
        if ln.startswith("|") and i + 1 < len(lines) and re.match(r"^\|[\s:|-]+\|?\s*$", lines[i + 1]):
            flush()
            hdr = cells(ln)
            i += 2
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                rows.append(cells(lines[i]))
                i += 1
            t = ["<table><thead><tr>" + "".join("<th>%s</th>" % inline(c) for c in hdr) + "</tr></thead><tbody>"]
            for r in rows:
                t.append("<tr>" + "".join("<td>%s</td>" % inline(c) for c in r) + "</tr>")
            t.append("</tbody></table>")
            out.append("".join(t))
            continue
        if re.match(r"^\s*([-*]|\d+\.)\s+", ln):
            flush()
            ordered = bool(re.match(r"^\s*\d+\.", ln))
            tag = "ol" if ordered else "ul"
            items = []  # [indent, html, ordered]
            while i < len(lines):
                l2 = lines[i]
                mm = re.match(r"^(\s*)([-*]|\d+\.)\s+(.*)", l2)
                if mm:
                    items.append([len(mm.group(1)), inline(mm.group(3)), bool(re.match(r"\d", mm.group(2)))])
                    i += 1
                elif items and l2.strip().startswith("```") and l2.startswith(" "):
                    block, i = code_block(i)
                    items[-1][1] += block
                elif items and l2.startswith("  ") and l2.strip():
                    items[-1][1] += " " + inline(l2.strip())
                    i += 1
                elif items and not l2.strip():
                    # a blank line inside a list: keep the list going if an indented
                    # continuation (e.g. a code block) or another item of the same kind follows
                    j = i
                    while j < len(lines) and not lines[j].strip():
                        j += 1
                    nxt = lines[j] if j < len(lines) else ""
                    if nxt.startswith("   ") or (ordered and re.match(r"^\d+\.\s", nxt)):
                        i = j
                    else:
                        break
                else:
                    break
            first = re.match(r"^\s*(\d+)\.", ln)
            start = int(first.group(1)) if first else 1
            h = ["<%s%s>" % (tag, ' start="%d"' % start if ordered and start != 1 else "")]
            sub = None
            for ind, txt, od in items:
                if ind >= 2 and sub is None:
                    sub = "ol" if od else "ul"
                    if h[-1].endswith("</li>"):
                        h[-1] = h[-1][:-5]
                    h.append("<%s>" % sub)
                if ind < 2 and sub is not None:
                    h.append("</%s></li>" % sub)
                    sub = None
                h.append("<li>%s</li>" % txt)
            if sub is not None:
                h.append("</%s></li>" % sub)
            h.append("</%s>" % tag)
            out.append("".join(h))
            continue
        if not ln.strip() or re.fullmatch(r"\s*-{3,}\s*", ln):
            flush()  # blank line, or a --- rule (chapters already start on a new page)
            i += 1
            continue
        para.append(ln.strip())
        i += 1
    flush()
    return "\n".join(out)


CSS = """
@page { size: A4; margin: 15mm 14mm 15mm 14mm; }
body { font-family: 'Segoe UI', Arial, sans-serif; font-size: 9.6pt; line-height: 1.42; color: #1a1a1a; }
h1 { font-size: 22pt; margin: 0 0 6pt; color: #1d3b2a; }
h2 { font-size: 14pt; color: #1d3b2a; border-bottom: 2px solid #2f6b45; padding-bottom: 2pt; margin-top: 0; page-break-after: avoid; }
h3 { font-size: 11.2pt; margin-top: 12pt; page-break-after: avoid; color: #1d3b2a; }
h4 { font-size: 10pt; margin-top: 10pt; page-break-after: avoid; }
h1 + p, h1 + p + p { font-size: 10.5pt; }
table { border-collapse: collapse; width: 100%; margin: 6pt 0 8pt; font-size: 8.4pt; page-break-inside: auto; }
tr { page-break-inside: avoid; }
th, td { border: 1px solid #9aa89f; padding: 2.5pt 4pt; vertical-align: top; text-align: left; }
th { background: #e3f3e8; }
code { font-family: Consolas, monospace; font-size: 8.4pt; background: #f1f3f1; padding: 0 2px; }
pre { background: #f4f6f3; border: 1px solid #c9d3cc; padding: 5pt; font-size: 8pt; white-space: pre-wrap; word-break: break-all; page-break-inside: avoid; }
pre code { background: none; padding: 0; }
figure { margin: 6pt 0; text-align: center; page-break-inside: avoid; }
img { max-width: 100%; max-height: 120mm; }
figure img { max-width: 72%; max-height: 80mm; }
td img { max-height: 92mm; }
p { margin: 4pt 0 6pt; }
p > em:only-child { display: block; font-size: 8.6pt; color: #444; text-align: center; }
ul, ol { margin: 3pt 0 6pt; padding-left: 18pt; }
li { margin: 1.5pt 0; }
li pre { margin: 3pt 0; }
blockquote { margin: 6pt 0; padding: 4pt 8pt; border-left: 4px solid #2f6b45; background: #eef6f0; page-break-inside: avoid; }
blockquote.warn { border-left-color: #a12020; background: #fdecec; }
blockquote.spec { border-left-color: #b07000; background: #fff4d6; }
blockquote p { margin: 2pt 0; }
a { color: #1d5a33; }
.pb { page-break-before: always; }
"""


def main(argv):
    if len(argv) < 3:
        print(__doc__)
        return 2
    src, dst = argv[1], argv[2]
    base = os.path.dirname(os.path.abspath(src)).replace("\\", "/")
    body = convert(open(src, encoding="utf-8").read().split("\n"))
    doc = ("<!DOCTYPE html><html><head><meta charset='utf-8'><base href='file:///%s/'><title>%s</title>"
           "<style>%s</style></head><body>%s</body></html>") % (base.replace(" ", "%20"), TITLE, CSS, body)
    html_path = dst[:-4] + ".html" if dst.lower().endswith(".pdf") else dst
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(doc)
    print("wrote", html_path)
    if dst.lower().endswith(".pdf"):
        url = "file:///" + os.path.abspath(html_path).replace("\\", "/").replace(" ", "%20")
        subprocess.run([EDGE, "--headless", "--disable-gpu", "--no-pdf-header-footer",
                        "--print-to-pdf=" + os.path.abspath(dst), url], check=True)
        print("wrote", dst)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
