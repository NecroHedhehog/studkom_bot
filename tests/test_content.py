"""
Проверки контента и логики навигации — без Telegram.

Логика проверяется на content.example/ (есть в репозитории). Если рядом лежит
настоящий content/, на нём дополнительно прогоняются проверки валидности.
"""

import pytest

from core.config import CONTENT_DIR, PROJECT_ROOT
from core.content import DORMS, MAX_MESSAGE, ROOT, Content

EXAMPLE_DIR = PROJECT_ROOT / 'content.example'


@pytest.fixture(scope='module')
def content():
    return Content.load(EXAMPLE_DIR)


@pytest.mark.skipif(not any(CONTENT_DIR.glob('*.yaml')), reason='нет настоящего content/')
def test_real_content_is_valid():
    real = Content.load(CONTENT_DIR)
    assert real.validate().errors == []
    for key in real.nodes:
        for chunk in Content.split_message(real.render_text(key)):
            assert len(chunk) <= MAX_MESSAGE, key


def test_content_has_no_errors(content):
    report = content.validate()
    assert report.errors == []


def test_every_dorm_menu_has_visible_sections(content):
    for dorm in DORMS:
        labels = [n.id for n in content.visible_children(dorm)]
        assert f'grafik_{dorm}' in labels
        assert 'guest' in labels


def test_back_from_shared_section_returns_to_users_dorm(content):
    # «Гости» висят под всеми тремя общагами
    assert content.back_target('guest', 'dsk') == 'dsk'
    assert content.back_target('guest', 'dsya') == 'dsya'
    assert content.back_target('gosti', 'dsk') == 'guest'
    assert content.back_target('dsv', 'dsv') == ROOT
    assert content.back_target(ROOT, 'dsv') is None


def test_dorm_specific_section_belongs_to_one_dorm(content):
    assert content.dorms_of('stirka_dsv') == {'dsv'}
    assert content.dorms_of('internet') == set(DORMS)


def test_button_label_drops_dorm_name(content):
    assert content.button_label('kassa_dsv') == '💸 Касса'
    assert content.button_label('dsv') == '🏢 ДСВ'


def test_empty_sections_hidden(content):
    assert not content.is_visible('pyl_dsya')
    assert 'pyl_dsya' not in [n.id for n in content.visible_children('infra_dsya')]


def test_all_messages_fit_after_split(content):
    for key in content.nodes:
        for chunk in Content.split_message(content.render_text(key)):
            assert len(chunk) <= MAX_MESSAGE, key


def test_split_keeps_all_text():
    text = '\n\n'.join(f'абзац {i} ' + 'x' * 900 for i in range(10))
    chunks = Content.split_message(text)
    assert len(chunks) > 1
    assert '\n\n'.join(chunks) == text


def test_search_finds_laundry_in_users_dorm(content):
    ids = [n.id for n in content.search('прачечную', 'dsk')]
    assert ids and all(content.dorms_of(i) == {'dsk'} or len(content.dorms_of(i)) > 1 for i in ids)
    assert any(i.endswith('_dsk') for i in ids)


def test_search_shared_sections(content):
    ids = [n.id for n in content.search('гостей', 'dsv')]
    assert 'gosti' in ids or 'guest' in ids


def test_search_matches_word_start(content):
    # «душ» не должен находить «дедушек» в разделах про гостей
    assert 'guest' not in [n.id for n in content.search('душ', 'dsv')]


def test_search_nonsense(content):
    assert content.search('абырвалг', 'dsv') == []
    assert content.search('?!', None) == []


def test_validate_catches_broken_markup_and_links(tmp_path):
    (tmp_path / 'a.yaml').write_text(
        'start:\n  title: Старт\n  text: <b>жирный\n  children: [dsv, missing]\n'
        'dsv: {title: ДСВ, text: "до 5 < 7"}\ndsk: {title: ДСК}\ndsya: {title: ДСЯ}\n',
        encoding='utf-8')
    report = Content.load(tmp_path).validate()
    assert any('missing' in e for e in report.errors)
    assert any('не закрыт' in e for e in report.errors)
    assert any('«<»' in e for e in report.errors)
