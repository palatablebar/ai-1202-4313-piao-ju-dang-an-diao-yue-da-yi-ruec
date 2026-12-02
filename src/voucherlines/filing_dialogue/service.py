from .contracts import SearchTerms
from .rewrite import expand, extract_focus, excluded_marks, signed_terms
from ..primitives import Problem, key


FOLLOW_UP = frozenset({'', '呢', '那这个呢', '还有呢', '同前', '同一项', 'what about it'})

# 补问只允许调整调阅用途；档案类别与复印要求仍以原问为准。
CARRIED_FACTS = frozenset({'class', 'copies'})


def carry_facts(frame, previous):
    inherited = dict(previous.get('facts') or {})
    for name, value in frame.facts.items():
        if name in CARRIED_FACTS and name in inherited and value != inherited[name]:
            raise Problem('FOLLOW_UP_FACT_LOCKED', name, 409)
    inherited.update(frame.facts)
    return inherited


def prepare(frame, edition, previous=None):
    raw = frame.question
    carried = False
    facts = frame.facts
    if frame.follows:
        if frame.follows == frame.request:
            raise Problem('SELF_REFERENCE', 'follows', 409)
        if previous is None:
            raise Problem('UNKNOWN_PREVIOUS_REQUEST', 'follows', 404)
        if previous['edition'] > edition.number:
            raise Problem('FOLLOW_UP_EDITION_MISMATCH', 'follows', 409)
        facts = carry_facts(frame, previous)
        if raw.casefold() in FOLLOW_UP:
            raw = previous['question']
            carried = True
    locale = key(facts.get('locale', 'any'), 'locale')
    if not raw:
        raise Problem('EMPTY_SEARCH', 'query')
    untagged, facts = extract_focus(raw, facts)
    changed, evidence = expand(untagged, edition.aliases, locale, frame.at)
    marks, reserved = excluded_marks(untagged)
    positive, excluded = signed_terms(changed, reserved)
    return SearchTerms(edition.number, edition.stamp, raw, changed, positive, excluded, evidence, carried, facts, marks)
