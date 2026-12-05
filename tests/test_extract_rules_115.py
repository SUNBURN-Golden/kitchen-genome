"""rules/1.15: (a) '손잡은/손잡아/손을 잡았다' as collab cues, (b) '오픈한 <venue>' as an opening verb form, (c) venue-type noun + quoted
unregistered venue + '의' + name + title ('레스토랑 ‘R’의 X 오너 셰프') as a stated affiliation. Sentences are INVENTED (never copied from
a held-out set); the patterns were read only from the design half of the 2026-12-04 crawl and the rules are verified on held-out v12."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'daemon'))
from kg_collect import EXTRACTOR_VERSION  # noqa: E402
from kg_collect.extract import extract_text  # noqa: E402
from kg_collect.gold import build_gold_db  # noqa: E402
from kg_collect.targets import Gazetteer  # noqa: E402

GOLD = {'targets': [{'kind': 'restaurant', 'name_ko': '노을'}, {'kind': 'chef', 'name_ko': '김하늘', 'restaurants': []}]}


def recs(text):
    return {(r['label'], r['chef_text'], r['restaurant_text']) for r in extract_text(text, gaz=Gazetteer(build_gold_db(GOLD)), host='news.example')}


def test_version():
    assert EXTRACTOR_VERSION == 'rules/1.15'


@pytest.mark.parametrize('text', [
    '박서준 셰프와 손잡은 식품사가 새 소스를 내놨다.',
    '식품사는 박서준 셰프와 손을 잡았다.',
    '식품사가 박서준 셰프와 손잡아 만든 소스다.',
])
def test_handshake_forms_are_collab(text):
    assert ('collab', '박서준', None) in recs(text)


def test_opened_relative_form():
    assert ('opening', '김하늘', '노을') in recs('노을은 김하늘 셰프가 2019년 오픈한 한식당이다.')
    assert not recs('오픈한 지 1년 된 가게다.')


@pytest.mark.parametrize('text,chef,venue', [
    ("서울 신사동 레스토랑 '봄길'의 박서준 오너 셰프가 인터뷰에 응했다.", '박서준', '봄길'),
    ('한식 다이닝 레스토랑 ‘들녘’의 고민준 셰프가 신메뉴를 공개했다.', '고민준', '들녘'),
])
def test_quoted_unregistered_venue_name_title(text, chef, venue):
    assert ('employment_claim', chef, venue) in recs(text)


@pytest.mark.parametrize('text', [
    "레스토랑 '봄길'의 박서준 셰프 출신 요리사가 말했다.",
    "레스토랑 '봄길'의 박서준 셰프였던 고민준이 말했다.",
    "전 레스토랑 '봄길'의 박서준 셰프가 말했다.",
    '대학의 박서준 셰프가 말했다.',
])
def test_quoted_venue_past_or_unquoted_not_affiliation(text):
    assert not any(r[0] == 'employment_claim' for r in recs(text))
