"""Minimal Markdown -> HTML for printing docs/TROUBLESHOOTING.md (adapted from the stress test
report converter): headings with GitHub-style ids, raw <a id="..."></a> anchor lines, paragraphs,
lists (one nesting level, numbered lists keep their numbers), tables, images, fenced code blocks
(also indented inside lists), bold/italic/code/links. No dependencies.
usage: python md2html.py in.md out.html [title]
Print to PDF with headless Edge:
  msedge --headless --disable-gpu --no-pdf-header-footer --print-to-pdf=out.pdf file:///.../out.html"""
import html, re, sys, os

src, dst = sys.argv[1], sys.argv[2]
base = os.path.dirname(os.path.abspath(src)).replace("\\", "/")
lines = open(src, encoding="utf-8").read().split("\n")
title = sys.argv[3] if len(sys.argv) > 3 else next((l[2:].strip() for l in lines if l.startswith("# ")), "Document")
used_ids = set()


def slug(t):
    """GitHub-style heading id (lower case, punctuation dropped, spaces -> '-')."""
    t = re.sub(r"<[^>]+>", "", t)
    t = re.sub(r"[^\w\- ]", "", t.lower()).replace(" ", "-")
    base, k = t, 1
    while t in used_ids:
        t = "%s-%d" % (base, k); k += 1
    used_ids.add(t)
    return t


def inline(s):
    codes = []
    def keep(m):
        codes.append("<code>" + html.escape(m.group(1)) + "</code>")
        return "\x00%d\x00" % (len(codes) - 1)
    s = re.sub(r"`([^`]+)`", keep, s)
    s = html.escape(s, quote=False)
    s = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", lambda m: '<img alt="%s" src="%s">' % (m.group(1), m.group(2)), s)
    s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<![\w*])\*([^*\s][^*]*)\*(?![\w*])", r"<em>\1</em>", s)
    s = re.sub(r"\x00(\d+)\x00", lambda m: codes[int(m.group(1))], s)
    return s


def cells(row):
    row = row.strip()
    if row.startswith("|"): row = row[1:]
    if row.endswith("|"): row = row[:-1]
    parts, cur, esc = [], "", False
    for ch in row:  # split on | not escaped
        if ch == "|" and not esc:
            parts.append(cur); cur = ""
        else:
            cur += ch
        esc = (ch == "\\")
    parts.append(cur)
    return [p.strip().replace("\\|", "|") for p in parts]


out, i, para = [], 0, []
def flush():
    global para
    if para:
        txt = " ".join(para)
        if re.fullmatch(r"!\[[^\]]*\]\([^)]+\)", txt.strip()):
            out.append('<figure>' + inline(txt) + '</figure>')
        else:
            out.append("<p>" + inline(txt) + "</p>")
        para = []

while i < len(lines):
    ln = lines[i]
    if re.match(r"^\s*(<a id=\"[^\"]+\"></a>)+\s*$", ln):
        flush(); out.append(ln.strip()); i += 1; continue
    if ln.strip().startswith("```"):
        flush(); j = i + 1; buf = []
        ind = len(ln) - len(ln.lstrip())
        while j < len(lines) and not lines[j].strip().startswith("```"):
            buf.append(lines[j][ind:] if lines[j][:ind].strip() == "" else lines[j]); j += 1
        out.append("<pre><code>" + html.escape("\n".join(buf)) + "</code></pre>")
        i = j + 1; continue
    m = re.match(r"(#{1,4})\s+(.*)", ln)
    if m:
        flush(); n = len(m.group(1))
        cls = ' class="pb"' if n == 2 and "<!--pb-->" in m.group(2) else ""
        t = m.group(2).replace("<!--pb-->", "").strip()
        out.append('<h%d%s id="%s">%s</h%d>' % (n, cls, slug(t.replace("`", "")), inline(t), n)); i += 1; continue
    if ln.strip() == "---":
        flush(); out.append("<hr>"); i += 1; continue
    if ln.strip().startswith("<!--"):
        flush()
        if "pagebreak" in ln: out.append('<div class="pb"></div>')
        i += 1; continue
    if ln.startswith("|") and i + 1 < len(lines) and re.match(r"^\|[\s:|-]+\|?\s*$", lines[i + 1]):
        flush(); hdr = cells(ln); i += 2; rows = []
        while i < len(lines) and lines[i].startswith("|"):
            rows.append(cells(lines[i])); i += 1
        t = ["<table><thead><tr>" + "".join("<th>%s</th>" % inline(c) for c in hdr) + "</tr></thead><tbody>"]
        for r in rows:
            t.append("<tr>" + "".join("<td>%s</td>" % inline(c) for c in r) + "</tr>")
        t.append("</tbody></table>")
        out.append("".join(t)); continue
    if re.match(r"^\s*([-*]|\d+\.)\s+", ln):
        flush()
        mo = re.match(r"^\s*(\d+)\.", ln)
        ordered = bool(mo)
        tag = "ol" if ordered else "ul"
        start = int(mo.group(1)) if mo else 1
        items = []
        while i < len(lines) and not lines[i].strip().startswith("```") and (re.match(r"^\s*([-*]|\d+\.)\s+", lines[i]) or (lines[i].startswith("  ") and lines[i].strip() and items)):
            l2 = lines[i]
            mm = re.match(r"^(\s*)([-*]|\d+\.)\s+(.*)", l2)
            if mm:
                items.append([len(mm.group(1)), mm.group(3)])
            else:
                items[-1][1] += " " + l2.strip()
            i += 1
        # one level of nesting
        h = ['<%s start="%d">' % (tag, start) if ordered and start != 1 else "<%s>" % tag]; open_sub = False
        for k, (ind, txt) in enumerate(items):
            if ind >= 2 and not open_sub:
                h[-1] = h[-1][:-5] if h[-1].endswith("</li>") else h[-1]
                h.append("<ul>"); open_sub = True
            if ind < 2 and open_sub:
                h.append("</ul></li>"); open_sub = False
            h.append("<li>%s</li>" % inline(txt))
        if open_sub: h.append("</ul></li>")
        h.append("</%s>" % tag); out.append("".join(h)); continue
    if not ln.strip():
        flush(); i += 1; continue
    para.append(ln.strip()); i += 1
flush()

css = """
@page { size: A4; margin: 16mm 15mm 16mm 15mm; }
body { font-family: 'Segoe UI', Arial, sans-serif; font-size: 9.6pt; line-height: 1.4; color: #1a1a1a; }
h1 { font-size: 18pt; margin: 0 0 4pt; }
h2 { font-size: 13pt; border-bottom: 1.5px solid #333; padding-bottom: 2pt; margin-top: 16pt; page-break-after: avoid; }
h3 { font-size: 11pt; margin-top: 12pt; page-break-after: avoid; }
h4 { font-size: 10pt; margin-top: 10pt; page-break-after: avoid; }
table { border-collapse: collapse; width: 100%; margin: 6pt 0 8pt; font-size: 8.4pt; page-break-inside: auto; }
tr { page-break-inside: avoid; }
th, td { border: 1px solid #999; padding: 2.5pt 4pt; vertical-align: top; text-align: left; }
th { background: #e8e8e8; }
code { font-family: Consolas, monospace; font-size: 8.4pt; background: #f2f2f2; padding: 0 2px; }
pre { background: #f4f4f4; border: 1px solid #ccc; padding: 5pt; font-size: 7.8pt; white-space: pre-wrap; word-break: break-all; page-break-inside: avoid; }
pre code { background: none; padding: 0; }
figure { margin: 6pt 0; text-align: center; page-break-inside: avoid; }
img { max-width: 100%; max-height: 105mm; }
p { margin: 4pt 0 6pt; }
p > em:only-child { display:block; font-size: 8.6pt; color: #444; }
ul, ol { margin: 3pt 0 6pt; padding-left: 18pt; }
li { margin: 1pt 0; }
.pb { page-break-before: always; }
hr { border: 0; border-top: 1px solid #bbb; margin: 10pt 0; }
h2 { page-break-before: auto; }
a { color: #1f5f3a; }
img[src$=".svg"] { max-height: 200mm; }
"""
# Relative <base> (source folder as seen from the output folder): no absolute personal path in the
# kept HTML, and images still resolve when Edge prints it.
rel = os.path.relpath(base, os.path.dirname(os.path.abspath(dst)).replace("\\", "/")).replace("\\", "/")
doc = "<!DOCTYPE html><html><head><meta charset='utf-8'><base href='%s/'><title>%s</title><style>%s</style></head><body>%s</body></html>" % (
    rel.replace(" ", "%20"), html.escape(title), css, "\n".join(out))
open(dst, "w", encoding="utf-8").write(doc)
print("wrote", dst)
