"""
Контент бота: дерево разделов из content/*.yaml.

Каждый раздел — это id (он же команда /id), кнопка title, текст text
в HTML-разметке Telegram и список подразделов children. Поле todo —
заметка для редакторов, пользователю не показывается.

Корень — раздел start, под ним общежития dsv / dsk / dsya. Общие разделы
(гости, интернет, документы) подвешены сразу к нескольким общежитиям,
поэтому «Назад» выбирает родителя из общежития пользователя.
"""

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path

import yaml

ROOT = 'start'
DORMS = {'dsv': 'ДСВ', 'dsk': 'ДСК', 'dsya': 'ДСЯ'}
# команды самого бота, на них можно ссылаться из текстов
BOT_COMMANDS = {'start', 'menu', 'help', 'feedback'}

MAX_MESSAGE = 4000          # у Telegram 4096, оставляем запас
ALLOWED_TAGS = {'b', 'strong', 'i', 'em', 'u', 'ins', 's', 'strike', 'del',
                'a', 'code', 'pre', 'blockquote', 'tg-spoiler', 'span'}
STRAY_LT_RE = re.compile(r'<(?!/?(?:' + '|'.join(sorted(ALLOWED_TAGS, key=len, reverse=True)) + r')\b)')
NODE_ID_RE =re.compile(r'^[a-z][a-z0-9_]*$')
TEXT_COMMAND_RE = re.compile(r'(?<![\w/.:<])/([a-z][a-z0-9_]*)\b')
DORM_SUFFIX_RE = re.compile(r'\s+(?:в\s+)?(?:ДСВ|ДСК|ДСЯ)$')


@dataclass
class Node:
    id: str
    title: str
    text: str = ''
    children: list[str] = field(default_factory=list)
    todo: str = ''
    file: str = ''


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    todos: list[str] = field(default_factory=list)


class _TagChecker(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack: list[str] = []
        self.problems: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag not in ALLOWED_TAGS:
            self.problems.append(f'тег <{tag}> Telegram не поддерживает')
        self.stack.append(tag)

    def handle_endtag(self, tag):
        if not self.stack or self.stack[-1] != tag:
            self.problems.append(f'лишний или перепутанный </{tag}>')
        else:
            self.stack.pop()


def _normalize(text: str) -> str:
    text = re.sub(r'<[^>]+>', ' ', text).lower().replace('ё', 'е')
    return re.sub(r'\s+', ' ', text)


def _stem(word: str) -> str:
    # грубо отрезаем окончание: «прачечную» и «прачечная» -> «прачечн»
    return word if len(word) <= 4 else word[:max(4, len(word) - 2)]


class Content:
    def __init__(self, nodes: dict[str, Node]):
        self.nodes = nodes
        self.parents: dict[str, list[str]] = {k: [] for k in nodes}
        for node in nodes.values():
            for child in node.children:
                if child in self.parents and node.id not in self.parents[child]:
                    self.parents[child].append(node.id)
        self._dorms_of = self._collect_dorms()
        self._visible: dict[str, bool] = {}
        self._search_index = {k: (_normalize(n.title), _normalize(n.text)) for k, n in nodes.items()}

    # --- загрузка ---

    @classmethod
    def load(cls, directory: Path) -> 'Content':
        nodes: dict[str, Node] = {}
        for path in sorted(directory.glob('*.yaml')):
            with open(path, encoding='utf-8') as f:
                data = yaml.safe_load(f) or {}
            for key, raw in data.items():
                key = str(key)
                if key in nodes:
                    raise ValueError(f'{path.name}: раздел {key} уже есть в {nodes[key].file}')
                raw = raw or {}
                nodes[key] = Node(
                    id=key,
                    title=str(raw.get('title') or key),
                    text=str(raw.get('text') or '').strip(),
                    children=[str(c) for c in raw.get('children') or []],
                    todo=str(raw.get('todo') or ''),
                    file=path.name,
                )
        return cls(nodes)

    # --- структура ---

    def _collect_dorms(self) -> dict[str, set[str]]:
        result: dict[str, set[str]] = {k: set() for k in self.nodes}
        for dorm in DORMS:
            stack = [dorm]
            while stack:
                key = stack.pop()
                if key not in self.nodes or dorm in result[key]:
                    continue
                result[key].add(dorm)
                stack.extend(self.nodes[key].children)
        return result

    def dorms_of(self, key: str) -> set[str]:
        return self._dorms_of.get(key, set())

    def is_visible(self, key: str, _path: tuple = ()) -> bool:
        """Раздел без текста и без видимых подразделов в меню не показываем."""
        if key in self._visible:
            return self._visible[key]
        node = self.nodes.get(key)
        if node is None or key in _path:
            return False
        visible = bool(node.text) or any(self.is_visible(c, _path + (key,)) for c in node.children)
        self._visible[key] = visible
        return visible

    def visible_children(self, key: str) -> list[Node]:
        return [self.nodes[c] for c in self.nodes[key].children if self.is_visible(c)]

    def back_target(self, key: str, dorm: str | None) -> str | None:
        if key == ROOT:
            return None
        parents = self.parents.get(key) or []
        if not parents:
            return dorm if dorm and key != dorm else ROOT
        for p in parents:
            if p == dorm or (dorm and dorm in self.dorms_of(p)):
                return p
        return parents[0]

    def button_label(self, key: str) -> str:
        """В меню общежития его название в кнопке лишнее: «Касса ДСВ» -> «Касса»."""
        title = self.nodes[key].title
        if key in DORMS or key == ROOT:
            return title
        return DORM_SUFFIX_RE.sub('', title)

    # --- сообщения ---

    def render_text(self, key: str) -> str:
        node = self.nodes[key]
        if key in DORMS or key == ROOT:
            body = node.text
        else:
            body = f'<b>{node.title}</b>'
            if node.text:
                body += '\n\n' + node.text
            elif not self.visible_children(key):
                body += '\n\nРаздел пока заполняется 🙏'
        return body

    @staticmethod
    def split_message(text: str, limit: int = MAX_MESSAGE) -> list[str]:
        """Режем по абзацам, чтобы не разорвать HTML-тег посередине."""
        if len(text) <= limit:
            return [text]
        chunks, current = [], ''
        for para in text.split('\n\n'):
            pieces = [para] if len(para) <= limit else para.split('\n')
            for piece in pieces:
                sep = '\n\n' if piece is para else '\n'
                if current and len(current) + len(sep) + len(piece) > limit:
                    chunks.append(current)
                    current = piece
                else:
                    current = f'{current}{sep}{piece}' if current else piece
        if current:
            chunks.append(current)
        return chunks

    # --- поиск ---

    def search(self, query: str, dorm: str | None, limit: int = 8) -> list[Node]:
        words = [_stem(w) for w in re.findall(r'\w+', _normalize(query)) if len(w) >= 3]
        if not words:
            return []
        scored = []
        for key, (title, text) in self._search_index.items():
            if key == ROOT or key in DORMS or not self.is_visible(key):
                continue
            dorms = self.dorms_of(key)
            if dorm and dorms and dorm not in dorms:
                continue
            score = 0
            for w in words:
                # с начала слова: иначе «душ» находит «дедушек»
                if re.search(r'(?<!\w)' + re.escape(w), title):
                    score += 3
                elif re.search(r'(?<!\w)' + re.escape(w), text):
                    score += 1
                else:
                    score = 0
                    break
            if score:
                # подробные разделы с текстом выше пустых меню
                scored.append((score, bool(self.nodes[key].text), key))
        scored.sort(key=lambda s: (-s[0], not s[1]))
        return [self.nodes[k] for _, _, k in scored[:limit]]

    # --- проверка ---

    def validate(self) -> Report:
        report = Report()
        for required in [ROOT, *DORMS]:
            if required not in self.nodes:
                report.errors.append(f'нет обязательного раздела {required}')

        reachable, stack = set(), [ROOT]
        while stack:
            key = stack.pop()
            if key in reachable or key not in self.nodes:
                continue
            reachable.add(key)
            stack.extend(self.nodes[key].children)

        for key, node in self.nodes.items():
            where = f'{node.file}: {key}'
            if not NODE_ID_RE.match(key):
                report.errors.append(f'{where}: id должен быть латиницей, цифрами и _, иначе не станет командой')
            for child in node.children:
                if child not in self.nodes:
                    report.errors.append(f'{where}: подраздел {child} не найден')
            checker = _TagChecker()
            checker.feed(f'<b>{node.title}</b>\n{node.text}')
            checker.close()
            if checker.stack:
                checker.problems.append(f'не закрыт <{checker.stack[-1]}>')
            if STRAY_LT_RE.search(node.text):
                checker.problems.append('символ «<» вне тега — Telegram отклонит сообщение, пишите &lt;')
            for problem in checker.problems:
                report.errors.append(f'{where}: разметка — {problem}')
            for ref in TEXT_COMMAND_RE.findall(re.sub(r'https?://\S+', '', node.text)):
                if ref not in self.nodes and ref not in BOT_COMMANDS:
                    report.warnings.append(f'{where}: в тексте команда /{ref}, такого раздела нет')
            if key not in reachable:
                report.warnings.append(f'{where}: не достижим из меню (только по команде /{key})')
            if not self.is_visible(key):
                report.warnings.append(f'{where}: пустой, в меню скрыт')
            if len(self.button_label(key)) > 45:
                report.warnings.append(f'{where}: длинная кнопка ({len(self.button_label(key))} симв.)')
            if node.todo:
                report.todos.append(f'{where}: {node.todo}')
        return report
