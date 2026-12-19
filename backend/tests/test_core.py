"""Unit tests that need no cluster: scoring, queue generation and the ticket state machine."""
from __future__ import annotations

import random
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import scoring  # noqa: E402
from app.config import Config  # noqa: E402
from app.queue import QueueError, generate_shift  # noqa: E402
from app.scenarios import Scenario, load_all  # noqa: E402
from app.state import Lab, LabError  # noqa: E402

REPO = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------- scoring
def test_score_basic_under_par_no_hints():
    s = scoring.score(difficulty=2, severity="high", elapsed_seconds=100, par_seconds=300, hints_revealed=0)
    assert s["ticket_points"] == 30          # 20 * 1.5
    assert s["par_bonus"] == 6
    assert s["points"] == 36


def test_score_hint_penalty_caps_and_floor():
    s = scoring.score(difficulty=1, severity="low", elapsed_seconds=999, par_seconds=60, hints_revealed=3)
    assert s["hint_penalty"] == pytest.approx(4.5)  # 45% of 10
    assert s["points"] == 6                         # 10 - 4.5 = 5.5 -> 6
    # A harsher config hits the 25% floor.
    s = scoring.score(difficulty=1, severity="low", elapsed_seconds=999, par_seconds=60, hints_revealed=3,
                      cfg={"hint_penalty": 0.5, "max_hint_penalty": 1.0})
    assert s["floor_applied"] and s["points"] == 2  # round(2.5) banker's rounding -> 2


def test_score_critical_multiplier():
    assert scoring.ticket_points(3, "critical") == 80


# ---------------------------------------------------------------------------- queue
def fake(i: int, type_: str, diff: int, sev: str = "medium") -> Scenario:
    return Scenario(dir=Path("."), data={"id": f"x-{i:04d}", "title": "t", "type": type_, "severity": sev,
                                         "difficulty": diff, "par_seconds": 60, "validation": {"validated": True}})


def pool():
    types = ["request", "troubleshoot", "security", "change", "rbac", "investigate"]
    sevs = ["critical", "high", "medium", "low"]
    return [fake(i, types[i % 6], [1, 2, 3][i % 3], sevs[i % 4]) for i in range(30)]


def test_shift_rules_hold():
    rng = random.Random(1)
    for _ in range(50):
        pick = generate_shift(pool(), 7, set(), {}, rng)
        assert len(pick) == 7 == len({s.id for s in pick})
        assert {"request", "troubleshoot", "security"} <= {s.type for s in pick}
        assert any(s.difficulty == 1 for s in pick)
        assert sum(s.difficulty == 3 for s in pick) <= 2
        ranks = [["critical", "high", "medium", "low"].index(s.severity) for s in pick]
        assert ranks == sorted(ranks)


def test_shift_avoids_recent_and_clamps_size():
    p = pool()
    recent = {s.id for s in p[:10]}
    pick = generate_shift(p, 50, recent, {"max_size": 10}, random.Random(2))
    assert len(pick) == 10 and not ({s.id for s in pick} & recent)


def test_shift_falls_back_to_recent_when_pool_small():
    p = pool()[:8]
    pick = generate_shift(p, 7, {s.id for s in p[:4]}, {}, random.Random(3))
    assert len(pick) == 7


def test_shift_impossible():
    with pytest.raises(QueueError):
        generate_shift([fake(i, "change", 3) for i in range(10)], 6, set(), {}, random.Random(0))


# ---------------------------------------------------------------------------- repo scenarios
def test_repo_scenarios_load_and_ids_unique():
    scen = load_all(REPO / "scenarios")
    assert len(scen) >= 6
    for s in scen.values():
        assert s.dir.name.startswith(s.id)


# ---------------------------------------------------------------------------- state machine
class FakeDeployer:
    """Stands in for Deployer: records calls, runs no kubectl."""

    def __init__(self, data_dir: Path, fail_deploy: bool = False):
        self.calls: list[tuple[str, str]] = []
        self.fail_deploy = fail_deploy
        self.data_dir = data_dir
        self.pass_checks = False
        self.kube = SimpleNamespace(shell=self._shell)
        self.cfg = SimpleNamespace(cluster={})

    def _shell(self, script, **kw):
        return SimpleNamespace(returncode=0 if self.pass_checks else 1, stdout="", stderr="")

    def script_env(self, s, extra=None):
        return {"NS": f"t-{s.id}", **(extra or {})}

    def kubeconfig_path(self, s):
        p = self.data_dir / f"{s.id}.kubeconfig"
        p.write_text("apiVersion: v1\n")
        return p

    def deploy(self, s, logf, keep_player=False):
        from app.deploy import DeployError
        self.calls.append(("deploy", s.id))
        if self.fail_deploy:
            raise DeployError("boom")
        return self.kubeconfig_path(s)

    def teardown(self, s, logf, keep_player=False):
        self.calls.append(("teardown" + ("-keep" if keep_player else ""), s.id))


@pytest.fixture
def lab(tmp_path):
    scen_dir = tmp_path / "scenarios"
    types = ["request", "troubleshoot", "security", "change", "rbac", "investigate"]
    for i in range(12):
        d = scen_dir / f"{types[i % 6][:3]}-{i:04d}"
        d.mkdir(parents=True)
        data = {"id": d.name, "title": f"t{i}", "type": types[i % 6], "severity": "high",
                "difficulty": 1 + i % 2, "par_seconds": 300, "description": "d" * 30,
                "checks": [{"name": "c1", "run": "true"}, {"name": "g", "kind": "guard", "run": "true"}],
                "hints": [{"tier": n, "text": f"hint {n}"} for n in (1, 2, 3)],
                "solution": {"explanation": "explained", "commands": ["kubectl get pods"]},
                "shortcuts": ["true"], "validation": {"validated": True},
                "docs": [{"title": "Pods", "url": "https://kubernetes.io/docs/concepts/workloads/pods/"}]}
        data["domains"] = ["cka:storage"] if i % 2 == 0 else ["ckad:configuration", "cks:cluster-hardening"]
        if i == 11:
            data["domains"].append("cks:system-hardening")   # a topic with a single scenario
        if types[i % 6] == "investigate":
            data["answer"] = {"prompt": "name"}
        (d / "scenario.yaml").write_text(yaml.safe_dump(data))
    cfg = Config(raw={"data_dir": str(tmp_path / "data"), "scenarios_dir": str(scen_dir),
                      "queue": {"max_active": 2}, "scoring": {}, "cluster": {}}, path=tmp_path / "config.yaml")
    dep = FakeDeployer(tmp_path)
    lab = Lab(cfg, dep, spawn=lambda fn, *a: fn(*a))   # run "background" work inline
    return lab


def test_full_lifecycle(lab):
    sid = lab.new_shift(6, random.Random(0))
    tickets = lab.state()["tickets"]
    assert lab.state()["shift"]["id"] == sid and len(tickets) == 6
    t = next(x for x in tickets if x["type"] != "investigate")
    tid = t["ticket_id"]

    lab.start(tid)
    v = lab.state()["tickets"][[x["ticket_id"] for x in tickets].index(tid)]
    assert v["state"] == "in_progress" and v["elapsed_seconds"] is not None
    assert lab.kubeconfig(tid).startswith("apiVersion")

    # Failing checks reveal a hint.
    r = lab.resolve(tid)
    assert not r["passed"] and r["revealed_hint"]["tier"] == 1
    # Manual hint.
    assert lab.hint(tid)["tier"] == 2

    lab.dep.pass_checks = True
    r = lab.resolve(tid)
    assert r["passed"] and r["score"]["points"] > 0
    view = next(x for x in lab.state()["tickets"] if x["ticket_id"] == tid)
    assert view["state"] == "resolved" and view["hints"] == ["hint 1", "hint 2"] and "solution" not in view
    # Resources stay up for exploring until torn down.
    assert ("teardown", t["scenario_id"]) not in lab.dep.calls
    assert view["resources"] == "kept" and lab.kubeconfig(tid).startswith("apiVersion")
    with pytest.raises(LabError):
        lab.resolve(tid)
    lab.teardown(tid)
    assert ("teardown", t["scenario_id"]) in lab.dep.calls
    view = next(x for x in lab.state()["tickets"] if x["ticket_id"] == tid)
    assert view["resources"] == "gone"
    with pytest.raises(LabError):
        lab.kubeconfig(tid)
    with pytest.raises(LabError):
        lab.teardown(tid)


def test_quit_reveals_solution_and_scores_zero(lab):
    lab.new_shift(6, random.Random(0))
    tid = lab.state()["tickets"][0]["ticket_id"]
    sol = lab.quit(tid)
    assert sol["explanation"] == "explained"
    view = lab.state()["tickets"][0]
    assert view["state"] == "forfeited" and view["points"] == 0 and view["solution"]


def test_quit_keeps_deployed_resources_but_open_ticket_has_none(lab):
    lab.new_shift(6, random.Random(0))
    ids = [t["ticket_id"] for t in lab.state()["tickets"]]
    lab.start(ids[0])
    lab.quit(ids[0])
    lab.quit(ids[1])
    v = {t["ticket_id"]: t for t in lab.state()["tickets"]}
    assert v[ids[0]]["resources"] == "kept" and v[ids[1]]["resources"] == "gone"
    assert not any(c[0] == "teardown" for c in lab.dep.calls)
    with pytest.raises(LabError):
        lab.teardown(ids[2])           # still open


def test_kept_resources_free_their_slot_oldest_first(lab):
    lab.new_shift(6, random.Random(0))
    tk = lab.state()["tickets"]
    ids = [t["ticket_id"] for t in tk]
    sc = {t["ticket_id"]: t["scenario_id"] for t in tk}
    lab.start(ids[0]); lab.quit(ids[0])
    lab.start(ids[1]); lab.quit(ids[1])
    lab.start(ids[2])                  # 2 kept + 1 new > max_active 2: the oldest kept goes
    torn = [c[1] for c in lab.dep.calls if c[0] == "teardown"]
    assert torn == [sc[ids[0]]]
    lab.start(ids[3])                  # 1 active + 1 kept + 1 new: the other kept goes
    torn = [c[1] for c in lab.dep.calls if c[0] == "teardown"]
    assert torn == [sc[ids[0]], sc[ids[1]]]


def test_new_queue_tears_down_kept_and_recover_keeps_current(lab):
    lab.new_shift(6, random.Random(0))
    t = lab.state()["tickets"][0]
    lab.start(t["ticket_id"]); lab.quit(t["ticket_id"])
    lab.recover()                      # current queue: stays up
    assert not any(c[0] == "teardown" for c in lab.dep.calls)
    lab.new_shift(6, random.Random(1))
    assert ("teardown", t["scenario_id"]) in lab.dep.calls


def test_recover_finishes_interrupted_teardown(lab):
    lab.new_shift(6, random.Random(0))
    t = lab.state()["tickets"][0]
    lab.start(t["ticket_id"]); lab.quit(t["ticket_id"])
    lab._x("UPDATE tickets SET teardown_at=1 WHERE id=?", t["ticket_id"])   # died mid-teardown
    lab.recover()
    assert ("teardown", t["scenario_id"]) in lab.dep.calls
    assert lab.state()["tickets"][0]["resources"] == "gone"


def test_max_active_and_new_shift_blocked(lab):
    lab.new_shift(6, random.Random(0))
    ids = [t["ticket_id"] for t in lab.state()["tickets"]]
    lab.start(ids[0])
    lab.start(ids[1])
    with pytest.raises(LabError) as e:
        lab.start(ids[2])
    assert e.value.status == 409
    with pytest.raises(LabError):
        lab.new_shift(6)


def test_failed_setup_returns_to_open(lab):
    lab.new_shift(6, random.Random(0))
    lab.dep.fail_deploy = True
    tid = lab.state()["tickets"][0]["ticket_id"]
    lab.start(tid)
    v = lab.state()["tickets"][0]
    assert v["state"] == "open" and "boom" in v["last_error"]


def test_reset_keeps_timer_and_hints(lab):
    lab.new_shift(6, random.Random(0))
    tid = lab.state()["tickets"][0]["ticket_id"]
    lab.start(tid)
    lab.hint(tid)
    ready_before = lab._ticket(tid)["ready_at"]
    lab.reset(tid)
    row = lab._ticket(tid)
    assert row["state"] == "in_progress" and row["ready_at"] == ready_before and row["hints_revealed"] == 1
    assert ("teardown-keep", row["scenario_id"]) in lab.dep.calls


def test_no_repeat_within_recent_shifts(lab):
    first = {t["scenario_id"] for t in (lab.new_shift(6, random.Random(0)) and lab.state()["tickets"])}
    second = {t["scenario_id"] for t in (lab.new_shift(6, random.Random(1)) and lab.state()["tickets"])}
    assert not first & second  # 12 scenarios, 6 per shift: the second shift must avoid the first


def test_investigate_requires_answer(lab):
    lab.cfg.raw["queue"]["no_repeat_shifts"] = 0
    for seed in range(50):
        lab.new_shift(6, random.Random(seed))
        inv = next((t for t in lab.state()["tickets"] if t["type"] == "investigate"), None)
        if inv:
            break
    assert inv, "no shift with an investigate ticket"
    lab.start(inv["ticket_id"])
    with pytest.raises(LabError):
        lab.resolve(inv["ticket_id"], "")


def test_resolve_ref_by_scenario_id(lab):
    lab.new_shift(6, random.Random(0))
    t = lab.state()["tickets"][0]
    assert lab.resolve_ref(t["scenario_id"]) == t["ticket_id"]
    assert lab.resolve_ref(str(t["ticket_id"])) == t["ticket_id"]


# ---------------------------------------------------------------------------- HTTP API
def test_api_roundtrip(lab):
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app(lab)) as c:
        assert c.get("/api/state").json()["shift"] is None
        assert c.post("/api/shifts", json={"size": 6}).status_code == 200
        st = c.get("/api/state").json()
        t = next(x for x in st["tickets"] if x["type"] != "investigate")
        # Hidden material is not served before the ticket ends.
        assert "solution" not in t and "checks" not in t and t["hints"] == []
        assert c.post(f"/api/tickets/{t['scenario_id']}/start").json() == {"ok": True}
        assert c.get(f"/api/tickets/{t['ticket_id']}/kubeconfig").text.startswith("apiVersion")
        r = c.post(f"/api/tickets/{t['ticket_id']}/resolve", json={})
        assert r.status_code == 200 and r.json()["passed"] is False
        assert c.post("/api/tickets/9999/start").status_code == 404
        q = c.post(f"/api/tickets/{t['ticket_id']}/quit").json()
        assert q["explanation"] == "explained"
        assert c.post(f"/api/tickets/{t['ticket_id']}/quit").status_code == 409
        assert c.get("/").status_code == 200  # dashboard is served


def test_stats_aggregate(lab):
    lab.new_shift(6, random.Random(0))
    ts = [t for t in lab.state()["tickets"] if t["type"] != "investigate"]
    a, b = ts[0]["ticket_id"], ts[1]["ticket_id"]
    lab.start(a)
    lab.hint(a)
    lab.dep.pass_checks = True
    lab.resolve(a)
    lab.quit(b)
    st = lab.stats()
    tot = st["total"]
    assert tot["played"] == 2 and tot["resolved"] == 1 and tot["forfeited"] == 1 and tot["hints"] == 1
    assert tot["points"] > 0 and tot["possible"] >= tot["points"] * 0.5
    assert sum(x["played"] for x in st["by_type"]) == 2
    assert {x["key"] for x in st["struggled"]} == {ts[0]["scenario_id"], ts[1]["scenario_id"]}
    assert st["shifts"][0]["resolved"] == 1 and st["shift_count"] == 1


def test_pool_skips_scenarios_missing_tools(lab, tmp_path):
    s = next(iter(lab.scenarios.values()))
    s.data["requires"] = ["definitely-not-installed-tool"]
    assert s.id not in {x.id for x in lab.pool()}
    s.data["requires"] = ["python3"]
    assert s.id in {x.id for x in lab.pool()}


def test_docs_unlock_with_tier2_hint_and_on_close(lab):
    lab.new_shift(6, random.Random(0))
    tickets = lab.state()["tickets"]
    t = next(x for x in tickets if x["type"] != "investigate")
    tid = t["ticket_id"]
    view = lambda: next(x for x in lab.state()["tickets"] if x["ticket_id"] == tid)
    assert "docs" not in view()                       # open: hidden
    lab.start(tid)
    assert "docs" not in lab.hint(tid) and "docs" not in view()
    h2 = lab.hint(tid)
    assert h2["tier"] == 2 and h2["docs"][0]["title"] == "Pods" and view()["docs"]
    assert "docs" not in lab.hint(tid)                # tier 3 doesn't repeat them

    # Closing without hints shows them too.
    other = next(x for x in tickets if x["ticket_id"] != tid and x["type"] != "investigate")
    lab.start(other["ticket_id"])
    lab.dep.pass_checks = True
    r = lab.resolve(other["ticket_id"])
    assert r["passed"] and r["docs"]
    assert next(x for x in lab.state()["tickets"] if x["ticket_id"] == other["ticket_id"])["docs"]
    assert lab.quit(tid)["docs"]


def test_repo_docs_links_are_allowed_hosts():
    import json, re
    pat = re.compile(json.loads((REPO / "schemas/scenario.schema.json").read_text())
                     ["properties"]["docs"]["items"]["properties"]["url"]["pattern"])
    for s in load_all(REPO / "scenarios").values():
        for d in s.docs:
            assert pat.match(d["url"]), (s.id, d["url"])


# ---------------------------------------------------------------------------- unseen-first draw
def test_play_weights():
    from app.queue import play_weights
    hist = {"a": {"plays": 1, "struggled": False}, "b": {"plays": 2, "struggled": True},
            "c": {"plays": 1, "struggled": True}}
    w = play_weights(hist, ["a", "b", "c", "d"], {"seen_penalty": 0.1, "replay_struggled": 2})
    assert w["d"] == 1 and abs(w["a"] - 0.1) < 1e-9 and abs(w["c"] - 0.2) < 1e-9 and abs(w["b"] - 0.02) < 1e-9
    # Relative to the least-played: once everything has 1 play, 1 play is the new baseline.
    w = play_weights({"a": {"plays": 1}, "b": {"plays": 1}}, ["a", "b"], {})
    assert w == {"a": 1.0, "b": 1.0}
    w = play_weights(hist, ["a", "d"], {"prefer_unseen": False, "replay_struggled": 1})
    assert w == {"a": 1.0, "d": 1.0}


def _shifts_to_cover(weighted: bool, seed: int) -> int:
    from app.queue import play_weights
    types = ["request", "troubleshoot", "security", "change", "rbac", "investigate"]
    p = [fake(i, types[i % 6], [1, 2, 1, 2, 3][i % 5], ["critical", "high", "medium", "low"][i % 4])
         for i in range(100)]
    rng, hist, recent, seen = random.Random(seed), {}, [], set()
    for n in range(1, 400):
        w = play_weights(hist, [s.id for s in p], {}) if weighted else None
        pick = generate_shift(p, 7, set().union(*recent), {}, rng, weights=w)
        for s in pick:
            hist.setdefault(s.id, {"plays": 0, "struggled": False})["plays"] += 1
            seen.add(s.id)
        recent = (recent + [{s.id for s in pick}])[-3:]
        if len(seen) == len(p):
            return n
    return 400


def test_prefer_unseen_covers_pool_quickly():
    # 100 scenarios, 7 per shift: 15 shifts is the floor. Uniform draws need ~70.
    assert max(_shifts_to_cover(True, s) for s in range(5)) <= 22
    assert min(_shifts_to_cover(False, s) for s in range(5)) > 30


def test_replay_struggled_is_favoured(lab):
    # Everything played once; one scenario forfeited last time. It should come back far more often.
    hist = {sid: {"plays": 1, "struggled": sid == "tro-0001"} for sid in lab.scenarios}
    from app.queue import play_weights
    w = play_weights(hist, list(lab.scenarios), {"replay_struggled": 5})
    pool = lab.pool()
    hits = sum("tro-0001" in {s.id for s in generate_shift(pool, 6, set(), {}, random.Random(i), weights=w)}
               for i in range(200))
    assert hits > 0.7 * 200


def test_new_shift_uses_history_and_stats_coverage(lab):
    lab.new_shift(6, random.Random(0))
    first = [t["scenario_id"] for t in lab.state()["tickets"]]
    for t in lab.state()["tickets"]:
        lab.quit(t["ticket_id"])
    assert set(lab.play_history()) == set(first)
    assert all(h["struggled"] for h in lab.play_history().values())
    assert lab.stats()["coverage"] == {"seen": 6, "pool": 12}
    # With no_repeat_shifts 0 the window doesn't help: only the weighting keeps the 6 others first.
    lab.cfg.raw["queue"]["no_repeat_shifts"] = 0
    lab.new_shift(6, random.Random(1))
    second = [t["scenario_id"] for t in lab.state()["tickets"]]
    assert len(set(second) & set(first)) <= 1


# ---------------------------------------------------------------------------- modes and topics
def _quit_all(lab):
    for t in lab.state()["tickets"]:
        if t["state"] == "open":
            lab.quit(t["ticket_id"])


def test_topics_options(lab):
    opts = {o["key"]: o for o in lab.topics()}
    assert opts["any"]["count"] == 12 and opts["cka"]["count"] == 6 and opts["cks"]["count"] == 6
    assert opts["cka:storage"]["count"] == 6 and opts["cks:system-hardening"]["count"] == 1
    assert opts["cka:storage"]["label"] == "Storage" and opts["cka"]["label"] == "Any CKA"
    assert "ckad:storage" not in opts


def test_quick_ticket_is_a_queue_of_one(lab):
    lab.new_shift(mode="quick", rng=random.Random(0))
    st = lab.state()
    assert st["shift"]["mode"] == "quick" and st["shift"]["topic"] == "any" and len(st["tickets"]) == 1


def test_quick_ticket_honours_topic_and_doesnt_repeat(lab):
    seen = []
    for i in range(5):
        lab.new_shift(mode="quick", topic="cka:storage", rng=random.Random(i))
        t = lab.state()["tickets"][0]
        assert "cka:storage" in t["domains"]
        seen.append(t["scenario_id"])
        _quit_all(lab)
    assert len(set(seen)) == 5          # 6 storage scenarios, last 10 quick tickets avoided


def test_topic_shift_filters_shrinks_and_relaxes_rules(lab):
    lab.new_shift(10, random.Random(0), topic="cka")
    ts = lab.state()["tickets"]
    assert len(ts) == 6 and all(any(d.startswith("cka:") for d in t["domains"]) for t in ts)
    assert lab.state()["shift"]["topic_label"] == "Any CKA"
    _quit_all(lab)
    with pytest.raises(LabError, match="too few"):
        lab.new_shift(6, random.Random(0), topic="cks:system-hardening")
    lab.new_shift(mode="quick", topic="cks:system-hardening", rng=random.Random(0))   # fine for one
    with pytest.raises(LabError, match="unknown topic"):
        lab.new_shift(6, topic="cka:nope")
    with pytest.raises(LabError, match="unknown mode"):
        lab.new_shift(6, mode="marathon")


def test_stats_split_by_mode(lab):
    lab.new_shift(6, random.Random(0))
    _quit_all(lab)                                   # 6 forfeited shift tickets
    for i in range(2):                               # 2 resolved quick tickets
        lab.new_shift(mode="quick", rng=random.Random(10 + i))
        tid = lab.state()["tickets"][0]["ticket_id"]
        if lab.state()["tickets"][0]["type"] == "investigate":
            lab.quit(tid)
            continue
        lab.start(tid)
        lab.dep.pass_checks = True
        lab.resolve(tid)
    q, s, a = lab.stats(mode="quick"), lab.stats(mode="shift"), lab.stats()
    assert s["total"]["played"] == 6 and s["total"]["forfeited"] == 6 and s["shift_count"] == 1
    assert q["shift_count"] == 2 and q["total"]["played"] == 2
    assert a["total"]["played"] == 8 and a["shift_count"] == 3
    assert all(h["mode"] == "quick" and h["title"] for h in q["shifts"])
    assert s["streak"] == {"current": 0, "best": 0}
    if q["total"]["resolved"] == 2:
        assert q["streak"] == {"current": 2, "best": 2} and q["time_vs_par"] is not None
    with pytest.raises(LabError):
        lab.stats(mode="weekly")


def test_old_database_gets_mode_and_topic_columns(tmp_path):
    import sqlite3
    data = tmp_path / "data"
    data.mkdir()
    db = sqlite3.connect(data / "lab.db")
    db.executescript("CREATE TABLE shifts (id INTEGER PRIMARY KEY AUTOINCREMENT, created_at REAL NOT NULL, closed_at REAL);"
                     "INSERT INTO shifts (created_at) VALUES (1);")
    db.commit(); db.close()
    cfg = Config(raw={"data_dir": str(data), "scenarios_dir": str(tmp_path / "none"), "queue": {}, "scoring": {},
                      "cluster": {}}, path=tmp_path / "config.yaml")
    lab = Lab(cfg, FakeDeployer(tmp_path), spawn=lambda fn, *a: fn(*a))
    row = lab._q("SELECT mode, topic FROM shifts")[0]
    assert (row["mode"], row["topic"]) == ("shift", "any")


def test_api_modes_topics_and_stats(lab):
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app(lab)) as c:
        assert {o["key"] for o in c.get("/api/topics").json()} >= {"any", "cka", "cka:storage"}
        assert c.post("/api/shifts", json={"mode": "quick", "topic": "ckad"}).status_code == 200
        st = c.get("/api/state").json()
        assert st["shift"]["mode"] == "quick" and len(st["tickets"]) == 1 and st["queue"]["min_topic_shift"] == 3
        r = c.post("/api/shifts", json={"mode": "shift", "topic": "cks:system-hardening"})
        assert r.status_code == 400 and "too few" in r.json()["error"]
        assert c.get("/api/stats?mode=quick").json()["mode"] == "quick"
        assert c.get("/api/stats?mode=nope").status_code == 400
