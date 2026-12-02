"""rules/1.12: 'R의 X 셰프' / 'R의 A·B 셰프' (registered restaurant R) is each chef's current affiliation, also in event,
opening and collab sentences. Sentences here are invented (NOT from any held-out set); the error category (affiliations
dropped whenever the sentence also carries an event/opening cue, and all but one name of a list) was read from held-out v8
error categories only, and the rule is verified on the fresh held-out v9."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'daemon'))
from kg_collect import EXTRACTOR_VERSION  # noqa: E402
from kg_collect.extract import extract_text  # noqa: E402
from kg_collect.gold import build_gold_db  # noqa: E402
from kg_collect.targets import Gazetteer  # noqa: E402

GOLD = {'targets': [{'kind': 'restaurant', 'name_ko': '노을'}, {'kind': 'restaurant', 'name_ko': '라온담'},
                    {'kind': 'chef', 'name_ko': '김하늘', 'restaurants': []}, {'kind': 'chef', 'name_ko': '박서준', 'restaurants': []}]}


def emp(text):
    recs = extract_text(text, gaz=Gazetteer(build_gold_db(GOLD)), host='news.example')
    return {(r['chef_text'], r['restaurant_text']) for r in recs if r['label'] == 'employment_claim'}


def test_version():
    assert EXTRACTOR_VERSION == 'rules/1.12'


@pytest.mark.parametrize('text,pairs', [
    ('이번 디너에는 노을의 김하늘 셰프와 라온담의 박서준 셰프가 참여한다.', {('김하늘', '노을'), ('박서준', '라온담')}),
    ('주류 브랜드가 노을의 김하늘 셰프와 협업해 스페셜 디너를 선보인다.', {('김하늘', '노을')}),
    ('행사에는 라온담의 박서준·이도윤 셰프가 참여한다.', {('박서준', '라온담'), ('이도윤', '라온담')}),
    ('레스토랑 ‘노을’의 김하늘 셰프가 부산에 두 번째 매장을 오픈했다.', {('김하늘', '노을')}),
    ('노을의 김하늘 오너 셰프와 함께 선보이는 코스다.', {('김하늘', '노을')}),
])
def test_possessive_affiliation_is_employment_in_any_sentence(text, pairs):
    assert pairs <= emp(text)


@pytest.mark.parametrize('text', [
    '전 노을의 김하늘 셰프가 새 식당을 열었다.',              # former affiliation
    '노을의 김하늘 셰프 출신 요리사들이 모였다.',
    '노을의 신메뉴를 김하늘 셰프가 소개했다.',                  # 의 does not own the chef
])
def test_non_affiliation_readings_add_nothing(text):
    assert not {p for p in emp(text) if p[1] == '노을'}


def test_product_line_list_is_not_a_staff_list():
    assert ('박서준', '노을') not in emp('노을의 김하늘·박서준 셰프 컬렉션을 출시했다.')
