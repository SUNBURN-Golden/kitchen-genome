"""rules/1.14: (a) more surnames, (b) lecture/product collaborations, (c) several 'R의 X 셰프' pairs in one sentence,
(d) venue-suffix normalisation in gold scoring. Sentences are INVENTED (never copied from a held-out set); the patterns were read only
from the design half of the 2026-12-03 crawl and the rules are verified on held-out v11."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'daemon'))
from kg_collect.extract import SURNAMES, extract_text  # noqa: E402
from kg_collect.gold import _key, build_gold_db, venue_key  # noqa: E402
from kg_collect.targets import Gazetteer  # noqa: E402

GOLD = {'targets': [{'kind': 'restaurant', 'name_ko': '노을'}, {'kind': 'restaurant', 'name_ko': '라온담'},
                    {'kind': 'chef', 'name_ko': '김하늘', 'restaurants': []}, {'kind': 'chef', 'name_ko': '박서준', 'restaurants': []}]}


def recs(text):
    return {(r['label'], r['chef_text'], r['restaurant_text']) for r in extract_text(text, gaz=Gazetteer(build_gold_db(GOLD)), host='news.example')}


def test_new_surnames():
    assert all(s in SURNAMES for s in '후팽감갈계궁담묵옹판풍피')
    assert ('collab', '후지훈', None) in recs('대학은 후지훈 셰프를 초청해 특강을 열었다.')


@pytest.mark.parametrize('text,chef', [
    ('조리과는 김하늘 셰프를 초청해 특강을 진행했다.', '김하늘'),
    ('학과는 박서준 셰프의 특강을 마련했다.', '박서준'),
    ('식품사는 김하늘 셰프와 함께 개발한 소스를 선보인다.', '김하늘'),
])
def test_lecture_and_product_collab_is_chef_only(text, chef):
    assert ('collab', chef, None) in recs(text)


def test_chef_list_in_event_sentence_all_collab():
    got = recs('이번 자선 디너에는 노을의 김하늘 셰프, 라온담의 박서준 셰프, 봄길의 고민준 셰프가 참여한다.')
    for nm in ('김하늘', '박서준', '고민준'):
        assert ('collab', nm, None) in got
    assert ('employment_claim', '김하늘', '노을') in got and ('employment_claim', '박서준', '라온담') in got


def test_unregistered_venue_pair_needs_two_pairs():
    got = recs('행사에는 봄길의 고민준 셰프, 달빛의 문서연 셰프가 참여한다.')
    assert ('employment_claim', '고민준', '봄길') in got and ('employment_claim', '문서연', '달빛') in got
    assert not [r for r in recs('봄길의 고민준 셰프가 말했다.') if r[0] == 'employment_claim']


def test_generic_org_is_not_a_venue():
    got = recs('행사에는 한국대학교의 고민준 셰프, 달빛의 문서연 셰프가 참여한다.')
    assert ('employment_claim', '문서연', '달빛') in got
    assert not [r for r in got if r[0] == 'employment_claim' and r[2] == '한국대학교']


def test_venue_suffix_scoring_key():
    assert venue_key('노을마켓') == venue_key('노을') == '노을'
    assert venue_key('모수 서울') == venue_key('모수')
    assert venue_key('마켓') == '마켓'               # base must keep two characters
    assert _key('employment_claim', '김하늘', '노을', None) == _key('employment_claim', '김하늘', '노을키친', None)
    assert _key('collab', '김하늘', None, None) != _key('collab', '박서준', None, None)
