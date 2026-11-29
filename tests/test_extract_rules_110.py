"""rules/1.10: '<chef> 셰프의 (descriptor) 레스토랑 ‘R’' presents R as the chef's own venue.
Sentences here are invented (NOT from any held-out set)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'daemon'))
from kg_collect.extract import extract_text  # noqa: E402
from kg_collect.gold import build_gold_db  # noqa: E402
from kg_collect.targets import Gazetteer  # noqa: E402

GOLD = {'targets': [{'kind': 'restaurant', 'name_ko': '노을'}, {'kind': 'restaurant', 'name_ko': '한빛'},
                    {'kind': 'chef', 'name_ko': '김하늘', 'restaurants': []}]}


def records(text):
    return extract_text(text, gaz=Gazetteer(build_gold_db(GOLD)), host='news.example')


def run(text):
    return {(r['label'], r['chef_text'], r['restaurant_text'] or r['org_text']) for r in records(text)}


@pytest.mark.parametrize('text,chef,venue', [
    ('김하늘 셰프의 모던 한식 레스토랑 ‘노을’은 미쉐린 1스타를 받았다.', '김하늘', '노을'),
    ('이번 행사는 김하늘 셰프의 파인다이닝 레스토랑 ‘노을’에서 열린다.', '김하늘', '노을'),
    ("가장 붐비는 곳은 박서준 셰프의 식당 '물결'로 예약이 어렵다.", '박서준', '물결'),
    ('회사는 한남동에서 박서준 셰프의 한식당 ‘물결’, 김하늘 셰프의 레스토랑 ‘한빛’을 운영 중이다.', '박서준', '물결'),
    ('회사는 한남동에서 박서준 셰프의 한식당 ‘물결’, 김하늘 셰프의 레스토랑 ‘한빛’을 운영 중이다.', '김하늘', '한빛'),
])
def test_possessive_venue_is_employment_claim(text, chef, venue):
    assert ('employment_claim', chef, venue) in run(text)


def test_registered_venue_has_no_ambiguity_unregistered_is_flagged():
    reg = [r for r in records('김하늘 셰프의 모던 한식 레스토랑 ‘노을’은 붐빈다.') if r['label'] == 'employment_claim']
    assert len(reg) == 1 and reg[0]['ambiguity'] is None
    new = [r for r in records("박서준 셰프의 식당 '물결'은 붐빈다.") if r['label'] == 'employment_claim']
    assert len(new) == 1 and new[0]['ambiguity'] == 'org_name_unverified'


@pytest.mark.parametrize('text', [
    '김하늘 셰프의 요리, 레스토랑 ‘물결’의 박서준 셰프가 만든 디저트를 맛본다.',   # comma: the venue belongs to someone else
    '김하늘 셰프의 레스토랑 ‘물결’ 출신 요리사들이 모였다.',                     # alumni of the venue, not the chef's claim
    '김하늘 셰프의 새 레스토랑 ‘물결’은 내년 문을 열 예정이다.',                 # planned
    '김하늘 셰프의 레스토랑 ‘물결’과 협업한 디너가 열린다.',                     # collab reading wins
])
def test_possessive_venue_negatives(text):
    assert ('employment_claim', '김하늘', '물결') not in run(text)
