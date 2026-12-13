"""Update local Markdown image URLs after a successful image conversion."""
import datetime
import pathlib
import re
import sys
import urllib.parse

old, new = (pathlib.Path(value).resolve() for value in sys.argv[1:3])

# Inline links/images, reference definitions, HTML/JSX src, and Obsidian embeds.
patterns = [
    re.compile(r'!?\[[^\]\n]*\]\(\s*(?P<url><[^>\n]+>|(?:\\.|[^\s)])+)'),
    re.compile(r'^\s{0,3}\[[^\]\n]+\]:\s*(?P<url><[^>\n]+>|\S+)', re.MULTILINE),
    re.compile(r'\bsrc\s*=\s*["\'](?P<url>[^"\'\n]+)["\']'),
    re.compile(r'!\[\[(?P<url>[^\]|\n]+)(?:\|[^\]\n]*)?\]\]'),
]

for document in sorted(pathlib.Path.cwd().rglob('*')):
    if document.is_symlink() or document.suffix.lower() not in {'.md', '.mdx'}:
        continue
    if any(part in {'.git', 'node_modules', '.obsidian'} for part in document.parts):
        continue
    original = document.read_text(encoding='utf-8')
    edits = {}
    for pattern in patterns:
        for match in pattern.finditer(original):
            raw = match['url']
            angled = raw.startswith('<') and raw.endswith('>')
            value = raw[1:-1] if angled else raw
            value = re.sub(r'\\([ ()])', r'\1', value)
            parsed = urllib.parse.urlsplit(value)
            if parsed.scheme or parsed.netloc or parsed.path.startswith('/'):
                continue
            local = urllib.parse.unquote(parsed.path)
            if (document.parent / local).resolve() != old:
                continue
            # Only the suffix changes; retain path spelling, query, and fragment.
            end = len(value)
            for delimiter in ('?', '#'):
                position = value.find(delimiter)
                if position >= 0:
                    end = min(end, position)
            path = value[:end]
            path = path[:path.rfind('.')] + new.suffix
            replacement = path + value[end:]
            if angled:
                replacement = '<' + replacement + '>'
            elif r'\ ' in raw:
                replacement = replacement.replace(' ', r'\ ')
            edits[match.span('url')] = replacement
    if not edits:
        continue
    updated = original
    for (start, end), replacement in sorted(edits.items(), reverse=True):
        updated = updated[:start] + replacement + updated[end:]
    stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    backup = document.with_name(document.name + '.bak-' + stamp)
    backup.write_bytes(document.read_bytes())
    document.write_text(updated, encoding='utf-8')
    print(f'更新圖片連結：{document}（備份：{backup.name}）')
