"""rules/1.11: one chef title shared by a name list ('A·B 셰프와 공동 개발') makes every listed chef a collab participant.
Sentences here are invented (NOT from any held-out set). The shape recurs in documents fetched 2026-11-22..2026-11-28T00Z
(about 290 sentences with a registry chef inside an 'A·B 셰프' / 'A, B 셰프' list), where only the name right before the
title was kept."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'daemon'))
from kg_collect import EXTRACTOR_VERSION  # noqa: E402
from kg_collect.extract import extract_text  # noqa: E402
from kg_collect.gold import build_gold_db  # noqa: E402
from kg_collect.targets import Gazetteer  # noqa: E402

GOLD = {'targets': [{'kind': 'restaurant', 'name_ko': '노을'}, {'kind': 'restaurant', 'name_ko': '한빛'},
                    {'kind': 'chef', 'name_ko': '김하늘', 'restaurants': []}, {'kind': 'chef', 'name_ko': '박서준', 'restaurants': []}]}


def run(text):
    recs = extract_text(text, gaz=Gazetteer(build_gold_db(GOLD)), host='news.example')
    return {(r['label'], r['chef_text'], r['restaurant_text'] or r['org_text']) for r in recs}


def collab_chefs(text):
    return {c for label, c, _ in run(text) if label == 'collab'}


def test_version():
    assert EXTRACTOR_VERSION == 'rules/1.11'


@pytest.mark.parametrize('text,chefs', [
    ('식품회사는 김하늘·박서준 셰프와 공동 개발한 간편식을 출시했다.', {'김하늘', '박서준'}),
    ('식품회사는 이도윤·김하늘·최서진 셰프와 공동 개발한 상품을 출시한다.', {'이도윤', '김하늘', '최서진'}),   # unregistered names in a middle-dot list
    ('샴페인 하우스가 김하늘ㆍ이도윤 셰프와 스페셜 디너를 선보인다.', {'김하늘', '이도윤'}),
    ('식품회사는 김하늘, 박서준 셰프와 공동 개발한 간편식을 출시했다.', {'김하늘', '박서준'}),            # comma list of registered chefs
])
def test_every_name_under_a_shared_title_is_a_participant(text, chefs):
    assert collab_chefs(text) == chefs


@pytest.mark.parametrize('text,chefs', [
    ('녹차 브랜드는 오설록, 김하늘 셰프와 협업한다.', {'김하늘'}),           # comma lists put brands and celebrities beside chefs
    ('배우 이도윤, 김하늘 셰프와 협업 디너가 열렸다.', {'김하늘'}),
    ('식품회사는 김하늘 셰프와 공동 개발한 간편식을 출시했다.', {'김하늘'}),   # single chef unchanged
    ('김하늘·박서준 셰프 컬렉션 제품을 출시했다.', {'김하늘'}),                # a product line, not a list of participants
])
def test_lists_that_are_not_chef_participants_add_nobody(text, chefs):
    assert collab_chefs(text) == chefs


def test_co_working_pair_still_keeps_one_record():
    assert collab_chefs('김하늘·박서준 셰프가 함께 일했다.') == {'김하늘'}
    assert collab_chefs('김하늘 셰프와 박서준 셰프가 함께 일했다.') == {'김하늘'}


def test_list_in_an_earlier_sentence_part_is_not_borrowed():
    got = collab_chefs('김하늘·이도윤 셰프는 방송에 나왔다. 박서준 셰프와 공동 개발한 간편식이 나왔다.')
    assert '이도윤' not in got


def test_venue_partner_is_kept_for_each_listed_chef():
    got = run('노을은 김하늘·이도윤 셰프와 협업 디너를 연다.')
    assert {('collab', '김하늘', '노을'), ('collab', '이도윤', '노을')} <= got
