"""A spec question that reuses a default id adds to the default choices; it does not replace them (owner 2026-11-04: 'three days ago it asked me detailed technology questions')."""
from server import decisions as D


def _by_id(questions):
    return {q["id"]: q for q in questions}


def test_a_spec_question_with_a_default_id_keeps_the_detailed_default_options():
    spec = [{"id": "backend", "question": "Which backend language and framework should implement the API?", "options": ["Option A - follow existing repo stack", "Python / FastAPI"], "recommended": "Python / FastAPI"}]
    q = _by_id(D.merge_questions(spec))["backend"]
    assert q["question"].startswith("Which backend language")                          # the spec's wording wins
    assert q["options"][:2] == ["Option A - follow existing repo stack", "Python / FastAPI"]            # its own options first
    assert "Node.js / NestJS" in q["options"] and "Java / Spring Boot" in q["options"]                  # the default choices are still offered
    assert len(q["options"]) == len({o.lower() for o in q["options"]})                                  # no duplicates ("Python / FastAPI" once)
    assert q["recommended"] == "Python / FastAPI"


def test_the_recommendation_is_always_one_of_the_offered_options():
    spec = [{"id": "database", "question": "Which database?", "options": ["PostgreSQL 16", "MySQL 8"], "recommended": "PostgreSQL 16"}]
    q = _by_id(D.merge_questions(spec))["database"]
    assert q["recommended"] in q["options"] and q["recommended"] == "PostgreSQL 16"
    assert "SQL Server" in q["options"]                                                  # the default choices stay available


def test_new_ids_and_untouched_defaults_are_unchanged():
    spec = [{"id": "cache", "question": "Which cache?", "options": ["Redis 7", "Memcached"], "recommended": "Redis 7"}]
    by = _by_id(D.merge_questions(spec))
    assert by["cache"]["options"] == ["Redis 7", "Memcached"] and by["cache"]["recommended"] == "Redis 7"
    assert by["auth"]["options"][0] == "Own JWT + OTP" and len(by) == len(D.DEFAULT_TECH_QUESTIONS) + 1
    assert [q["id"] for q in D.merge_questions(None)] == [q["id"] for q in D.DEFAULT_TECH_QUESTIONS]
