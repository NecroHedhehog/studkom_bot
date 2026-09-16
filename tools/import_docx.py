#!/usr/bin/env python3
"""
Черновой импорт контента из docx студкома в YAML.

Использование:
    python tools/import_docx.py ../BOOOOT.docx content/_import

Документ устроен так: строка «🧺Прачечная ДСВ \\prach_dsv» — заголовок раздела.
Сначала раздел перечисляется в меню родителя (заголовки подряд, без текста),
потом тот же заголовок встречается ещё раз, и под ним идёт текст.

Результат — черновик по файлу на каждую общагу и на общие разделы;
его надо просмотреть глазами и перенести в content/.
"""

import html
import re
import sys
import zipfile
from pathlib import Path

import yaml

HEADER_RE = re.compile(r'^(?P<title>.{0,80}?)\s*\\(?P<id>[a-z][a-z0-9_]*)\s*$')
HEADER_PREFIX_RE = re.compile(r'^\\(?P<id>[a-z][a-z0-9_]*)\s*[–—-]\s*(?P<title>.+)$')
CMD_REF_RE = re.compile(r'\\([a-z][a-z0-9_]*)')
# ссылки, которые не стоит переносить: поисковая выдача и редиректы ВК
JUNK_LINKS = ('google.com/search', 'vk.com/away.php')
# разделы первого уровня -> файл
REGIONS = {'dsv': 'dsv', 'dsk': 'dsk', 'dsya': 'dsya',
           'guest': 'common', 'docs': 'common', 'internet': 'common', 'life': 'common'}


def read_paragraphs(docx_path: Path) -> list[tuple[str, str]]:
    """Абзацы документа: (стиль, текст в HTML Telegram)."""
    z = zipfile.ZipFile(docx_path)
    xml = z.read('word/document.xml').decode('utf-8')
    rels_xml = z.read('word/_rels/document.xml.rels').decode('utf-8')
    rels = {}
    for rel in re.findall(r'<Relationship [^>]*/>', rels_xml):
        rid = re.search(r'Id="([^"]+)"', rel).group(1)
        target = re.search(r'Target="([^"]+)"', rel).group(1)
        rels[rid] = html.unescape(target)

    result = []
    for p in re.findall(r'<w:p[ >].*?</w:p>', xml, flags=re.S):
        style = re.search(r'<w:pStyle w:val="([^"]+)"', p)
        parts = []
        # куски абзаца по порядку: гиперссылки и обычные прогоны
        for m in re.finditer(r'<w:hyperlink [^>]*r:id="(rId\d+)"[^>]*>(.*?)</w:hyperlink>|<w:r[ >].*?</w:r>', p, flags=re.S):
            if m.group(1):
                text = html.unescape(''.join(re.findall(r'<w:t[^>]*>([^<]*)</w:t>', m.group(2))))
                href = rels.get(m.group(1), '')
                if not text.strip():
                    continue
                if href.startswith('http') and text.strip().rstrip('/') != href.rstrip('/') \
                        and not any(j in href for j in JUNK_LINKS):
                    parts.append(f'<a href="{html.escape(href)}">{html.escape(text, quote=False)}</a>')
                else:
                    parts.append(html.escape(text, quote=False))
            else:
                # внутри прогона переносы <w:br/> стоят между кусками текста
                for t in re.finditer(r'<w:t[^>]*>([^<]*)</w:t>|<w:br\b', m.group(0)):
                    parts.append(html.escape(html.unescape(t.group(1)), quote=False) if t.group(1) is not None else '\n')
        line = '\n'.join(s.strip() for s in ''.join(parts).strip().split('\n'))
        # «АДРЕС И ИНДЕКС» -> жирный подзаголовок
        if len(line) > 3 and line.isupper() and '\\' not in line:
            line = f'<b>{line.capitalize()}</b>'
        if line:
            result.append((style.group(1) if style else '', line))
    return result


def parse_header(line: str) -> tuple[str, str] | None:
    # «👉Подробнее … по команде \stirka_dsv» — это текст со ссылкой, а не заголовок
    if '<a ' in line or line.startswith('👉') or 'команд' in line or 'по тегу' in line:
        return None
    m = HEADER_RE.match(line) or HEADER_PREFIX_RE.match(line)
    if not m:
        return None
    return m.group('id'), m.group('title').strip(' –—-')


def join_lines(lines: list[str]) -> str:
    """Короткие строки подряд (контакты, адреса) — через перенос, абзацы — через пустую строку."""
    text = ''
    for prev, line in zip([None] + lines, lines):
        if prev is None:
            text = line
        elif len(prev) < 70 and len(line) < 70 and not line.startswith(('<b>', '🔸')):
            text += '\n' + line
        else:
            text += '\n\n' + line
    return text


def build_nodes(paragraphs: list[tuple[str, str]]) -> dict[str, dict]:
    """
    Разделы по файлам: {'dsv': {id: node}, 'dsk': {...}, 'dsya': {...}, 'common': {...}}.

    В docx одна и та же команда местами означает разное в разных общагах
    (например, \\ur_sk в ДСВ и ДСК). Если тексты расходятся, раздел из следующей
    общаги получает её суффикс — это печатается в отчёт, дальше правится руками.
    """
    segments = []
    region = 'root'
    for style, line in paragraphs:
        header = parse_header(line)
        if style == 'Heading1':
            region = REGIONS.get(header[0], 'notes') if header else 'notes'
        if header:
            segments.append({'id': header[0], 'title': header[1], 'body': [],
                             'heading': style.startswith('Heading'), 'region': region})
        elif segments:
            segments[-1]['body'].append(line)
    segments = [s for s in segments if s['region'] not in ('root', 'notes')]

    # где у раздела есть текст: id -> [[регион, текст, заголовок], ...]
    bodies: dict[str, list] = {}
    for seg in segments:
        if not (seg['body'] or seg['heading']):
            continue
        text = join_lines(seg['body'])
        found = bodies.setdefault(seg['id'], [])
        same = [b for b in found if b[0] == seg['region']]
        if not same:
            found.append([seg['region'], text, seg['title']])
        elif text and same[0][1] != text:
            same[0][1] = (same[0][1] + '\n\n' + text).strip()
            print(f"[import] {seg['id']}: второй текст в {seg['region']}, склеил", file=sys.stderr)

    # первый регион с текстом забирает id, расходящиеся копии получают суффикс
    key_for: dict[tuple[str, str], str] = {}
    home: dict[str, str] = {}
    for sid, found in bodies.items():
        home[sid] = found[0][0]
        for reg, text, _ in found[1:]:
            if text and text != found[0][1]:
                key = sid if sid.endswith('_' + reg) else f'{sid}_{reg}'
                key_for[(sid, reg)] = key
                print(f"[import] {sid}: в {reg} другой текст -> {key}", file=sys.stderr)

    def resolve(sid: str, reg: str) -> str:
        return key_for.get((sid, reg), sid)

    files: dict[str, dict] = {r: {} for r in ('dsv', 'dsk', 'dsya', 'common')}
    for sid, found in bodies.items():
        for reg, text, title in found:
            key = resolve(sid, reg)
            if key == sid and reg != home[sid]:
                continue
            text = CMD_REF_RE.sub(lambda m: '/' + resolve(m.group(1), reg), text)
            files[reg][key] = {'title': title, 'text': text, 'children': []}
    # заголовки, у которых нигде нет текста, — заглушки там, где впервые упомянуты
    for seg in segments:
        if seg['id'] not in bodies and not any(seg['id'] in f for f in files.values()):
            files[seg['region']][seg['id']] = {'title': seg['title'], 'text': '', 'children': []}

    index = {k: n for f in files.values() for k, n in f.items()}
    for i, seg in enumerate(segments):
        if not (seg['body'] or seg['heading']):
            continue
        node = index[resolve(seg['id'], seg['region'])]
        # меню: пустые заголовки сразу после текста раздела
        for nxt in segments[i + 1:]:
            if nxt['body'] or nxt['heading'] or nxt['id'] == seg['id']:
                break
            child = resolve(nxt['id'], nxt['region'])
            if child not in node['children']:
                node['children'].append(child)
    return files


def _str_presenter(dumper, data):
    # многострочный текст — блоком «|», чтобы его было удобно править руками
    if '\n' in data:
        return dumper.represent_scalar('tag:yaml.org,2002:str', data, style='|')
    return dumper.represent_scalar('tag:yaml.org,2002:str', data)


yaml.SafeDumper.add_representer(str, _str_presenter)


def main():
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(1)
    files = build_nodes(read_paragraphs(Path(sys.argv[1])))
    out_dir = Path(sys.argv[2])
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, nodes in files.items():
        for node in nodes.values():
            if not node['children']:
                del node['children']
        with open(out_dir / f'{name}.yaml', 'w', encoding='utf-8') as f:
            yaml.safe_dump(nodes, f, allow_unicode=True, sort_keys=False, width=10_000)
        print(f"[import] {name}.yaml: разделов {len(nodes)}")


if __name__ == '__main__':
    main()
