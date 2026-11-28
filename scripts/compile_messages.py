"""
Compile locale/*/LC_MESSAGES/django.po to .mo without GNU gettext.

`python manage.py compilemessages` needs the gettext binaries, which the
slim Docker image does not ship; this writes the same GNU .mo format with
the standard library only. Run: python scripts/compile_messages.py
"""

import ast
import struct
import sys
from pathlib import Path


def parse_po(text: str) -> dict:
    """msgid -> msgstr for every translated entry (plus the '' header)."""
    messages = {}
    msgid = msgstr = section = None

    def flush():
        if msgid is not None and msgstr is not None and (msgstr or msgid == ''):
            messages[msgid] = msgstr

    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith('#'):
            flush()
            msgid = msgstr = section = None
        elif line.startswith('msgid '):
            flush()
            msgid, msgstr, section = ast.literal_eval(line[6:]), None, 'id'
        elif line.startswith('msgstr '):
            msgstr, section = ast.literal_eval(line[7:]), 'str'
        elif line.startswith('"') and section == 'id':
            msgid += ast.literal_eval(line)
        elif line.startswith('"') and section == 'str':
            msgstr += ast.literal_eval(line)
    flush()
    return messages


def write_mo(messages: dict, path: Path):
    keys = sorted(messages)
    ids = b''.join(k.encode() + b'\0' for k in keys)
    strs = b''.join(messages[k].encode() + b'\0' for k in keys)
    n = len(keys)
    key_start = 7 * 4 + 16 * n
    value_start = key_start + len(ids)
    koffsets, voffsets, ko, vo = [], [], 0, 0
    for k in keys:
        kb, vb = k.encode(), messages[k].encode()
        koffsets += [len(kb), key_start + ko]
        voffsets += [len(vb), value_start + vo]
        ko += len(kb) + 1
        vo += len(vb) + 1
    header = struct.pack('Iiiiiii', 0x950412de, 0, n, 7 * 4, 7 * 4 + n * 8, 0, 0)
    path.write_bytes(header + struct.pack(f'{len(koffsets)}i', *koffsets)
                     + struct.pack(f'{len(voffsets)}i', *voffsets) + ids + strs)


def main(root: Path):
    for po in root.glob('locale/*/LC_MESSAGES/*.po'):
        messages = parse_po(po.read_text(encoding='utf-8'))
        write_mo(messages, po.with_suffix('.mo'))
        print(f'{po} -> {po.with_suffix(".mo").name} ({len(messages) - 1} messages)')


if __name__ == '__main__':
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent)
