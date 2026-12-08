"""rules/1.13: a Korean sentence ending '다.' glued to the next sentence with no space ('밝혔다.김 셰프는') is a sentence boundary.
Fetched page text often loses the space between <p>/<br> blocks (40 of 152 design-half documents of the 2026-12-02 crawl, 6 hosts),
and the glued sentence then inherits the previous sentence's collab/event/model cues. Sentences here are invented (NOT from any
held-out set); the pattern was read only from the design half of the 2026-12-02 crawl, and the rule is verified on held-out v10."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'daemon'))
from kg_collect import EXTRACTOR_VERSION  # noqa: E402
from kg_collect.extract import extract_text, sentences  # noqa: E402
from kg_collect.gold import build_gold_db  # noqa: E402
from kg_collect.targets import Gazetteer  # noqa: E402

GOLD = {'targets': [{'kind': 'restaurant', 'name_ko': '노을'}, {'kind': 'restaurant', 'name_ko': '라온담'},
                    {'kind': 'chef', 'name_ko': '김하늘', 'restaurants': []}, {'kind': 'chef', 'name_ko': '박서준', 'restaurants': []}]}


def recs(text):
    return {(r['label'], r['chef_text'], r['restaurant_text']) for r in extract_text(text, gaz=Gazetteer(build_gold_db(GOLD)), host='news.example')}


def test_version():
    assert EXTRACTOR_VERSION == 'rules/1.15'


@pytest.mark.parametrize('text,n', [
    ('식품회사는 신메뉴를 출시했다고 3일 밝혔다.김 셰프는 노을을 운영한다.', 2),
    ('행사가 열렸다.“맛있다”고 말했다.', 2),
    ('행사가 열렸다.12일에는 디너가 열린다.', 2),
    ('행사가 열렸다.‘노을’은 문을 열었다.', 2),
])
def test_glued_da_period_splits(text, n):
    assert len(list(sentences(text))) == n


@pytest.mark.parametrize('text', [
    '가격은 1.5배 올랐다.',                  # decimal
    '그는 “맛있다.”라고 말했다.',             # closing quote right after the period
    'www.noeul.co.kr 에서 예약한다.',         # URL / Latin dot
    '정말 좋았다...그래서 다시 갔다.',        # ellipsis is not '다.' + Hangul
])
def test_non_boundaries_stay_whole(text):
    assert len(list(sentences(text))) == 1


def test_offsets_survive_the_glued_split():
    text = '디너를 선보인다.김하늘 셰프는 노을을 운영한다.'
    for off, s in sentences(text):
        assert text[off:off + len(s)] == s


def test_glued_affiliation_is_not_swallowed_by_the_collab_sentence():
    glued = recs('식품회사는 김하늘 셰프와 공동 개발한 간편식을 출시했다고 3일 밝혔다.김 셰프는 레스토랑 ‘노을’을 운영하고 있다.')
    spaced = recs('식품회사는 김하늘 셰프와 공동 개발한 간편식을 출시했다고 3일 밝혔다. 김 셰프는 레스토랑 ‘노을’을 운영하고 있다.')
    assert glued == spaced
    assert ('employment_claim', '김하늘', '노을') in glued
    assert ('collab', '김하늘', '노을') not in glued


def test_previous_sentence_cue_does_not_leak_into_the_next():
    got = recs('주류 브랜드는 박서준 셰프를 모델로 발탁했다.라온담의 박서준 셰프는 새 코스를 선보였다.')
    assert ('employment_claim', '박서준', '라온담') in got
