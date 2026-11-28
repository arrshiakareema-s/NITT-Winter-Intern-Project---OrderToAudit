"""
Export docs/DESIGN.md to PDF (requires WeasyPrint + GTK/Pango).
Usage: python docs/export_design_pdf.py [output.pdf]
"""

import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
OUTPUT = Path(sys.argv[1]) if len(sys.argv) > 1 else BASE / 'docs' / 'DESIGN.pdf'

md = (BASE / 'docs' / 'DESIGN.md').read_text(encoding='utf-8')

# Minimal markdown -> HTML (enough for DESIGN.md): headings, paragraphs and
# list items spanning several source lines, tables, code blocks, inline
# **bold** and `code`. A ```mermaid block is replaced by the pre-rendered
# docs/er-diagram.png (regenerate with: mmdc -i er.mmd -o docs/er-diagram.png -s 2).
import html
import re


def inline(text: str) -> str:
    text = html.escape(text)
    text = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', text)
    text = re.sub(r'`([^`]+)`', r'<code>\1</code>', text)
    return text


def convert(text: str) -> str:
    out, para, item = [], [], []
    in_code = code_lang = None
    in_table = in_list = False

    def flush():
        nonlocal in_list
        if para:
            out.append(f"<p>{inline(' '.join(para))}</p>")
            para.clear()
        if item:
            out.append(f"<li>{inline(' '.join(item))}</li>")
            item.clear()

    def close_list():
        nonlocal in_list
        if in_list:
            out.append('</ul>')
            in_list = False

    for line in text.splitlines():
        if line.startswith('```'):
            if in_code:
                if code_lang != 'mermaid':
                    out.append('</pre>')
                in_code = code_lang = None
            else:
                flush(); close_list()
                in_code, code_lang = True, line[3:].strip()
                if code_lang == 'mermaid':
                    out.append('<img class="er" src="docs/er-diagram.png" alt="ER diagram">')
                else:
                    out.append('<pre>')
            continue
        if in_code:
            if code_lang != 'mermaid':
                out.append(html.escape(line))
            continue
        stripped = line.strip()
        if stripped.startswith('|') and stripped.endswith('|'):
            flush(); close_list()
            cells = [c.strip() for c in stripped.strip('|').split('|')]
            if all(re.match(r'^:?-{2,}:?$', c) for c in cells):
                continue
            tag = 'td' if in_table else 'th'
            if not in_table:
                out.append('<table>')
                in_table = True
            out.append('<tr>' + ''.join(f'<{tag}>{inline(c)}</{tag}>' for c in cells) + '</tr>')
            continue
        if in_table:
            out.append('</table>')
            in_table = False
        heading = re.match(r'^(#{1,3}) (.*)', line)
        if heading:
            flush(); close_list()
            n = len(heading.group(1))
            out.append(f'<h{n}>{inline(heading.group(2))}</h{n}>')
        elif line.startswith('- '):
            flush()
            if not in_list:
                out.append('<ul>')
                in_list = True
            item.append(line[2:])
        elif not stripped:
            flush(); close_list()
        elif item:
            item.append(stripped)          # continuation of a list item
        else:
            para.append(stripped)
    flush(); close_list()
    if in_table:
        out.append('</table>')
    return '\n'.join(out)

body = convert(md)

html_doc = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8">
<style>
@page {{ size: A4; margin: 1.4cm; }}
body {{ font-family: sans-serif; font-size: 9px; line-height: 1.35; color: #222; }}
h1 {{ font-size: 15px; border-bottom: 2px solid #2563eb; padding-bottom: 2px; margin: 0 0 6px; }}
h2 {{ font-size: 11.5px; color: #2563eb; margin: 10px 0 4px; }}
h3 {{ font-size: 10px; margin-top: 8px; }}
p {{ margin: 3px 0; }}
table {{ border-collapse: collapse; width: 100%; margin: 5px 0; }}
th, td {{ border: 1px solid #999; padding: 2px 5px; text-align: left; }}
th {{ background: #eef2ff; }}
code {{ background: #f1f5f9; padding: 0 2px; border-radius: 3px; }}
pre {{ background: #f8fafc; border: 1px solid #e2e8f0; padding: 5px; border-radius: 5px;
      overflow-x: auto; font-size: 8px; line-height: 1.25; margin: 4px 0; }}
li {{ margin: 1px 0; }}
ul {{ margin: 2px 0; padding-left: 14px; }}
img.er {{ width: 100%; margin: 2px 0 4px; }}
</style></head><body>{body}</body></html>"""

from weasyprint import HTML
HTML(string=html_doc, base_url=str(BASE)).write_pdf(str(OUTPUT))
print(f'Wrote {OUTPUT}')
