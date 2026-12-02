import json
import os
import re
import tempfile
import textwrap
import unittest
from datetime import datetime as RealDate, timezone, timedelta
from pathlib import Path
from urllib.error import HTTPError

path = Path(__file__).resolve().parents[1] / ".github/workflows/build_loop.yml"
workflow = path.read_text(encoding="utf-8")
source = textwrap.dedent(workflow.split("          python3 - <<'PY'\n", 1)[1].split("\n          PY", 1)[0])
ns = {"__name__":"test"}
exec(compile(source,"gate.py","exec"),ns)
now=RealDate(2027,2,3,2,15,0,tzinfo=timezone.utc)
class FakeDate(RealDate):
    @classmethod
    def now(cls, tz=None):
        return now
ns["datetime"]=FakeDate
sha="a"*40
other="b"*40
id1=345
id2=346
repo=ns["REPO"]
prefix=ns["TAG_PREFIX"]
upload=ns["UPLOAD"]
def failure(name="Fastlane Build & Archive",number=10):
    return {"name":name,"number":number,"status":"completed","conclusion":"failure"}
def step(outcome,completed_at=None):
    return {"name":upload,"number":11,"status":"completed","conclusion":outcome,"completed_at":completed_at}
def build(steps,conclusion="failure"):
    return {"name":"Build","status":"completed","conclusion":conclusion,"steps":steps}
good_time=now-timedelta(days=80)
def record(commit=sha,run=id1,when=None,kind="initial",previous=None):
    return {"schema":2,"sha":commit,"version":"v3.14.13","kind":kind,"previous_run_id":previous,
            "run_id":run,"issue_number":4,"requested_at":(when or good_time-timedelta(hours=1)).isoformat()}
def http(path,code):
    return HTTPError(path,code,"mock",None,None)

class Tests(unittest.TestCase):
    def flow(self, tail="", outcome="accepted", previous_jobs=None, status="completed", conclusion="failure",
             claims=None, occupied=False, collision=False, legacy=False, tag_sha=sha,
             later_jobs=None, later_status="completed", expected_check=None, detail=None, attempts=None):
        calls=[]; metadata={}; posts=[]
        def mock(path,data=None):
            calls.append(path)
            if path.startswith(repo+"/git/ref/tags/"):
                if occupied or (collision and posts):
                    return {"ref":"exists"}
                raise http(path,404)
            if "/releases/tags/" in path: return {"tag_name":"v3.14.13","draft":False,"prerelease":False}
            if "/commits/" in path: return {"sha":tag_sha if "/LoopKit/" in path else sha}
            if "/matching-refs/" in path:
                result=[]
                for p in claims or []:
                    suffix = "initial" if p["previous_run_id"] is None else "after-" + str(p["previous_run_id"])
                    tag=prefix+p["sha"]+"/"+suffix
                    if not tag.startswith(path.split("/matching-refs/tags/",1)[1]):
                        continue
                    key="tag-"+str(p["run_id"])
                    metadata[key]={"tag":tag,"message":json.dumps(p),"object":{"type":"commit","sha":p["sha"]}}
                    result.append({"ref":"refs/tags/"+tag,"object":{"type":"tag","sha":key}})
                return result
            if "/git/tags/" in path: return metadata[path.split("/")[-1]]
            if "/attempts/1" in path:
                run=int(path.split("/runs/")[1].split("/")[0]); is_later=run==id2
                state, result, detail_jobs = (attempts or {}).get(run, (
                    later_status if is_later else status, conclusion,
                    later_jobs if is_later else previous_jobs))
                if "/jobs?" in path:
                    j=detail_jobs or []
                    return {"total_count":len(j),"jobs":j}
                return {"id":run,"event":"issues","path":ns["WORKFLOW_PATH"],
                        "status":state,"conclusion":result}
            if "/workflows/" in path:
                return {"total_count":int(legacy),"workflow_runs":[{"event":"workflow_dispatch"}] if legacy else []}
            if path==repo+"/git/tags": return {"sha":"f"*40}
            if path==repo+"/git/refs":
                posts.append(data)
                if collision: raise http(path,422)
                return {"ref":data["ref"],"object":{"sha":data["sha"]}}
            raise AssertionError(path)
        ns["api"]=mock
        with tempfile.TemporaryDirectory() as d:
            os.environ.update(GITHUB_EVENT_PATH=d+"/event",GITHUB_OUTPUT=d+"/out",GITHUB_RUN_ID="999")
            with open(d+"/event","w") as f:
                json.dump({"issue":{"number":8,"title":"Loop: bygg nå v3.14.13 "+sha+tail}},f)
            if outcome=="blocked":
                with self.assertRaises(SystemExit) as e: ns["main"]()
                if detail: self.assertIn(detail,str(e.exception))
                self.assertFalse(posts)
            else: ns["main"]()
            if outcome=="accepted":
                with open(d+"/out") as f: self.assertEqual(f.read(),"sha="+sha+"\n"+("night="+tail.rsplit(" ",1)[1]+"\n" if " night " in tail else ""))
                self.assertEqual(len(posts),1)
            else: self.assertFalse(os.path.exists(d+"/out"))
            if expected_check is not None:
                expected = expected_check if isinstance(expected_check, tuple) else (expected_check,)
                for run_id in expected:
                    self.assertTrue(any(f"/runs/{run_id}/attempts/1" in x for x in calls), f"run {run_id} was not queried")
            return posts
    def test_initial(self): self.flow()
    def test_duplicate(self): self.flow(outcome="duplicate",occupied=True)
    def test_same_order_race(self): self.flow(outcome="duplicate",collision=True)
    def test_wrong_sha(self): self.flow(outcome="blocked",tag_sha=other,detail="does not match")
    def test_running_prior(self): self.flow(" retry 345","blocked",claims=[record()],status="in_progress",expected_check=id1,detail="unknown")
    def test_failed_upload_unknown(self): self.flow(" retry 345","blocked",claims=[record()],previous_jobs=[build([step("failure")])],expected_check=id1,detail="unknown")
    def test_cancelled_upload_unknown(self): self.flow(" retry 345","blocked",claims=[record()],previous_jobs=[build([step("cancelled")])],expected_check=id1,detail="unknown")
    def test_no_log_evidence(self): self.flow(" retry 345","blocked",claims=[record()],previous_jobs=[build([])],expected_check=id1,detail="unknown")
    def test_failed_before_upload(self): self.flow(" retry 345",claims=[record()],previous_jobs=[build([failure(),step("skipped")])],expected_check=id1)
    def test_failed_cert(self): self.flow(" retry 345",claims=[record()],previous_jobs=[{"name":"Check certificates / Validate","status":"completed","conclusion":"failure"}],expected_check=id1)
    def test_retry_successful_upload_rejected(self): self.flow(" retry 345","blocked",claims=[record()],previous_jobs=[build([step("success",good_time.isoformat())])],detail="confirmed failure")
    def test_renew_exact_deadline(self):
        posts=self.flow(" renew 345 night 2027-02-03",claims=[record()],previous_jobs=[build([step("success",good_time.isoformat())])],expected_check=id1)
        self.assertTrue(posts[0]["ref"].endswith(sha+"/after-345"))
    def test_renew_one_second_early(self): self.flow(" renew 345 night 2027-02-03","blocked",claims=[record()],previous_jobs=[build([step("success",(good_time+timedelta(seconds=1)).isoformat())])],detail="80 days")
    def test_renew_unknown_upload(self): self.flow(" renew 345 night 2027-02-03","blocked",claims=[record()],previous_jobs=[build([step("success")])],expected_check=id1,detail="unknown")
    def test_renew_newer_upload(self):
        d=good_time+timedelta(days=1)
        self.flow(" renew 345 night 2027-02-03","blocked",claims=[record(),record(other,id2,d)],previous_jobs=[build([step("success",good_time.isoformat())])],later_jobs=[build([step("success",d.isoformat())])],expected_check=id2,detail="supersedes")
    def test_renew_later_run_unknown(self):
        self.flow(" renew 345 night 2027-02-03","blocked",claims=[record(),record(other,id2,good_time+timedelta(days=1))],previous_jobs=[build([step("success",good_time.isoformat())])],later_status="queued",expected_check=id2,detail="uncertain")
    def test_missing_prior_order(self): self.flow(" retry 345","blocked",claims=[record(other)],detail="not a registered order")
    def test_confirmed_preupload_failure_can_retry_in_newly_approved_night(self):
        self.flow(" retry 345 night 2027-02-03", claims=[record()],
                  previous_jobs=[build([failure("Fastlane Build & Archive"), step("skipped")])],
                  expected_check=id1)

    def test_active_legacy(self): self.flow(outcome="blocked",legacy=True,detail="legacy build")
    def test_allowlist_matches_the_real_workflow_step_names(self):
        block = workflow.split("  build:\n", 1)[1].split("      - name: " + upload, 1)[0]
        actual = set(re.findall(r"^      - name: (.+)$", block, flags=re.MULTILINE))
        self.assertEqual(ns["BEFORE_UPLOAD"], actual)

    def test_patch_match_tables_failed_and_upload_skipped_allows_retry(self):
        self.flow(" retry 345", claims=[record()],
                  previous_jobs=[build([failure("Patch Match Tables"), step("skipped")])],
                  expected_check=id1)

    def test_sync_clock_failed_and_upload_skipped_allows_retry(self):
        self.flow(" retry 345", claims=[record()],
                  previous_jobs=[build([failure("Sync clock"), step("skipped")])],
                  expected_check=id1)

    def test_named_failure_without_upload_step_evidence_is_not_retryable(self):
        self.flow(" retry 345", "blocked", claims=[record()],
                  previous_jobs=[build([failure("Patch Match Tables")])],
                  expected_check=id1, detail="unknown")

    def renewal_retry_fixture(self, include_nested=False):
        d = good_time + timedelta(days=1)
        renewal = record(sha, id2, d, "renew", id1)
        history = [record(), renewal]
        attempts = {
            id1: ("completed", "success", [build([step("success", good_time.isoformat())], "success")]),
            id2: ("completed", "failure", [build([failure("Sync clock"), step("skipped")])]),
        }
        if include_nested:
            history.append(record(sha, 347, d + timedelta(minutes=5), "retry", id2))
            attempts[347] = ("completed", "failure", [build([failure("Patch Match Tables"), step("skipped")])])
        return history, attempts, d

    def test_retry_renewal_when_baseline_is_still_current(self):
        history, attempts, _ = self.renewal_retry_fixture()
        self.flow(" retry 346 night 2027-02-03", claims=history, expected_check=(id1, id2), attempts=attempts)

    def test_retry_renewal_blocks_a_newer_upload(self):
        history, attempts, d = self.renewal_retry_fixture()
        newer = d + timedelta(hours=1)
        history.append(record(other, 348, newer))
        attempts[348] = ("completed", "success", [build([step("success", newer.isoformat())], "success")])
        self.flow(" retry 346 night 2027-02-03", "blocked", claims=history, attempts=attempts,
                  expected_check=(id1, id2, 348), detail="supersedes")

    def test_retry_renewal_blocks_an_unresolved_newer_order(self):
        history, attempts, d = self.renewal_retry_fixture()
        history.append(record(other, 348, d + timedelta(hours=1)))
        attempts[348] = ("completed", "failure", [build([step("failure")])])
        self.flow(" retry 346 night 2027-02-03", "blocked", claims=history, attempts=attempts,
                  expected_check=(id1, id2, 348), detail="uncertain")

    def test_retry_of_retry_of_renewal_rechecks_original_baseline(self):
        history, attempts, d = self.renewal_retry_fixture(include_nested=True)
        history.append(record(other, 348, d + timedelta(hours=1)))
        attempts[348] = ("in_progress", None, [])
        self.flow(" retry 347 night 2027-02-03", "blocked", claims=history, attempts=attempts,
                  expected_check=(id1, 347, 348), detail="uncertain")

if __name__=="__main__": unittest.main(verbosity=2)
