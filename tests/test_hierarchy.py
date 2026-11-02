"""Hierarchy: unlinked work is attached to the best-fitting story/epic; if there is no match no fabricated link is made; old work is touched only with an explicit action."""
from server import hierarchy as H


async def _base(hub):
    await hub.update_jira_issue("JIRA-1", {"order": 1, "title": "Kimlik ve doğrulama", "issue_type": "EPIC", "kind": "epic", "status": "IN_PROGRESS"})
    await hub.update_jira_issue("JIRA-2", {"order": 2, "title": "Kayıt ve OTP girişi", "issue_type": "STORY", "kind": "story", "status": "BACKLOG", "parent_id": "JIRA-1", "ac_refs": ["AC-1", "AC-2"], "origin": "PM"})


async def test_ac_refs_link_task_to_story_and_uat_story_to_epic(hub, tmp_project):
    await _base(hub)
    await hub.update_jira_issue("JIRA-3", {"order": 3, "title": "OTP sayacı", "issue_type": "TASK", "kind": "task", "status": "BACKLOG", "ac_refs": ["AC-2"]})
    await hub.update_jira_issue("JIRA-4", {"order": 4, "title": "AC-1 için test yaz", "issue_type": "STORY", "kind": "story", "status": "BACKLOG", "ac_refs": ["AC-1"], "origin": "UAT"})
    plan = await H.link_orphans(hub, apply=True)
    assert hub.jira_issues["JIRA-3"]["parent_id"] == "JIRA-2"                       # task → story carrying the AC
    assert hub.jira_issues["JIRA-4"]["parent_id"] == "JIRA-1"                       # UAT story → that story's epic
    assert plan["linked"] == 2 and hub.jira_issues["JIRA-3"]["audit_trail"][-1]["action"] == "PARENT_LINKED"


async def test_without_a_match_it_goes_to_the_system_epic_or_stays_unlinked(hub, tmp_project):
    await _base(hub)
    await hub.update_jira_issue("JIRA-5", {"order": 5, "title": "[QA] BUG-QA-01: kuyruk dolu", "issue_type": "BUG", "kind": "task", "status": "BACKLOG", "origin": "QA", "work_type": "BUG"})
    await hub.update_jira_issue("JIRA-6", {"order": 6, "title": "Docker katmanı", "issue_type": "TASK", "kind": "task", "status": "BACKLOG", "origin": "DECISION", "work_type": "DEVOPS"})
    await hub.update_jira_issue("JIRA-7", {"order": 7, "title": "Tamamen alakasız yeni özellik xyzzy", "issue_type": "TASK", "kind": "task", "status": "BACKLOG", "work_type": "FEATURE", "origin": "ARCHITECT"})
    out = await H.link_orphans(hub, apply=True)
    q = hub.jira_issues["JIRA-5"]["parent_id"]; p = hub.jira_issues["JIRA-6"]["parent_id"]
    assert hub.jira_issues[q]["title"] == H.SYSTEM_EPICS["QUALITY"][0] and hub.jira_issues[p]["title"] == H.SYSTEM_EPICS["PLATFORM"][0] and q != p
    assert not hub.jira_issues["JIRA-7"].get("parent_id") and any(r["id"] == "JIRA-7" and r["parent_id"] is None for r in out["plan"])          # no fabricated link


async def test_dry_plan_changes_nothing_and_new_work_after_the_cutoff_links_itself(hub, tmp_project):
    await _base(hub)
    await hub.update_jira_issue("JIRA-3", {"order": 3, "title": "Eski görev", "issue_type": "TASK", "kind": "task", "status": "BACKLOG", "ac_refs": ["AC-2"], "created_at": "2020-01-01T00:00:00+00:00"})
    dry = await H.link_orphans(hub, apply=False)
    assert dry["applied"] is False and not hub.jira_issues["JIRA-3"].get("parent_id")           # a dry plan changes nothing
    H.cutoff(hub)                                                                                 # cutoff: now
    assert await H.link_recent_orphans(hub) == 0 and not hub.jira_issues["JIRA-3"].get("parent_id")      # old work is not linked automatically
    await hub.update_jira_issue("JIRA-8", {"order": 8, "title": "Yeni OTP işi", "issue_type": "TASK", "kind": "task", "status": "BACKLOG", "ac_refs": ["AC-1"], "created_at": "2999-01-01T00:00:00+00:00"})
    assert await H.link_recent_orphans(hub) == 1 and hub.jira_issues["JIRA-8"]["parent_id"] == "JIRA-2"
    assert await H.link_recent_orphans(hub) == 0                                                  # tried once
