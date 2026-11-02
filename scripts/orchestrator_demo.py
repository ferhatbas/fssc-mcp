"""
Multi-agent company simulation scenario (Orchestrator Demo Runner).
PM -> Architect -> Developer -> QA (bug detection) -> Developer (fix) -> QA (approval) -> DevOps (deployment)
sends the end-to-end life cycle to the visual MCP server.
"""

import argparse
import asyncio
import json
import sys
import time
import urllib.request
import urllib.error

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

API_BASE = "http://127.0.0.1:8099/api"

SIMULATION_STEPS = [
    {
        "step_name": "1. Product Manager extracted the requirements",
        "task_state": {
            "task_id": "FEAT-101",
            "new_state": "ARCHITECTURE",
            "title": "JWT-based authentication service",
            "assignee": "ARCHITECT",
            "priority": "P0",
            "details": "PRD completed. User stories and acceptance criteria were handed to the architect."
        },
        "event": {
            "trace_id": "trace-req-101",
            "from_agent": "PM",
            "to_agent": "ARCHITECT",
            "action": "TASK_DISPATCH",
            "status": "SUCCESS",
            "current_file": "docs/prd/auth_service_v1.md",
            "tokens_used": 140,
            "payload": {
                "task_id": "FEAT-101",
                "title": "JWT Auth Microservice",
                "acceptance_criteria": [
                    "JWT access/refresh token support",
                    "5 minute rate limiting after 3 failed attempts",
                    "Bcrypt password hashing"
                ]
            }
        },
        "metric": {
            "agent_name": "PM",
            "tokens_in": 350,
            "tokens_out": 220,
            "active_file": "docs/prd/auth_service_v1.md",
            "latency_ms": 120.5,
            "status": "COMPLETED"
        },
        "delay": 2.5
    },
    {
        "step_name": "2. Architect / Tech Lead defined the API and the database schema",
        "task_state": {
            "task_id": "FEAT-101",
            "new_state": "DEVELOPMENT",
            "title": "JWT-based authentication service",
            "assignee": "DEVELOPER",
            "priority": "P0",
            "details": "OpenAPI contracts (/login, /refresh) and the Clean Architecture structure were prepared."
        },
        "event": {
            "trace_id": "trace-req-101",
            "from_agent": "ARCHITECT",
            "to_agent": "DEVELOPER",
            "action": "TASK_DISPATCH",
            "status": "SUCCESS",
            "current_file": "docs/arch/openapi_auth.json",
            "tokens_used": 210,
            "payload": {
                "tech_stack": "FastAPI + SQLAlchemy + PostgreSQL",
                "endpoints": ["POST /api/v1/login", "POST /api/v1/refresh"],
                "target_branch": "feature/auth-core"
            }
        },
        "metric": {
            "agent_name": "ARCHITECT",
            "tokens_in": 420,
            "tokens_out": 380,
            "active_file": "docs/arch/openapi_auth.json",
            "latency_ms": 185.0,
            "status": "COMPLETED"
        },
        "delay": 2.5
    },
    {
        "step_name": "3. Developer wrote the code and unit tests and handed them to QA",
        "task_state": {
            "task_id": "FEAT-101",
            "new_state": "QA_TESTING",
            "title": "JWT-based authentication service",
            "assignee": "QA",
            "priority": "P0",
            "details": "FastAPI router, JWT middleware and 8 unit tests completed. Handed to QA testing."
        },
        "event": {
            "trace_id": "trace-req-101",
            "from_agent": "DEVELOPER",
            "to_agent": "QA",
            "action": "SUBMIT_CODE",
            "status": "SUCCESS",
            "current_file": "src/auth/service.py",
            "tokens_used": 450,
            "payload": {
                "commit_hash": "c8f92a1",
                "files_changed": ["src/auth/service.py", "tests/test_auth.py"],
                "unit_test_passed": "8/8"
            }
        },
        "metric": {
            "agent_name": "DEVELOPER",
            "tokens_in": 890,
            "tokens_out": 620,
            "active_file": "src/auth/service.py",
            "latency_ms": 310.2,
            "status": "COMPLETED"
        },
        "delay": 2.5
    },
    {
        "step_name": "4. QA ran the tests and found a CRITICAL BUG (loop back to the developer)",
        "task_state": {
            "task_id": "FEAT-101",
            "new_state": "DEVELOPMENT",
            "title": "JWT-based authentication service",
            "assignee": "DEVELOPER",
            "priority": "P0",
            "details": "BUG: an expired token returns HTTP 500 instead of 401. Returned to the developer!"
        },
        "event": {
            "trace_id": "trace-req-101",
            "from_agent": "QA",
            "to_agent": "DEVELOPER",
            "action": "REPORT_BUG",
            "status": "FAILED",
            "current_file": "tests/e2e/test_jwt_edge_cases.py",
            "tokens_used": 280,
            "payload": {
                "bug_id": "BUG-01",
                "severity": "CRITICAL",
                "title": "ExpiredSignatureError unhandled - HTTP 500 instead of 401",
                "expected": "HTTP 401 Unauthorized with {'error': 'TOKEN_EXPIRED'}",
                "actual": "HTTP 500 Internal Server Error",
                "traceback": "jwt.exceptions.ExpiredSignatureError in middleware.py:42"
            }
        },
        "metric": {
            "agent_name": "QA",
            "tokens_in": 650,
            "tokens_out": 310,
            "active_file": "tests/e2e/test_jwt_edge_cases.py",
            "latency_ms": 220.0,
            "status": "BUG_FIX"
        },
        "delay": 3.0
    },
    {
        "step_name": "5. Developer fixed the bug and submitted the bugfix patch to QA",
        "task_state": {
            "task_id": "FEAT-101",
            "new_state": "QA_TESTING",
            "title": "JWT-based authentication service",
            "assignee": "QA",
            "priority": "P0",
            "details": "ExpiredSignatureError is caught, a 401 handler was added. Returned to QA for testing."
        },
        "event": {
            "trace_id": "trace-req-101",
            "from_agent": "DEVELOPER",
            "to_agent": "QA",
            "action": "SUBMIT_CODE",
            "status": "SUCCESS",
            "current_file": "src/auth/middleware.py",
            "tokens_used": 290,
            "payload": {
                "is_bugfix": True,
                "fixed_bug_id": "BUG-01",
                "solution": "ExpiredSignatureError was added to the FastAPI exception handler and tested."
            }
        },
        "metric": {
            "agent_name": "DEVELOPER",
            "tokens_in": 410,
            "tokens_out": 290,
            "active_file": "src/auth/middleware.py",
            "latency_ms": 195.4,
            "status": "COMPLETED"
        },
        "delay": 2.5
    },
    {
        "step_name": "6. QA reran the tests and approved (APPROVE_BUILD)",
        "task_state": {
            "task_id": "FEAT-101",
            "new_state": "DEVOPS_DEPLOY",
            "title": "JWT-based authentication service",
            "assignee": "DEVOPS",
            "priority": "P0",
            "details": "All 24 integration and edge-case tests passed. Handed to DevOps for deployment."
        },
        "event": {
            "trace_id": "trace-req-101",
            "from_agent": "QA",
            "to_agent": "DEVOPS",
            "action": "APPROVE_BUILD",
            "status": "SUCCESS",
            "current_file": "reports/qa/test_report_pass.json",
            "tokens_used": 190,
            "payload": {
                "total_tests": 24,
                "passed": 24,
                "failed": 0,
                "verdict": "PRODUCTION_READY"
            }
        },
        "metric": {
            "agent_name": "QA",
            "tokens_in": 520,
            "tokens_out": 190,
            "active_file": "reports/qa/test_report_pass.json",
            "latency_ms": 140.0,
            "status": "COMPLETED"
        },
        "delay": 2.5
    },
    {
        "step_name": "7. DevOps deployed and confirmed the release (DEPLOY_CONFIRM)",
        "task_state": {
            "task_id": "FEAT-101",
            "new_state": "RELEASED",
            "title": "JWT-based authentication service",
            "assignee": "PM",
            "priority": "P0",
            "details": "Docker image built and deployed to staging. Healthcheck: 200 OK."
        },
        "event": {
            "trace_id": "trace-req-101",
            "from_agent": "DEVOPS",
            "to_agent": "PM",
            "action": "DEPLOY_CONFIRM",
            "status": "SUCCESS",
            "current_file": "deploy/docker-compose.staging.yml",
            "tokens_used": 180,
            "payload": {
                "image": "registry.company.internal/auth-svc:v1.0.0",
                "healthcheck": "PASS (200 OK, latency: 18ms)",
                "environment": "staging",
                "status": "LIVE"
            }
        },
        "metric": {
            "agent_name": "DEVOPS",
            "tokens_in": 380,
            "tokens_out": 180,
            "active_file": "deploy/docker-compose.staging.yml",
            "latency_ms": 160.0,
            "status": "COMPLETED"
        },
        "delay": 1.0
    }
]


def post_http(endpoint: str, data: dict):
    """Sends a JSON POST request with the standard library."""
    url = f"{API_BASE}/{endpoint}"
    req = urllib.request.Request(
        url,
        data=json.dumps(data).encode("utf-8"),
        headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=5) as response:
        return json.loads(response.read().decode("utf-8"))


async def run_simulation():
    print("=" * 65)
    print("🚀 Starting the multi-agent company simulation runner")
    print(f"📡 Target API: {API_BASE}")
    print("=" * 65 + "\n")

    # 1. Reset the previous state
    try:
        post_http("reset", {})
        print("🔄 Telemetry board reset.\n")
    except Exception as e:
        print(f"⚠️ Could not connect to the server ({e}).")
        print("👉 Please start the server first: python -m server.main --mode web")
        return

    # 2. Run the steps in order
    for idx, step in enumerate(SIMULATION_STEPS, 1):
        print(f"[{idx}/{len(SIMULATION_STEPS)}] {step['step_name']}")
        
        # Update the task state
        post_http("tasks", step["task_state"])
        print(f"   📋 Kanban updated -> {step['task_state']['new_state']} (Assignee: {step['task_state']['assignee']})")

        # Event record
        post_http("events", step["event"])
        status_symbol = "❌ [BUG DETECTED]" if step["event"]["status"] == "FAILED" else "✅ [OK]"
        print(f"   💬 Message: {step['event']['from_agent']} ➔ {step['event']['to_agent']} ({step['event']['action']}) {status_symbol}")

        # Gecikme
        await asyncio.sleep(step["delay"])

    print("\n" + "=" * 65)
    print("🎉 Simulation completed successfully! The deployment is live.")
    print("📊 Dashboard: http://localhost:5173 or http://localhost:8099")
    print("=" * 65)


if __name__ == "__main__":
    asyncio.run(run_simulation())
