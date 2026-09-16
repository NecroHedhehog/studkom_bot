#!/usr/bin/env python3
"""
Проверка контента перед заливкой: битые ссылки на разделы, разметка, пустые разделы, TODO.

Использование:
    python tools/check_content.py          # ошибки, TODO и предупреждения
    python tools/check_content.py --todo   # только список того, что надо дописать
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from core.config import CONTENT_DIR
from core.content import Content


def main():
    content = Content.load(CONTENT_DIR)
    report = content.validate()
    sections = [('TODO', report.todos)] if '--todo' in sys.argv else [
        ('ОШИБКИ', report.errors), ('TODO', report.todos), ('ПРЕДУПРЕЖДЕНИЯ', report.warnings)]
    print(f"Разделов: {len(content.nodes)}")
    for name, items in sections:
        print(f"\n{name}: {len(items)}")
        for item in items:
            print(f"  • {item}")
    sys.exit(1 if report.errors else 0)


if __name__ == '__main__':
    main()
