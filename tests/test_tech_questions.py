"""The technology questions must be real questions (owner 2026-11-04: 'why did it not ask me about the technologies?').
Real run: the PM copied the schema example into its options ('Option A - follow existing repo stack if present'), so the manager approved answers that named no technology and the
architect picked FastAPI alone; 'pytest + Playwright' and 'Own JWT + OTP' were counted as STATED although their quotes never said so, so they were never asked."""
import pytest

from server import tech_requirements as TR
from server.llm.parsing import StepOutputError
from server.steps.handlers import PMHandler


def test_placeholder_options_are_a_structural_problem_the_model_must_fix():
    bad = [{"id": "backend", "question": "Which backend language?", "options": ["Option A - follow existing repo stack if present", "Option B - manager-approved default stack"],
            "recommended": "Option A - follow existing repo stack if present"}]
    problems = TR.placeholder_decisions(bad)
    assert problems and any("backend" in p for p in problems)
    ok = [{"id": "backend", "question": "Which backend language?", "options": ["Node.js 22 + Express", "Python 3.12 + FastAPI"], "recommended": "Python 3.12 + FastAPI"}]
    assert TR.placeholder_decisions(ok) == []
    assert TR.placeholder_decisions([{"id": "db", "options": ["PostgreSQL 16"], "recommended": "PostgreSQL 16"}])             # one option is not a choice
    assert TR.placeholder_decisions([{"id": "db", "options": ["PostgreSQL 16", "postgresql 16"], "recommended": "PostgreSQL 16"}])   # the same option twice either
    assert TR.placeholder_decisions([{"id": "db", "options": ["PostgreSQL 16", "MySQL 8"], "recommended": "SQLite"}])         # recommended must be one of them
    assert TR.placeholder_decisions([{"id": "x", "options": ["Seçenek A", "Seçenek B"], "recommended": "Seçenek A"}])         # Turkish placeholders too
    assert TR.placeholder_decisions(None) == [] and TR.placeholder_decisions([]) == []


def test_a_library_name_that_merely_contains_a_tool_name_is_not_the_projects_test_tool():
    """Real run: the notes said 'R-25 (jest-axe)' (an accessibility library) and the keyword `jest` made Jest the STATED test framework, so test tools were never asked."""
    q = [{"id": "testing", "question": "Test tools", "options": []}]
    axe = TR.extract_requirements(q, "NF-05 Accessibility: forms usable with the keyboard, R-25 (jest-axe).", "notes", [])[0]
    assert axe["extracted_status"] == TR.EKSIK                                           # asked, not assumed
    real = TR.extract_requirements(q, "Backend tests with Jest and end-to-end tests with Playwright.", "notes", [])[0]
    assert real["extracted_status"] == TR.BELIRTILMIS and "Jest" in real["value"]       # a real mention still counts
    assert TR.extract_requirements(q, "We use pytest-cov for coverage.", "notes", [])[0]["extracted_status"] == TR.EKSIK
    assert TR.extract_requirements(q, "Unit tests use pytest.", "notes", [])[0]["extracted_status"] == TR.BELIRTILMIS


def _pm(ctx_run=None):
    h = PMHandler()
    return h


def test_the_pm_delivery_with_placeholder_options_is_rejected_with_a_message_that_names_the_fix():
    h = PMHandler()
    env = {"payload": {"decisions_needed": [{"id": "backend", "question": "Which backend?", "options": ["Option A", "Option B"], "recommended": "Option A"}]}}
    with pytest.raises(StepOutputError) as e:
        h.render(None, env)
    assert "backend" in " ".join(e.value.errors) and "Node.js" in " ".join(e.value.errors)


def test_the_pm_prompt_demands_concrete_options_and_the_schema_example_no_longer_shows_option_a():
    h = PMHandler()
    schema = str(h.payload_schema)
    assert "seçenek A" not in schema and "Node.js 22" in schema
    ctx = type("C", (), {"run": type("R", (), {"mode": "legacy"})(), "hub": None, "spec_text": "", "project_snapshot_md": lambda self, max_entries=120: ""})()
    text = h.extra_user_context(ctx)
    assert "SOMUT" in text and "decisions_needed" in text and "tech_extraction" in text
