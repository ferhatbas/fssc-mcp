"""After the last project is deleted nothing of it stays on screen, and an empty hub creates no questions (owner 2026-11-04: 'I deleted the project to start over but these remained')."""

async def test_clearing_the_active_project_leaves_an_empty_board_and_no_questions(hub, tmp_project):
    await hub.update_jira_issue("JIRA-50", {"order": 50, "title": "something", "kind": "task", "status": "BACKLOG"})
    hub.question_store = {"questions": [{"id": "Q-1", "status": "OPEN"}]}
    assert hub.jira_issues
    await hub.clear_active_project()
    assert hub.active_project_id == "" and hub.jira_issues == {} and hub.question_store == {} and hub.sprint_state == {} and hub.uploaded_specs == []


async def test_an_empty_hub_does_not_build_technology_questions(hub, tmp_project):
    await hub.clear_active_project()
    req = await hub.ensure_tech_requirements()
    assert req["items"] == [] and hub.question_store == {}                       # polling the technology window with no project creates nothing
    from server import meetings as M
    assert M.all_questions(hub) == []


def _default_language(env_value):
    import os
    import subprocess
    import sys
    env = {**os.environ}
    env.pop("AGY_PROMPT_LANG", None)
    if env_value is not None:
        env["AGY_PROMPT_LANG"] = env_value
    out = subprocess.run([sys.executable, "-c", "from server import telemetry as T; print(T.DEFAULT_SETTINGS['project_language'])"], env=env, capture_output=True, text=True,
                         cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return out.stdout.strip()


def test_the_default_project_language_follows_the_environment():
    """The Docker version sets AGY_PROMPT_LANG=en: a hub without a project must not fall back to Turkish texts."""
    assert _default_language("en") == "en" and _default_language("xx") == "tr" and _default_language(None) == "tr"
