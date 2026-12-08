"""rules/1.15: (a) the chef's OWN venue is not the collaboration partner ('R의 X 셰프와 협업', '‘R’ X 오너 셰프와 갈라 디너'):
employment_claim(X, R) + chef-only collab; a host venue named on its own keeps the collab restaurant. (b) a quoted epithet in front
of a chef ('‘미슐랭 2스타’ X 셰프', '‘중식의 살아있는 전설’ X 셰프') is never read as a venue. Sentences are INVENTED (never copied
from a held-out set); the patterns were read only from the design half of the 2026-12-05..08 crawl and verified on held-out v13."""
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


def recs(text):
    return {(r['label'], r['chef_text'], r['restaurant_text']) for r in extract_text(text, gaz=Gazetteer(build_gold_db(GOLD)), host='news.example')}


def test_version():
    assert EXTRACTOR_VERSION == 'rules/1.15'


@pytest.mark.parametrize('text,chef,venue', [
    ('주류 브랜드가 노을의 김하늘 셰프와 협업해 스페셜 디너를 선보인다.', '김하늘', '노을'),
    ('리조트는 라온담의 박서준 셰프 등과 협업해 장 문화를 조명했다.', '박서준', '라온담'),
    ('호텔은 ‘노을’ 김하늘 오너 셰프와 갈라 디너를 개최한다.', '김하늘', '노을'),
    ('카페가 레스토랑 ‘봄길’의 오너 셰프 김하늘과 협업한 디저트를 출시했다.', '김하늘', '봄길'),
])
def test_own_venue_is_employment_not_partner(text, chef, venue):
    got = recs(text)
    assert ('collab', chef, None) in got and ('employment_claim', chef, venue) in got
    assert ('collab', chef, venue) not in got


@pytest.mark.parametrize('text', [
    '호텔 레스토랑 ‘노을’이 김하늘 셰프와 협업해 신메뉴를 선보인다.',
    '호텔 ‘노을’, 김하늘 셰프와 협업 코스 출시',
    '라온담에서 김하늘 셰프 초청 디너를 연다.',
])
def test_host_venue_stays_the_collab_restaurant(text):
    got = recs(text)
    assert any(r[0] == 'collab' and r[1] == '김하늘' and r[2] for r in got)


def test_guest_chef_keeps_host_venue_of_other_chef():
    got = recs('‘노을’의 김하늘 헤드 셰프와 박서준 셰프가 함께 준비하는 갈라 디너')
    assert ('employment_claim', '김하늘', '노을') in got and ('collab', '김하늘', None) in got


@pytest.mark.parametrize('text,chef', [
    ('대학은 ‘미슐랭 2스타’ 박서준 셰프 초청 특강을 열었다.', '박서준'),
    ('버거 브랜드가 ‘중식의 살아있는 전설’ 박서준 셰프와 협업한 버거를 출시한다.', '박서준'),
    ('편의점이 ‘한식 대가’ 김하늘 셰프와 손잡고 도시락을 내놨다.', '김하늘'),
])
def test_quoted_epithet_is_not_a_venue(text, chef):
    got = recs(text)
    assert ('collab', chef, None) in got
    assert not any(r[0] == 'collab' and r[2] for r in got)
