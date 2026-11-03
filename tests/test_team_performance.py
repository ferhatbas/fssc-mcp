"""Team performance: test work does not eat sprint capacity, criteria without evidence are grouped, duplicate items are merged."""
from server import quality as Q
from server import sprint as SP
from server.runs import PipelineRun, StepRecord
from server.steps.base import StepEvent, StepResult


def _issue(hub, iid, order, title, work_type="FEATURE", origin=None, ac=None, status="BACKLOG", issue_type="TASK"):
    hub.jira_issues[iid] = {"id": iid, "key": f"DEV-{order}", "order": order, "title": title, "description": "", "issue_type": issue_type,
                            "kind": "task", "status": status, "priority": "P1", "assignee": "QA" if "TEST" in work_type else "BACKEND_DEV",
                            "acceptance_criteria": [], "attachments": [], "audit_trail": [], "created_at": "", "updated_at": "",
                            "work_type": work_type, "origin": origin or "", "ac_refs": list(ac or [])}


def test_test_tasks_do_not_exceed_half_the_capacity(hub):
    for k in range(6):
        _issue(hub, f"T{k}", k + 1, f"AC-{k} için test yaz", work_type="TEST", origin="UAT", ac=[f"AC-{k}"])
    for k in range(6):
        _issue(hub, f"F{k}", 20 + k, f"Özellik {k}", work_type="FEATURE")
    chosen, out = SP.select_items(hub, 6, 1)
    assert len(chosen) == 6
    assert sum(1 for c in chosen if SP.is_test_work(c)) == 3 and sum(1 for c in chosen if c["work_type"] == "FEATURE") == 3
    assert {o["reason"] for o in out} == {"KAPASİTE"}


def test_empty_slots_fill_with_tests_when_no_features_left(hub):
    for k in range(5):
        _issue(hub, f"T{k}", k + 1, f"AC-{k} için test yaz", work_type="TEST", origin="UAT", ac=[f"AC-{k}"])
    chosen, _ = SP.select_items(hub, 4, 1)
    assert len(chosen) == 4                                   # the sprint is never left empty


async def test_test_share_setting(hub):
    await hub.update_settings({"sprint": {"enabled": True, "test_share_pct": 25}})
    for k in range(4):
        _issue(hub, f"T{k}", k + 1, f"AC-{k} için test yaz", work_type="TEST", origin="UAT", ac=[f"AC-{k}"])
        _issue(hub, f"F{k}", 20 + k, f"Özellik {k}", work_type="FEATURE")
    chosen, _ = SP.select_items(hub, 4, 1)
    assert sum(1 for c in chosen if SP.is_test_work(c)) == 1


def test_duplicate_items_merge_but_those_with_different_ac_do_not(hub):
    _issue(hub, "A", 1, "OpenAPI giriş ucu için 400 ve 429 yanıtlarını tanımlamıyor")
    _issue(hub, "B", 2, "[QA] BUG-QA-10: OpenAPI login ucu için 400 ve 429 yanıtlarını tanımlamıyor", work_type="BUG", issue_type="BUG")
    _issue(hub, "C", 3, "OpenAPI giriş ucu için 400 ve 429 yanıtlarını tanımlamıyor")
    _issue(hub, "D", 4, "AC-28 için test/E2E senaryosu yaz", work_type="TEST", ac=["AC-28"])
    _issue(hub, "E", 5, "AC-32 için test/E2E senaryosu yaz", work_type="TEST", ac=["AC-32"])
    assert SP.merge_duplicates(hub, apply=False) and not hub.jira_issues["B"].get("deleted")        # a dry report changes nothing
    out = SP.merge_duplicates(hub)
    assert {o["duplicate"] for o in out} == {"DEV-2", "DEV-3"}
    assert hub.jira_issues["B"]["deleted"] and hub.jira_issues["B"]["duplicate_of"] == "A" and hub.jira_issues["C"]["deleted"]
    assert not hub.jira_issues["A"].get("deleted") and hub.jira_issues["A"]["merged_from"] == ["DEV-2", "DEV-3"]
    assert not hub.jira_issues["D"].get("deleted") and not hub.jira_issues["E"].get("deleted")      # different ACs are not counted as duplicates
    assert SP.merge_duplicates(hub) == []                                                            # the second run makes no changes


async def test_criteria_without_evidence_are_grouped(hub, tmp_project):
    await hub.update_settings({"autonomy": {"strict_dod": True}, "sprint": {"enabled": True, "ac_test_batch": 3}})
    st = SP.ensure_state(hub)
    required = [f"AC-{k}" for k in range(1, 8)]
    ids = []
    for n, ac in enumerate(required, 31):
        await hub.update_jira_issue(f"JIRA-{n}", {"order": n, "title": f"İş {ac}", "kind": "task", "status": "DONE", "assignee": "BACKEND_DEV", "ac_refs": [ac], "closed_in_sprint": 1})
        st["acs"][ac] = {"text": ac, "story": None}
        ids.append(f"JIRA-{n}")
    sp = SP.new_sprint(hub, 1, "Hedef")
    sp["committed_issue_ids"] = ids
    run = PipelineRun(project_id=hub.active_project_id)
    rec = StepRecord(order=9, issue_id="JIRA-9", role="PO", kind="phase", sprint=1)
    result = StepResult(summary="PO", action="UAT_APPROVED", next_agent_id="DOCUMENTOR", events=[StepEvent(from_agent="PO", to_agent="DOCUMENTOR", action="UAT_APPROVED")])
    created = []

    async def create(tasks):
        created.extend(tasks)
    payload = {"criteria": [{"id": ac, "decision": "ACCEPTED", "reason": "x"} for ac in required]}
    await Q.apply_po_criteria(hub, run, rec, payload, result, tmp_project, create)
    tests = [t for t in created if t["work_type"] == "TEST"]
    assert [t["ac_refs"] for t in tests] == [["AC-1", "AC-2", "AC-3"], ["AC-4", "AC-5", "AC-6"], ["AC-7"]]       # 7 criteria → 3 tasks (instead of 7)
    assert tests[0]["title"] == "AC-1, AC-2, AC-3 için test/E2E senaryolarını yaz" and tests[2]["title"] == "AC-7 için test/E2E senaryosu yaz"
    assert len(tests[0]["acceptance_criteria"]) == 3 and all(t["role"] == "QA" for t in tests)


async def test_work_added_from_the_board_becomes_a_sprint_candidate(hub):
    await hub.update_settings({"sprint": {"enabled": True}})
    issue = await hub.add_jira_issue({"title": "Swagger tarzı bir işlem ekleyelim", "issue_type": "TASK", "description": "TASK: Swagger tarzı bir işlem ekleyelim"})
    assert issue["kind"] == "task" and issue["origin"] == "MANAGER" and issue["work_type"] == "FEATURE"
    chosen, _ = SP.select_items(hub, 5, 1)
    assert issue["id"] in [c["id"] for c in chosen]                      # previously there was no kind: it would never be a candidate


def test_old_hand_entered_work_is_adopted_backbone_untouched(hub):
    hub.jira_issues["JIRA-4"] = {"id": "JIRA-4", "key": "DEV-4", "order": 4, "title": "Frontend iskeleti", "description": "x", "issue_type": "TASK", "status": "BACKLOG",
                                 "acceptance_criteria": ["a"], "assignee": "FRONTEND_DEV"}
    hub.jira_issues["JIRA-95"] = {"id": "JIRA-95", "key": "DEV-95", "order": 95, "title": "Swagger tarzı bir işlem ekleyelim", "description": "TASK: Swagger tarzı bir işlem ekleyelim",
                                  "issue_type": "TASK", "status": "BACKLOG", "acceptance_criteria": [], "assignee": "BACKEND_DEV"}
    assert SP.select_items(hub, 5, 1)[0] == []                          # no kind: invisible
    assert SP.adopt_manual_tasks(hub) == ["JIRA-95"]
    i = hub.jira_issues["JIRA-95"]
    assert i["kind"] == "task" and i["origin"] == "MANAGER" and i["needs_grooming"] and len(i["acceptance_criteria"]) == 2 and "Yönetici isteği" in i["description"]
    assert not hub.jira_issues["JIRA-4"].get("kind")                    # the phase backbone does not become a sprint task
    assert [c["id"] for c in SP.select_items(hub, 5, 1)[0]] == ["JIRA-95"]
    assert SP.adopt_manual_tasks(hub) == []                             # the second run makes no changes


async def test_retro_action_with_meaningless_title_derives_it_from_rationale(hub):
    from server import learning as L
    created = []

    async def create(tasks):
        created.extend(tasks)
    rec = {"id": "RA-4-1", "target": "N-2", "value": "", "reason": "Yönetici swagger tarzı denenebilir bir arayüz istedi; yeni kütüphane ADR gerektirir."}
    out = await L._apply_backlog(hub, rec, create)
    assert out["status"] == "APPLIED" and created[0]["title"].startswith("Yönetici swagger tarzı denenebilir bir arayüz istedi")


async def test_double_submit_does_not_open_a_second_task(hub):
    await hub.update_settings({"sprint": {"enabled": True}})
    data = {"title": "Backend projeyi docker container içine alalım", "issue_type": "TASK", "assignee": "DEVOPS"}
    first = await hub.add_jira_issue(dict(data))
    assert hub.find_recent_duplicate(dict(data))["id"] == first["id"]
    assert hub.find_recent_duplicate({**data, "assignee": "QA"}) is None                       # a different assignee is not the same work
    assert hub.find_recent_duplicate({**data, "title": "Başka bir iş"}) is None
    first["created_at"] = "2020-01-01T00:00:00+00:00"
    assert hub.find_recent_duplicate(dict(data)) is None                                       # outside the window: it may genuinely be new work


def test_feature_share_is_not_crushed_by_refactor_and_improvement_pile(hub):
    for k in range(6):
        _issue(hub, f"R{k}", k + 1, f"Refactor {k}", work_type="REFACTOR", origin="ARCHITECT")
        _issue(hub, f"I{k}", 10 + k, f"İyileştirme {k}", work_type="IMPROVEMENT", origin="RETRO")
    for k in range(6):
        _issue(hub, f"F{k}", 30 + k, f"Özellik {k}", work_type="FEATURE", origin="ARCHITECT")
    chosen, _ = SP.select_items(hub, 6, 1)
    kinds = [c["work_type"] for c in chosen]
    assert len(chosen) == 6 and kinds.count("FEATURE") == 3 and kinds.count("REFACTOR") + kinds.count("IMPROVEMENT") == 3     # 50% feature share


def test_p0_bug_and_manager_expedited_work_are_outside_the_quota(hub):
    for k in range(4):
        _issue(hub, f"R{k}", k + 1, f"Refactor {k}", work_type="REFACTOR")
    _issue(hub, "B0", 20, "Kritik hata", work_type="BUG", issue_type="BUG")
    hub.jira_issues["B0"]["priority"] = "P0"
    _issue(hub, "M0", 21, "Yönetici işi", work_type="IMPROVEMENT")
    hub.jira_issues["M0"]["expedite"] = "next_sprint"
    for k in range(4):
        _issue(hub, f"F{k}", 30 + k, f"Özellik {k}", work_type="FEATURE")
    chosen, _ = SP.select_items(hub, 4, 1)
    ids = [c["id"] for c in chosen]
    assert "B0" in ids and "M0" in ids                                         # P0 bugs and expedited work always get in
    assert sum(1 for c in chosen if c["work_type"] == "FEATURE") >= 1


def test_quality_tasks_fill_empty_slots_when_no_features_left(hub):
    for k in range(5):
        _issue(hub, f"R{k}", k + 1, f"Refactor {k}", work_type="REFACTOR")
    assert len(SP.select_items(hub, 4, 1)[0]) == 4


async def test_meeting_choosing_under_half_capacity_is_not_padded_by_the_server(hub):
    from server import sprint_flow as SPF
    await hub.update_settings({"sprint": {"enabled": True, "max_tasks": 6}})
    for k in range(6):
        _issue(hub, f"F{k}", 30 + k, f"Özellik {k}", work_type="FEATURE")
    SP.ensure_state(hub)["meeting_commitments"]["1"] = {"items": ["F0"], "out_of_scope": []}
    chosen, _ = SPF._proposal(hub, 1, 6)
    assert [c["id"] for c in chosen] == ["F0"]          # the meeting's (model's) commitment is honoured; the server pads only up to the configured `min_tasks` floor


async def test_stalled_project_continues_when_sprint_budget_increases(hub):
    from server import sprint_flow as SPF
    await hub.update_settings({"sprint": {"enabled": True}, "autonomy": {"budget": {"max_sprints": 2}}})
    st = SP.ensure_state(hub)
    SP.new_sprint(hub, 1, "a"); SP.new_sprint(hub, 2, "b")
    st["project_status"] = "PAUSED"
    assert await SPF.resume_if_budget_allows(hub) is False and st["project_status"] == "PAUSED"      # the budget is still full
    await hub.update_settings({"autonomy": {"budget": {"max_sprints": 5}}})
    assert await SPF.resume_if_budget_allows(hub) is True and st["project_status"] == "ACTIVE"
    assert await SPF.resume_if_budget_allows(hub) is False                                           # leaves it alone while ACTIVE


def test_criteria_registry_is_rebuilt_from_stories_and_text_comes_back(hub):
    hub.sprint_state = {}                                                      # state lost: the registry is empty
    hub.jira_issues["S1"] = {"id": "S1", "key": "DEV-31", "order": 31, "kind": "story", "issue_type": "STORY", "status": "BACKLOG", "title": "Sohbet",
                             "ac_refs": ["AC-39", "AC-40", "AC-41", "AC-42"], "acceptance_criteria": ["Yalnızca onaylılar erişir", "Hatırlatma 24 saat önce", "Arşivde salt-okunur"]}
    assert SP.ac_text(hub, "AC-42") == "Arşivde salt-okunur" and SP.ac_text(hub, "AC-40") == "Yalnızca onaylılar erişir"     # align from the end
    assert SP.ac_text(hub, "AC-39") == "" and SP.ac_text(hub, "AC-99") == ""
    SP.ensure_state(hub)["acs"]["AC-42"]["text"] = "elle düzeltildi"
    SP.ensure_state(hub)                                                       # a repeated call does not overwrite the registry
    assert SP.ac_text(hub, "AC-42") == "elle düzeltildi"


def test_task_prompt_criteria_texts_come_from_the_server(hub, tmp_project):
    from server.runs import PipelineRun, StepRecord
    from server.steps.tasks import TaskHandler
    from server import pipeline as P
    hub.sprint_state = {}
    hub.jira_issues["S1"] = {"id": "S1", "key": "DEV-31", "order": 31, "kind": "story", "issue_type": "STORY", "status": "BACKLOG", "title": "Sohbet",
                             "ac_refs": ["AC-42"], "acceptance_criteria": ["Etkinlik arşivlenince sohbet salt-okunur olur."]}
    issue = {"id": "JIRA-219", "title": "AC-42 sağlanmadı", "ac_refs": ["AC-42", "AC-99"], "acceptance_criteria": ["x"], "assignee": "BACKEND_DEV", "kind": "task"}
    run = PipelineRun(project_id=hub.active_project_id)
    rec = StepRecord(order=219, issue_id="JIRA-219", role="BACKEND_DEV", kind="task")
    run.steps = [rec]
    ctx = P.make_context(hub, run, rec)
    prompt = TaskHandler(219, issue).build_user_prompt(ctx)
    assert "AC-42: Etkinlik arşivlenince sohbet salt-okunur olur." in prompt and "AC-99: (metin kayıtlı değil" in prompt


def test_ac_lookup_and_endpoint(client, hub):
    hub.sprint_state = {}
    hub.jira_issues["S1"] = {"id": "S1", "key": "DEV-31", "order": 31, "kind": "story", "issue_type": "STORY", "status": "BACKLOG", "title": "Sohbet",
                             "ac_refs": ["AC-41", "AC-42"], "acceptance_criteria": ["Hatırlatma 24 saat önce", "Arşivde salt-okunur"]}
    rows = SP.ac_lookup(hub, ["ac-42", "AC-99"])
    assert rows[0]["text"] == "Arşivde salt-okunur" and rows[0]["story"] == "DEV-31" and rows[1]["text"] == ""
    r = client.get("/api/acceptance-criteria?ids=AC-41,AC-42").json()["criteria"]
    assert [c["text"] for c in r] == ["Hatırlatma 24 saat önce", "Arşivde salt-okunur"]


async def test_min_tasks_capacity_floor_and_top_up(hub):
    from server import sprint_flow as SPF
    await hub.update_settings({"sprint": {"enabled": True, "max_tasks": 16, "min_tasks": 12}, "product_first": False})        # padding to the floor only when product-first is off
    assert SP.cfg(hub)["min_tasks"] == 12 and SP.cfg(hub)["max_tasks"] == 16
    st = SP.ensure_state(hub)
    for n in (1, 2, 3):                                                                 # velocity is low: 3 tasks finished in the sprint
        sp = SP.new_sprint(hub, n, "g")
        sp["status"], sp["metrics"], sp["completed_issue_ids"] = "CLOSED", {"x": 1}, ["a", "b", "c"]
    cap, why = SP.capacity(hub)
    assert cap == 12 and "min_tasks" in why                                             # velocity capacity would be 4: floor is 12
    for k in range(20):
        _issue(hub, f"F{k}", 30 + k, f"Özellik {k}", work_type="FEATURE")
    SP.ensure_state(hub)["meeting_commitments"]["4"] = {"items": ["F0", "F1"], "out_of_scope": []}
    chosen, _ = SPF._proposal(hub, 4, cap)
    assert len(chosen) == 12 and [c["id"] for c in chosen][:2] == ["F0", "F1"]            # the meeting chose 2: the server tops up to the floor
    await hub.update_settings({"sprint": {"max_tasks": 5, "min_tasks": 9}})
    assert SP.cfg(hub)["min_tasks"] == 5                                                # the floor cannot exceed the ceiling


def test_ready_frontend_work_does_not_wait_behind_the_backend_pile(hub):
    for k in range(6):
        _issue(hub, f"B{k}", k + 1, f"Backend {k}", work_type="FEATURE")
    for k in range(3):
        _issue(hub, f"U{k}", 40 + k, f"Arayüz {k}", work_type="REFACTOR")
        hub.jira_issues[f"U{k}"]["assignee"] = "FRONTEND_DEV"
    chosen, _ = SP.select_items(hub, 6, 1)
    assert len(chosen) == 6 and sum(1 for c in chosen if c["assignee"] == "FRONTEND_DEV") == 2         # ui_min_tasks defaults to 2
    hub.jira_issues["B0"]["priority"] = "P0"
    chosen, _ = SP.select_items(hub, 6, 1)
    assert "B0" in {c["id"] for c in chosen}                                                            # P0 work is not displaced


def test_floor_does_not_break_capacity_when_no_frontend_work(hub):
    for k in range(4):
        _issue(hub, f"B{k}", k + 1, f"Backend {k}", work_type="FEATURE")
    chosen, _ = SP.select_items(hub, 4, 1)
    assert len(chosen) == 4
