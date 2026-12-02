import json
import os
import re
import tempfile
import textwrap
import unittest
from urllib.error import HTTPError
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

WORKFLOW = (Path(__file__).resolve().parents[1] / ".github/workflows/build_loop.yml").read_text(encoding="utf-8")
GUARD = textwrap.dedent(WORKFLOW.split("          python3 - <<'PY'\n", 1)[1].split("\n          PY", 1)[0])
BUILD = WORKFLOW.split("      - name: Fastlane Build & Archive\n", 1)[1].split("      # Upload to TestFlight", 1)[0]
EXEC_CHECK = textwrap.dedent(BUILD.split("            python3 - <<'PY'\n", 1)[1].split("\n          PY", 1)[0])

def timestamp(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))

class NightAndCutover(unittest.TestCase):
    def setUp(self):
        self.gate = {"__name__": "test"}
        exec(compile(GUARD, "guard.py", "exec"), self.gate)
        self.seed = self.gate["LEGACY_UPLOAD"]
        self.finished = timestamp(self.seed["completed_at"])

    def test_preserves_verified_upload_deadline(self):
        self.assertEqual(self.finished.isoformat(), "2026-11-14T17:56:32+00:00")
        local = (self.finished + timedelta(days=80)).astimezone(self.gate["OSLO"])
        self.assertEqual(local.isoformat(), "2027-02-02T18:56:32+01:00")

    def test_window_boundaries_and_exact_approved_date(self):
        f = self.gate["night_open"]
        date = "2026-12-03"
        self.assertFalse(f(date, timestamp("2026-12-03T00:59:59Z")))
        self.assertTrue(f(date, timestamp("2026-12-03T01:00:00Z")))
        self.assertTrue(f(date, timestamp("2026-12-03T03:59:59Z")))
        self.assertFalse(f(date, timestamp("2026-12-03T04:00:00Z")))
        self.assertFalse(f(date, timestamp("2026-12-04T01:15:00Z")))

    def test_both_dst_changes_use_the_oslo_date(self):
        f = self.gate["night_open"]
        self.assertTrue(f("2027-03-28", timestamp("2027-03-28T01:15:00Z")))
        self.assertTrue(f("2027-10-31", timestamp("2027-10-31T02:15:00Z")))
        self.assertTrue(f("2027-10-31", timestamp("2027-10-31T00:15:00Z")))
        self.assertTrue(f("2027-10-31", timestamp("2027-10-31T01:15:00Z")))

    def test_queued_night_build_cannot_start_after_window(self):
        self.assertLess(BUILD.index("set -e"), BUILD.index("bundle exec fastlane build_loop"))
        self.assertLess(BUILD.index("python3 -"), BUILD.index("bundle exec fastlane build_loop"))
        code = EXEC_CHECK.replace("from datetime import datetime\n", "")
        class FixedDate:
            @staticmethod
            def now(tz):
                return timestamp("2026-12-03T04:00:00Z").astimezone(tz)
        with patch.dict(os.environ, APPROVED_NIGHT="2026-12-03"):
            with self.assertRaisesRegex(SystemExit, "closed"):
                exec(code, {"datetime": FixedDate})

    def test_legacy_and_chat_modes_are_mutually_exclusive(self):
        guard = WORKFLOW.split("  chat_order:\n", 1)[1].split("    runs-on:", 1)[0]
        legacy = WORKFLOW.split("  check_status:\n", 1)[1].split("    runs-on:", 1)[0]
        phrases = (
            "vars.LOOP_CHAT_BUILDS_ENABLED == 'true'",
            "vars.LOOP_CHAT_CUTOVER_VERIFIED == 'true'",
            "vars.LOOP_CHAT_BUILDS_ENABLED != 'true'",
        )
        self.assertIn(phrases[0], guard)
        self.assertIn(phrases[1], guard)
        self.assertIn(phrases[2], legacy)
        build_if = WORKFLOW.split("  build:\n", 1)[1].split("    steps:", 1)[0]
        self.assertIn(phrases[2], build_if)
        self.assertIn("needs.chat_order.outputs.sha != ''", build_if)
        for enabled in ("", "false", "true"):
            for verified in ("", "false", "true"):
                a = eval(phrases[0].replace("vars.LOOP_CHAT_BUILDS_ENABLED", repr(enabled)))
                b = eval(phrases[1].replace("vars.LOOP_CHAT_CUTOVER_VERIFIED", repr(verified)))
                old_allowed = eval(phrases[2].replace("vars.LOOP_CHAT_BUILDS_ENABLED", repr(enabled)))
                self.assertFalse((a and b) and old_allowed)
                if enabled == "true" and verified != "true":
                    self.assertFalse(a and b or old_allowed)

    def test_actual_preflight_includes_railway_requests_in_flight(self):
        for status in ("queued", "in_progress", "pending", "requested", "waiting"):
            self.assertIn('"' + status + '"', GUARD)
        self.assertLess(GUARD.index('run["event"] != "issues"'), GUARD.index("if not create_claim(tag, record)"))

    def test_live_gate_stops_each_in_flight_railway_status_before_claiming(self):
        sha = "a" * 40
        for status in ("queued", "in_progress", "pending", "requested", "waiting"):
            with self.subTest(status=status), tempfile.TemporaryDirectory() as tmp:
                event = Path(tmp) / "event"
                output = Path(tmp) / "output"
                event.write_text(json.dumps({"issue": {"number": 7,
                    "title": "Loop: bygg nå v3.14.13 " + sha}}), encoding="utf-8")
                checked = []
                def fake(path, data=None):
                    if "/git/ref/tags/" in path:
                        raise HTTPError(path, 404, "mock", None, None)
                    if "/releases/tags/" in path:
                        return {"tag_name":"v3.14.13","draft":False,"prerelease":False}
                    if "/commits/" in path:
                        return {"sha":sha}
                    if "/workflows/build_loop.yml/runs?" in path:
                        checked.append(path)
                        found = ("status=" + status + "&") in path
                        return {"total_count":int(found),"workflow_runs":[{"event":"workflow_dispatch"}] if found else []}
                    raise AssertionError("Unexpected write or API call: " + path)
                self.gate["api"] = fake
                with patch.dict(os.environ, GITHUB_EVENT_PATH=str(event), GITHUB_OUTPUT=str(output)):
                    with self.assertRaisesRegex(SystemExit, "legacy build"):
                        self.gate["main"]()
                self.assertTrue(any(("status=" + status + "&") in path for path in checked))
                self.assertFalse(output.exists())

    def legacy_api(self, newer_run=False, upload_conclusion="success", cancelled_steps=None,
                   sunday_attempts=None, sunday_status="completed"):
        seed = self.seed
        def fake(path, data=None):
            if f"/runs/{seed['run_id']}/attempts/1/jobs" in path:
                return {"total_count":1,"jobs":[{"name":"Build","id":seed["job_id"],
                    "status":"completed","steps":[
                        {"name":"Checkout Repo for building","conclusion":"success"},
                        {"name":self.gate["UPLOAD"],"status":"completed","conclusion":upload_conclusion,
                         "completed_at":seed["completed_at"]}]}]}
            if f"/runs/{seed['run_id']}/attempts/1" in path:
                return {"id":seed["run_id"],"event":"workflow_dispatch","path":self.gate["WORKFLOW_PATH"],
                        "head_sha":seed["sha"],"status":"completed"}
            if f"/runs/{seed['reviewed_cancelled_run_id']}/attempts/1/jobs" in path:
                return {"total_count":2,"jobs":[
                    {"name":"Build","conclusion":"cancelled","steps":cancelled_steps},
                    {"name":"Check certificates / Validate / Fastlane","conclusion":"cancelled"}]}
            if "/runs/1001/attempts/" in path:
                attempt = int(path.split("/attempts/")[1].split("/")[0])
                jobs = sunday_attempts[attempt - 1]
                return {"total_count":len(jobs),"jobs":jobs}
            if "/workflows/build_loop.yml/runs?" in path:
                runs = [{"id":seed["reviewed_cancelled_run_id"],"event":"workflow_dispatch",
                         "status":"completed","conclusion":"cancelled","run_attempt":1}]
                if newer_run:
                    runs.append({"id":999,"event":"workflow_dispatch","status":"completed","conclusion":"success"})
                if sunday_attempts is not None:
                    runs.append({"id":1001,"event":"schedule","status":sunday_status,
                                 "conclusion":"cancelled","run_attempt":len(sunday_attempts)})
                return {"total_count":len(runs),"workflow_runs":runs}
            if "/git/matching-refs/" in path:
                return []
            raise AssertionError(path)
        self.gate["api"] = fake

    def test_first_renewal_uses_legacy_evidence_without_resetting_age(self):
        self.legacy_api()
        s = self.seed
        self.gate["authorize_followup"]("renew", s["sha"], s["version"], s["run_id"],
                                       timestamp("2027-02-03T02:15:00Z"), "2027-02-03")

    def test_legacy_renewal_not_early(self):
        self.legacy_api()
        s = self.seed
        with self.assertRaisesRegex(SystemExit, "80 days"):
            self.gate["authorize_followup"]("renew", s["sha"], s["version"], s["run_id"],
                self.finished + timedelta(days=80, seconds=-1))

    def test_unreviewed_newer_railway_run_blocks_import(self):
        self.legacy_api(newer_run=True)
        self.assertEqual(self.gate["historic_outcome"](), ("unknown", None))

    def test_legacy_upload_must_be_successful(self):
        self.legacy_api(upload_conclusion="failure")
        self.assertEqual(self.gate["historic_outcome"](), ("unknown", None))

    def test_cancelled_legacy_run_with_build_steps_is_not_ignored(self):
        self.legacy_api(cancelled_steps=[{"name":"Checkout Repo for building"}])
        self.assertEqual(self.gate["historic_outcome"](), ("unknown", None))

    def test_renewal_does_not_start_at_daytime_eligibility(self):
        self.legacy_api()
        s = self.seed
        with self.assertRaisesRegex(SystemExit, "dated Oslo night window"):
            self.gate["authorize_followup"]("renew", s["sha"], s["version"], s["run_id"],
                self.finished + timedelta(days=80), "2027-02-02")

    def test_renewal_requires_an_explicit_night_and_stops_at_0500(self):
        self.legacy_api()
        s = self.seed
        for now, night in (("2027-02-03T02:15:00Z", None), ("2027-02-03T04:00:00Z", "2027-02-03")):
            with self.subTest(now=now, night=night):
                with self.assertRaisesRegex(SystemExit, "dated Oslo night window"):
                    self.gate["authorize_followup"]("renew", s["sha"], s["version"], s["run_id"],
                                                   timestamp(now), night)

    def test_skipped_sunday_allows_renewal_in_the_next_night(self):
        self.legacy_api(sunday_attempts=[[{"name":"Build","status":"completed","conclusion":"skipped"}]])
        s = self.seed
        self.gate["authorize_followup"]("renew", s["sha"], s["version"], s["run_id"],
                                       timestamp("2027-02-03T02:15:00Z"), "2027-02-03")

    def test_sunday_without_build_confirmation_still_blocks(self):
        self.legacy_api(sunday_attempts=[[]])
        self.assertEqual(self.gate["historic_outcome"](), ("unknown", None))

    def test_sunday_not_yet_completed_still_blocks(self):
        self.legacy_api(sunday_attempts=[[{"name":"Build","status":"completed","conclusion":"skipped"}]],
                        sunday_status="in_progress")
        self.assertEqual(self.gate["historic_outcome"](), ("unknown", None))

    def test_sunday_rerun_cannot_hide_newer_upload(self):
        successful = {"name":"Build","status":"completed","conclusion":"success","steps":[
            {"name": self.gate["UPLOAD"], "conclusion":"success"}]}
        skipped = {"name":"Build","status":"completed","conclusion":"skipped"}
        for attempts in ([[successful],[skipped]], [[skipped],[successful]]):
            with self.subTest(attempts=attempts):
                self.legacy_api(sunday_attempts=attempts)
                self.assertEqual(self.gate["historic_outcome"](), ("unknown", None))

    def test_import_cannot_authorize_a_different_commit(self):
        self.legacy_api()
        s = self.seed
        with self.assertRaisesRegex(SystemExit, "exact release and SHA"):
            self.gate["authorize_followup"]("renew", "a"*40, s["version"], s["run_id"],
                                            self.finished + timedelta(days=80))

if __name__ == "__main__":
    unittest.main()
