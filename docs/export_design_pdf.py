"""
Export docs/DESIGN.md to PDF (requires WeasyPrint + GTK/Pango).
Usage: python docs/export_design_pdf.py [output.pdf]
"""

import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
OUTPUT = Path(sys.argv[1]) if len(sys.argv) > 1 else BASE / 'docs' / 'DESIGN.pdf'

md = (BASE / 'docs' / 'DESIGN.md').read_text(encoding='utf-8')

# Minimal markdown -> HTML (enough for DESIGN.md)
import html
import re

def convert(text: str) -> str:
    lines = text.splitlines()
    out = []
    in_code = False
    in_table = False
    for line in lines:
        if line.startswith('```'):
            if in_code:
                out.append('</pre>')
                in_code = False
            else:
                out.append('<pre>')
                in_code = True
            continue
        if in_code:
            out.append(html.escape(line))
            continue
        if line.startswith('### '):
            out.append(f'<h3>{html.escape(line[4:])}</h3>')
            continue
        if line.startswith('## '):
            out.append(f'<h2>{html.escape(line[3:])}</h2>')
            continue
        if line.startswith('# '):
            out.append(f'<h1>{html.escape(line[2:])}</h1>')
            continue
        if line.strip().startswith('|') and line.strip().endswith('|'):
            cells = [c.strip() for c in line.strip().strip('|').split('|')]
            if all(re.match(r'^:?-{2,}:?$', c) for c in cells):
                continue  # separator row
            tag = 'th' if not in_table else 'td'
            if not in_table:
                out.append('<table>')
                in_table = True
            out.append('<tr>' + ''.join(f'<{tag}>{html.escape(c)}</{tag}>' for c in cells) + '</tr>')
            continue
        if in_table:
            out.append('</table>')
            in_table = False
        if line.startswith('- '):
            out.append(f'<li>{html.escape(line[2:])}</li>')
            continue
        if not line.strip():
            out.append('')
            continue
        # bold inline
        line = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', line)
        line = re.sub(r'`([^`]+)`', r'<code>\1</code>', line)
        out.append(f'<p>{html.escape(line)}</p>')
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
</style></head><body>{body}</body></html>"""

from weasyprint import HTML
HTML(string=html_doc, base_url=str(BASE)).write_pdf(str(OUTPUT))
print(f'Wrote {OUTPUT}')
