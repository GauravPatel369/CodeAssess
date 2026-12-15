"""End-to-end smoke test of the running system, through the gateway only.

    python scripts/smoke_test.py                  # against http://localhost:8080
    python scripts/smoke_test.py --skip-code      # no sandbox images pulled yet
    python scripts/smoke_test.py --base http://host:8080

Every step goes through the public gateway, as the browser would, so it tests
the routing and every hop behind it, not each service on its own. It also
checks the event-driven paths, which are the part unit tests cannot reach:

  submission graded --(submission.graded)--> rating service updates Elo
  rating service    --(rating.user_updated)--> auth service copies the rating
  submission graded --(submission.graded)--> assessment service scores the test

Those are eventually consistent, so the test polls for them with a deadline
rather than asserting immediately. Needs the stack up and seeded (make seed).
"""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Callable
from typing import Any

import httpx

STUDENT = ("student@codeassess.dev", "student-password-123")

PY_PARENS = """
s = input().strip()
pairs = {')': '(', ']': '[', '}': '{'}
stack = []
ok = True
for ch in s:
    if ch in '([{':
        stack.append(ch)
    elif not stack or stack.pop() != pairs[ch]:
        ok = False
        break
print('true' if ok and not stack else 'false')
"""


class Smoke:
    def __init__(self, base: str) -> None:
        self.http = httpx.Client(base_url=base, timeout=30)
        self.failures = 0

    def step(self, name: str, fn: Callable[[], str]) -> None:
        try:
            detail = fn()
            print(f"  PASS  {name}" + (f"  ({detail})" if detail else ""))
        except Exception as exc:
            self.failures += 1
            print(f"  FAIL  {name}  -> {exc}")

    def call(self, method: str, path: str, expect: int = 200, **kw: Any) -> Any:
        r = self.http.request(method, path, **kw)
        if r.status_code != expect:
            raise AssertionError(f"{method} {path}: HTTP {r.status_code} {r.text[:300]}")
        return r.json() if r.content else None

    @staticmethod
    def wait_for(what: str, probe: Callable[[], Any], timeout: float = 60.0) -> Any:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            value = probe()
            if value:
                return value
            time.sleep(1.0)
        raise AssertionError(f"timed out after {timeout:.0f}s waiting for {what}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://localhost:8080")
    parser.add_argument("--skip-code", action="store_true", help="skip the sandboxed code run")
    args = parser.parse_args()

    s = Smoke(args.base)
    ctx: dict[str, Any] = {}
    print(f"smoke test against {args.base}\n")

    def health() -> str:
        return s.call("GET", "/health/live")["service"]

    def signin() -> str:
        tokens = s.call(
            "POST", "/api/v1/auth/signin", json={"email": STUDENT[0], "password": STUDENT[1]}
        )
        s.http.headers["Authorization"] = f"Bearer {tokens['access_token']}"
        me = s.call("GET", "/api/v1/auth/me")
        ctx["rating_before"] = me["rating"]
        return f"rating {me['rating']}"

    def internal_blocked() -> str:
        s.call("GET", "/internal/questions/00000000-0000-0000-0000-000000000000", expect=404)
        s.call("GET", "/api/v1/internal/anything", expect=404)
        return "gateway refuses /internal"

    def find_questions() -> str:
        mcq = s.call("GET", "/api/v1/questions", params={"type": "mcq", "limit": 100})["items"]
        ctx["mcq"] = next(q for q in mcq if q["slug"] == "mcq-index-selection")
        code = s.call("GET", "/api/v1/questions", params={"type": "code", "limit": 100})["items"]
        ctx["code"] = next(q for q in code if q["slug"] == "valid-parentheses")
        detail = s.call("GET", f"/api/v1/questions/{ctx['mcq']['id']}")
        if "correct" in detail["public_payload"]:
            raise AssertionError("answer key leaked in a public response")
        return "answer key not exposed"

    def poll_submission(sid: str) -> dict[str, Any]:
        def done() -> dict[str, Any] | None:
            sub = s.call("GET", f"/api/v1/submissions/{sid}")
            return sub if sub["status"] in ("completed", "failed") else None

        return s.wait_for(f"submission {sid}", done)

    def submit_mcq() -> str:
        accepted = s.call(
            "POST",
            "/api/v1/submissions",
            expect=202,
            json={"question_id": ctx["mcq"]["id"], "answer": {"selected": ["b"]}},
        )
        sub = poll_submission(accepted["id"])
        ctx["mcq_sub"] = sub["id"]
        if not sub["passed"]:
            raise AssertionError(f"expected a pass, got {sub['status']} score={sub['score']}")
        return f"graded {sub['score']}/{sub['max_score']}"

    def submit_code() -> str:
        accepted = s.call(
            "POST",
            "/api/v1/submissions",
            expect=202,
            headers={"Idempotency-Key": f"smoke-{time.time_ns()}"},
            json={"question_id": ctx["code"]["id"], "language": "python", "source_code": PY_PARENS},
        )
        sub = poll_submission(accepted["id"])
        ctx["code_sub"] = sub["id"]
        if not sub["passed"]:
            raise AssertionError(f"{sub['status']}: {sub['error_message'] or sub['results']}")
        return f"{sub['cases_passed']}/{sub['cases_total']} cases in the sandbox"

    def rating_propagates() -> str:
        # submission.graded -> rating service -> rating.user_updated -> auth service
        mine = s.wait_for(
            "the rating service to apply the result",
            lambda: (r := s.call("GET", "/api/v1/ratings/me"))["attempts"] >= 1 and r,
        )
        me = s.wait_for(
            "the auth service to receive the new rating",
            lambda: (m := s.call("GET", "/api/v1/auth/me"))["rating"] != ctx["rating_before"] and m,
        )
        return f"rating {ctx['rating_before']} -> {me['rating']} (rating service: {mine['rating']})"

    def ai_review() -> str:
        sid = ctx.get("code_sub")
        if sid is None:
            return "skipped: no code submission"
        try:
            sub = s.wait_for(
                "an AI review",
                lambda: (x := s.call("GET", f"/api/v1/submissions/{sid}"))["ai_review"] and x,
                timeout=45,
            )
        except AssertionError:
            return "no review (AI is optional; check AI_PROVIDER)"
        return f"review with keys {sorted(sub['ai_review'])[:4]}"

    def timed_test() -> str:
        session = s.call(
            "POST",
            "/api/v1/sessions",
            expect=201,
            json={"question_types": ["mcq"], "question_count": 1, "duration_minutes": 5},
        )
        item = session["items"][0]
        if item["question"] is None:
            raise AssertionError("session item has no question snapshot")
        s.call(
            "PUT",
            f"/api/v1/sessions/{session['id']}/items/{item['id']}/draft",
            expect=204,
            json={"answer": {"selected": ["a"]}},
        )
        s.call("POST", f"/api/v1/sessions/{session['id']}/submit")
        result = s.wait_for(
            "the test to be scored from submission.graded events",
            lambda: (
                (r := s.call("GET", f"/api/v1/sessions/{session['id']}/result"))
                and s.call("GET", f"/api/v1/sessions/{session['id']}")["items"][0]["grade_status"]
                and r
            ),
        )
        attempted = f"{result['questions_attempted']}/{result['questions_total']}"
        return f"{attempted} attempted, {result['percentage']}%"

    def room() -> str:
        created = s.call("POST", "/api/v1/rooms", expect=201, json={"title": "smoke"})
        s.call("POST", f"/api/v1/rooms/{created['id']}/end")
        return f"join code {created['join_code']}"

    s.step("gateway is up", health)
    s.step("sign in (auth service, RS256 token)", signin)
    s.step("internal routes are not reachable", internal_blocked)
    s.step("browse questions (question service)", find_questions)
    s.step("MCQ graded (submission -> execution)", submit_mcq)
    if not args.skip_code:
        s.step("code graded in the sandbox (execution service)", submit_code)
    s.step("rating flows through events (rating -> auth)", rating_propagates)
    s.step("AI review arrives by event (ai -> submission)", ai_review)
    s.step("timed test scored by events (assessment)", timed_test)
    s.step("interview room (room service)", room)

    print(f"\n{'all passed' if not s.failures else f'{s.failures} failed'}")
    return 1 if s.failures else 0


if __name__ == "__main__":
    sys.exit(main())
