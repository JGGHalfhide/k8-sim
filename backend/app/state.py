"""Ticket state machine and SQLite persistence.

    open --Start--> deploying --ready--> in_progress --checks pass--> resolved
      ^                 |                     |  \\--Quit-------------> forfeited
      +--setup fails----+                     +--Reset--> deploying (timer + hints carry over)

Resolved and forfeited tickets keep their namespace and player access so you can explore what's
there, until you tear them down (`teardown`), start a new queue, or start a ticket that needs
their slot (kept namespaces count toward `max_active`; the oldest kept one goes first).
"""
from __future__ import annotations

import json
import logging
import random
import sqlite3
import threading
import time
from typing import Any, Callable

from . import scoring
from .checker import all_passed, run_checks
from .config import Config
from .deploy import Deployer, DeployError
from . import topics
from .queue import QueueError, generate_shift, play_weights
from .scenarios import Scenario, load_all

log = logging.getLogger("ktl.state")

OPEN, DEPLOYING, IN_PROGRESS, RESOLVED, FORFEITED = "open", "deploying", "in_progress", "resolved", "forfeited"
ACTIVE = (DEPLOYING, IN_PROGRESS)
CLOSED = (RESOLVED, FORFEITED)
SHIFT, QUICK = "shift", "quick"
MODES = (SHIFT, QUICK)

SCHEMA = """
CREATE TABLE IF NOT EXISTS shifts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at REAL NOT NULL,
    closed_at REAL
);
CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    shift_id INTEGER NOT NULL REFERENCES shifts(id),
    scenario_id TEXT NOT NULL,
    position INTEGER NOT NULL,
    state TEXT NOT NULL DEFAULT 'open',
    ready_at REAL,          -- first time setup finished: the timer start, kept across resets
    ended_at REAL,
    hints_revealed INTEGER NOT NULL DEFAULT 0,
    points INTEGER,
    score_json TEXT,
    last_results_json TEXT,
    last_error TEXT,
    progress TEXT,
    torn_down INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id INTEGER NOT NULL REFERENCES tickets(id),
    at REAL NOT NULL,
    passed INTEGER NOT NULL,
    results_json TEXT NOT NULL,
    answer TEXT
);
"""


class LabError(Exception):
    def __init__(self, msg: str, status: int = 400):
        super().__init__(msg)
        self.status = status


class Lab:
    def __init__(self, cfg: Config, deployer: Deployer | None = None, *, spawn: Callable | None = None):
        self.cfg = cfg
        self.dep = deployer or Deployer(cfg)
        self.lock = threading.RLock()
        self._ticket_locks: dict[int, threading.Lock] = {}
        cfg.data_dir.mkdir(parents=True, exist_ok=True)
        (cfg.data_dir / "logs").mkdir(exist_ok=True)
        self.db = sqlite3.connect(cfg.db_path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self._migrate()
        self._spawn = spawn or (lambda fn, *a: threading.Thread(target=fn, args=a, daemon=True).start())
        self.reload_scenarios()

    def _migrate(self) -> None:
        """Columns added after the first release; SQLite needs them added one by one."""
        cols = {r["name"] for r in self.db.execute("PRAGMA table_info(shifts)")}
        if "mode" not in cols:
            self.db.execute("ALTER TABLE shifts ADD COLUMN mode TEXT NOT NULL DEFAULT 'shift'")
        if "topic" not in cols:
            self.db.execute("ALTER TABLE shifts ADD COLUMN topic TEXT NOT NULL DEFAULT 'any'")
        cols = {r["name"] for r in self.db.execute("PRAGMA table_info(tickets)")}
        if "teardown_at" not in cols:   # when teardown of a closed ticket was requested
            self.db.execute("ALTER TABLE tickets ADD COLUMN teardown_at REAL")

    # ------------------------------------------------------------------ scenarios
    def reload_scenarios(self) -> None:
        self.scenarios: dict[str, Scenario] = load_all(self.cfg.scenarios_dir)

    def pool(self) -> list[Scenario]:
        allow = bool(self.cfg.queue.get("include_unvalidated"))
        return [s for s in self.scenarios.values() if (s.validated or allow) and not s.missing_tools()]

    # ------------------------------------------------------------------ helpers
    def _q(self, sql: str, *args: Any) -> list[sqlite3.Row]:
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    def _x(self, sql: str, *args: Any) -> int:
        with self.lock:
            return self.db.execute(sql, args).lastrowid

    def _ticket(self, tid: int) -> sqlite3.Row:
        rows = self._q("SELECT * FROM tickets WHERE id=?", tid)
        if not rows:
            raise LabError(f"no ticket {tid}", 404)
        return rows[0]

    def _scenario(self, row: sqlite3.Row) -> Scenario:
        s = self.scenarios.get(row["scenario_id"])
        if not s:
            raise LabError(f"scenario {row['scenario_id']} is no longer in the repo", 410)
        return s

    def _tlock(self, tid: int) -> threading.Lock:
        with self.lock:
            return self._ticket_locks.setdefault(tid, threading.Lock())

    def _logger(self, tid: int, scenario_id: str) -> Callable[[str], None]:
        path = self.cfg.data_dir / "logs" / f"ticket-{tid}-{scenario_id}.log"

        def logf(msg: str) -> None:
            line = f"{time.strftime('%H:%M:%S')} {msg}"
            log.info("[%s] %s", scenario_id, msg)
            with open(path, "a") as f:
                f.write(line + "\n")
            if not msg.startswith("  |"):
                self._x("UPDATE tickets SET progress=? WHERE id=?", msg, tid)

        return logf

    def current_shift(self) -> sqlite3.Row | None:
        rows = self._q("SELECT * FROM shifts WHERE closed_at IS NULL ORDER BY id DESC LIMIT 1")
        return rows[0] if rows else None

    def active_count(self) -> int:
        return self._q(
            f"SELECT COUNT(*) c FROM tickets WHERE state IN ({','.join('?' * len(ACTIVE))})", *ACTIVE
        )[0]["c"]

    def kept(self) -> list[sqlite3.Row]:
        """Closed tickets whose namespace is still up and not yet being torn down, oldest first."""
        return self._q("SELECT * FROM tickets WHERE state IN (?,?) AND torn_down=0 AND teardown_at IS NULL "
                       "ORDER BY ended_at, id", *CLOSED)

    def resolve_ref(self, ref: str | int) -> int:
        """Accept a ticket id or a scenario id from the current shift."""
        if isinstance(ref, int) or str(ref).isdigit():
            return int(ref)
        shift = self.current_shift()
        if shift:
            rows = self._q("SELECT id FROM tickets WHERE shift_id=? AND scenario_id=?", shift["id"], str(ref))
            if rows:
                return rows[0]["id"]
        raise LabError(f"no ticket {ref} in the current shift", 404)

    # ------------------------------------------------------------------ startup
    def recover(self) -> None:
        """After a restart, anything mid-deploy is unknown: tear it down and reopen it. Finish
        teardowns that were under way, and those of closed tickets from earlier queues. Kept
        tickets of the current queue stay up."""
        for row in self._q("SELECT * FROM tickets WHERE state=?", DEPLOYING):
            self._x("UPDATE tickets SET state=?, last_error=?, progress=NULL WHERE id=?",
                    OPEN, "backend restarted during setup", row["id"])
            if row["scenario_id"] in self.scenarios:
                self._spawn(self._teardown, row["id"], False)
        shift = self.current_shift()
        for row in self._q("SELECT * FROM tickets WHERE state IN (?,?) AND torn_down=0", *CLOSED):
            if row["teardown_at"] is None and shift and row["shift_id"] == shift["id"]:
                continue
            if row["scenario_id"] in self.scenarios:
                self._request_teardown(row["id"])
            else:
                self._x("UPDATE tickets SET torn_down=1 WHERE id=?", row["id"])

    # ------------------------------------------------------------------ shifts
    def topics(self) -> list[dict[str, Any]]:
        return topics.options(self.pool())

    def new_shift(self, size: int | None = None, rng: random.Random | None = None, *,
                  mode: str = "shift", topic: str = "any") -> int:
        """Replace the queue with a new shift, or with a single quick ticket (mode "quick").

        `topic` narrows the draw to an exam or curriculum domain (see topics.py). A narrowed shift
        drops the mixed-type and easy-ticket rules and shrinks to the topic's size if needed."""
        if mode not in MODES:
            raise LabError(f"unknown mode {mode!r}; use one of {', '.join(MODES)}")
        with self.lock:
            if self.active_count():
                raise LabError("finish, quit or wait for active tickets before starting a new queue", 409)
            q = dict(self.cfg.queue)
            pool = self.pool()
            if not topics.valid(topic, pool):
                raise LabError(f"unknown topic {topic!r}; see GET /api/topics")
            cands = [s for s in pool if topics.matches(s, topic)]
            if topic != "any":
                q.update(required_types_when_at_least=10**9, require_difficulty_1=False)
            if mode == QUICK:
                size = 1
                q.update(min_size=1, max_size=1, required_types_when_at_least=10**9, require_difficulty_1=False)
                n = int(q.get("quick_no_repeat", 10))
            else:
                size = size or int(q.get("default_size", 7))
                if topic != "any":
                    least = int(q.get("min_topic_shift", 3))
                    if len(cands) < least:
                        raise LabError(f"{topics.label(topic)} has only {len(cands)} scenario(s): too few for a "
                                       f"shift. Try a Quick Ticket or a broader topic.")
                    size = min(size, len(cands))
                    q["min_size"] = min(int(q.get("min_size", 5)), size)
                n = int(q.get("no_repeat_shifts", 3))
            # Don't repeat what you saw in your last few queues of the same mode.
            recent = {
                r["scenario_id"]
                for r in self._q(
                    "SELECT scenario_id FROM tickets WHERE shift_id IN "
                    "(SELECT id FROM shifts WHERE mode=? ORDER BY id DESC LIMIT ?)", mode, n)
            }
            weights = play_weights(self.play_history(), [s.id for s in cands], q)
            try:
                picks = generate_shift(cands, size, recent, q, rng, weights=weights)
            except QueueError as e:
                raise LabError(str(e)) from e
            now = time.time()
            for row in self.kept():
                self._request_teardown(row["id"])
            self._x("UPDATE shifts SET closed_at=? WHERE closed_at IS NULL", now)
            shift_id = self._x("INSERT INTO shifts (created_at, mode, topic) VALUES (?,?,?)", now, mode, topic)
            for i, s in enumerate(picks):
                self._x("INSERT INTO tickets (shift_id, scenario_id, position) VALUES (?,?,?)", shift_id, s.id, i)
            return shift_id

    def play_history(self) -> dict[str, dict[str, Any]]:
        """Per scenario: how often you finished it, and whether the latest play was a struggle
        (forfeited or needed hints). Tickets left open never count as played."""
        out: dict[str, dict[str, Any]] = {}
        for r in self._q("SELECT scenario_id, state, hints_revealed FROM tickets WHERE state IN (?, ?) "
                         "ORDER BY ended_at, id", RESOLVED, FORFEITED):
            h = out.setdefault(r["scenario_id"], {"plays": 0, "struggled": False})
            h["plays"] += 1
            h["struggled"] = r["state"] == FORFEITED or r["hints_revealed"] > 0
        return out

    # ------------------------------------------------------------------ actions
    def start(self, tid: int) -> None:
        with self.lock:
            row = self._ticket(tid)
            s = self._scenario(row)
            if row["state"] != OPEN:
                raise LabError(f"ticket is {row['state']}, not open", 409)
            if self._busy_namespace(s.id, tid):
                raise LabError("that scenario's namespace is still being cleaned up; try again shortly", 409)
            max_active = int(self.cfg.queue.get("max_active", 2))
            if self.active_count() >= max_active:
                raise LabError(f"at most {max_active} tickets can be active at once", 409)
            # Kept namespaces of closed tickets share the slots: free the oldest ones.
            kept = self.kept()
            for old in kept[: max(0, self.active_count() + len(kept) + 1 - max_active)]:
                self._request_teardown(old["id"])
            self._x("UPDATE tickets SET state=?, last_error=NULL, progress=? WHERE id=?", DEPLOYING, "queued", tid)
        self._spawn(self._deploy, tid, False)

    def _busy_namespace(self, scenario_id: str, tid: int) -> bool:
        rows = self._q(
            "SELECT 1 FROM tickets WHERE scenario_id=? AND id<>? AND torn_down=0 AND state IN (?,?,?,?)",
            scenario_id, tid, DEPLOYING, IN_PROGRESS, RESOLVED, FORFEITED,
        )
        return bool(rows)

    def _deploy(self, tid: int, is_reset: bool) -> None:
        row = self._ticket(tid)
        s = self._scenario(row)
        logf = self._logger(tid, s.id)
        with self._tlock(tid):
            try:
                if is_reset:
                    logf("reset: tearing down")
                    self.dep.teardown(s, logf, keep_player=True)
                self.dep.deploy(s, logf, keep_player=is_reset)
            except DeployError as e:
                # A failed reset also tears down the player; the ticket goes back to open.
                try:
                    self.dep.teardown(s, logf)
                except Exception:  # pragma: no cover
                    pass
                self._x("UPDATE tickets SET state=?, last_error=?, torn_down=1 WHERE id=?", OPEN, str(e), tid)
                return
            except Exception as e:  # pragma: no cover - unexpected
                log.exception("deploy crashed")
                self._x("UPDATE tickets SET state=?, last_error=? WHERE id=?", OPEN, f"internal error: {e}", tid)
                return
            now = time.time()
            self._x(
                "UPDATE tickets SET state=?, ready_at=COALESCE(ready_at, ?), torn_down=0 WHERE id=?",
                IN_PROGRESS, now, tid,
            )

    def hint(self, tid: int) -> dict[str, Any]:
        with self.lock:
            row = self._ticket(tid)
            s = self._scenario(row)
            if row["state"] not in ACTIVE:
                raise LabError("hints are available while a ticket is in progress", 409)
            if row["hints_revealed"] >= len(s.hints):
                raise LabError("all hints are already revealed", 409)
            self._x("UPDATE tickets SET hints_revealed=hints_revealed+1 WHERE id=?", tid)
            return self._hint_out(s, row["hints_revealed"])

    def resolve(self, tid: int, answer: str = "") -> dict[str, Any]:
        lock = self._tlock(tid)
        if not lock.acquire(blocking=False):
            raise LabError("this ticket is busy (deploying, resetting or checking)", 409)
        try:
            row = self._ticket(tid)
            s = self._scenario(row)
            if row["state"] != IN_PROGRESS:
                raise LabError(f"ticket is {row['state']}, not in progress", 409)
            if s.type == "investigate" and not answer.strip():
                raise LabError("this ticket needs an answer", 400)
            logf = self._logger(tid, s.id)
            logf(f"running checks (answer={answer!r})" if answer else "running checks")
            results = run_checks(self.dep, s, answer, logf)
            passed = all_passed(results)
            now = time.time()
            rj = json.dumps([r.dict() for r in results])
            self._x("INSERT INTO attempts (ticket_id, at, passed, results_json, answer) VALUES (?,?,?,?,?)",
                    tid, now, int(passed), rj, answer or None)
            out: dict[str, Any] = {"passed": passed, "results": [r.dict() for r in results]}
            with self.lock:
                if passed:
                    sc = scoring.score(
                        difficulty=s.difficulty, severity=s.severity,
                        elapsed_seconds=now - (row["ready_at"] or now), par_seconds=s.par_seconds,
                        hints_revealed=row["hints_revealed"], cfg=self.cfg.scoring,
                    )
                    self._x(
                        "UPDATE tickets SET state=?, ended_at=?, points=?, score_json=?, last_results_json=? WHERE id=?",
                        RESOLVED, now, sc["points"], json.dumps(sc), rj, tid,
                    )
                    out["score"] = sc
                    if s.docs:
                        out["docs"] = s.docs
                else:
                    self._x("UPDATE tickets SET last_results_json=? WHERE id=?", rj, tid)
                    if self.cfg.scoring.get("failed_check_reveals_hint", True) and row["hints_revealed"] < len(s.hints):
                        self._x("UPDATE tickets SET hints_revealed=hints_revealed+1 WHERE id=?", tid)
                        out["revealed_hint"] = self._hint_out(s, row["hints_revealed"])
        finally:
            lock.release()
        return out

    def reset(self, tid: int) -> None:
        with self.lock:
            row = self._ticket(tid)
            if row["state"] != IN_PROGRESS:
                raise LabError(f"ticket is {row['state']}, not in progress", 409)
            if self._tlock(tid).locked():
                raise LabError("this ticket is busy", 409)
            self._x("UPDATE tickets SET state=?, progress=? WHERE id=?", DEPLOYING, "reset queued", tid)
        self._spawn(self._deploy, tid, True)

    def quit(self, tid: int) -> dict[str, Any]:
        with self.lock:
            row = self._ticket(tid)
            s = self._scenario(row)
            if row["state"] not in (OPEN, IN_PROGRESS):
                raise LabError(f"ticket is {row['state']}; it can be quit when open or in progress", 409)
            if self._tlock(tid).locked():
                raise LabError("this ticket is busy", 409)
            self._x("UPDATE tickets SET state=?, ended_at=?, points=0 WHERE id=?", FORFEITED, time.time(), tid)
            if row["state"] == OPEN:
                self._x("UPDATE tickets SET torn_down=1 WHERE id=?", tid)
        return self.solution(s)

    def teardown(self, tid: int) -> None:
        """Delete a closed ticket's namespace and player access once you're done exploring."""
        with self.lock:
            row = self._ticket(tid)
            self._scenario(row)
            if row["state"] not in CLOSED:
                raise LabError(f"ticket is {row['state']}; resolve or quit it first", 409)
            if row["torn_down"]:
                raise LabError("this ticket's resources are already torn down", 409)
            if row["teardown_at"] is not None:
                raise LabError("teardown is already under way", 409)
            self._request_teardown(tid)

    def _request_teardown(self, tid: int) -> None:
        self._x("UPDATE tickets SET teardown_at=COALESCE(teardown_at, ?) WHERE id=?", time.time(), tid)
        self._spawn(self._teardown, tid, True)

    def _teardown(self, tid: int, mark: bool) -> None:
        row = self._ticket(tid)
        s = self._scenario(row)
        logf = self._logger(tid, s.id)
        with self._tlock(tid):
            try:
                self.dep.teardown(s, logf)
                if mark:
                    self._x("UPDATE tickets SET torn_down=1 WHERE id=?", tid)
            except Exception as e:  # pragma: no cover
                logf(f"teardown failed: {e}")
                # Back to "kept", so the Tear down button offers a retry.
                self._x("UPDATE tickets SET teardown_at=NULL WHERE id=?", tid)

    # ------------------------------------------------------------------ views
    DOCS_WITH_HINT = 2  # reference links unlock with this many hints revealed

    def _hint_out(self, s: Scenario, i: int) -> dict[str, Any]:
        """Hint number i (0-based) as returned to the player; the tier-2 hint carries the docs."""
        h = dict(s.hints[i])
        if i + 1 == self.DOCS_WITH_HINT and s.docs:
            h["docs"] = s.docs
        return h

    def solution(self, s: Scenario) -> dict[str, Any]:
        sol = dict(s.solution)
        if s.docs:
            sol["docs"] = s.docs
        if sol.get("apply"):
            p = s.dir / sol["apply"]
            sol["apply_content"] = p.read_text() if p.exists() else None
        return sol

    def kubeconfig(self, tid: int) -> str:
        row = self._ticket(tid)
        s = self._scenario(row)
        if not self._has_resources(row):
            raise LabError("the kubeconfig is available while the ticket's resources are up", 409)
        p = self.dep.kubeconfig_path(s)
        if not p.exists():
            raise LabError("kubeconfig missing; try Reset", 410)
        return p.read_text()

    @staticmethod
    def _has_resources(row: sqlite3.Row) -> bool:
        """In progress, or closed with its namespace kept (not torn down or being torn down)."""
        return row["state"] == IN_PROGRESS or (
            row["state"] in CLOSED and not row["torn_down"] and row["teardown_at"] is None)

    def ticket_view(self, row: sqlite3.Row, now: float | None = None) -> dict[str, Any]:
        now = now or time.time()
        s = self.scenarios.get(row["scenario_id"])
        v: dict[str, Any] = {
            "ticket_id": row["id"],
            "scenario_id": row["scenario_id"],
            "state": row["state"],
            "namespace": self.cfg.ns_for(row["scenario_id"]),
            "hints_revealed": row["hints_revealed"],
            "points": row["points"],
            "score": json.loads(row["score_json"]) if row["score_json"] else None,
            "last_results": json.loads(row["last_results_json"]) if row["last_results_json"] else None,
            "last_error": row["last_error"],
            "progress": row["progress"] if row["state"] == DEPLOYING else None,
            "torn_down": bool(row["torn_down"]),
            # closed tickets: "kept" (namespace still up), "tearing_down" or "gone"
            "resources": None if row["state"] not in CLOSED else
                         "gone" if row["torn_down"] else
                         "tearing_down" if row["teardown_at"] is not None else "kept",
        }
        if row["ready_at"]:
            end = row["ended_at"] or now
            v["elapsed_seconds"] = round(end - row["ready_at"], 1)
        if s is None:
            v.update({"title": f"(missing scenario {row['scenario_id']})", "missing": True})
            return v
        v.update(s.public())
        if s.files_dir and self._has_resources(row):
            v["workdir"] = str(self.cfg.data_dir / "work" / s.id)
        v["worth"] = round(scoring.ticket_points(s.difficulty, s.severity, self.cfg.scoring))
        v["hints"] = [h["text"] for h in s.hints[: row["hints_revealed"]]]
        if s.docs and (row["hints_revealed"] >= self.DOCS_WITH_HINT or row["state"] in (RESOLVED, FORFEITED)):
            v["docs"] = s.docs
        if row["state"] == FORFEITED:
            v["solution"] = self.solution(s)
        return v

    def state(self) -> dict[str, Any]:
        shift = self.current_shift()
        out: dict[str, Any] = {
            "shift": None, "tickets": [], "pool_size": len(self.pool()),
            "max_active": int(self.cfg.queue.get("max_active", 2)),
            "queue": {"default_size": int(self.cfg.queue.get("default_size", 7)),
                      "min_size": int(self.cfg.queue.get("min_size", 5)),
                      "max_size": int(self.cfg.queue.get("max_size", 10)),
                      "min_topic_shift": int(self.cfg.queue.get("min_topic_shift", 3))},
        }
        if not shift:
            return out
        now = time.time()
        rows = self._q("SELECT * FROM tickets WHERE shift_id=? ORDER BY position", shift["id"])
        tickets = [self.ticket_view(r, now) for r in rows]
        out["shift"] = {
            "id": shift["id"],
            "created_at": shift["created_at"],
            "mode": shift["mode"],
            "topic": shift["topic"],
            "topic_label": topics.label(shift["topic"]),
            "score": sum(t["points"] or 0 for t in tickets),
            "resolved": sum(1 for t in tickets if t["state"] == RESOLVED),
            "forfeited": sum(1 for t in tickets if t["state"] == FORFEITED),
            "total": len(tickets),
        }
        out["tickets"] = tickets
        return out

    @staticmethod
    def _streak(rows: list[sqlite3.Row]) -> dict[str, int]:
        """Resolved tickets in a row (in the order they ended): the current run and the best."""
        cur = best = 0
        for r in rows:
            cur = cur + 1 if r["state"] == RESOLVED else 0
            best = max(best, cur)
        return {"current": cur, "best": best}

    def _time_vs_par(self, rows: list[sqlite3.Row]) -> int | None:
        """Median solve time of resolved tickets as a percentage of par (100 = exactly par)."""
        import statistics
        ratios = []
        for r in rows:
            s = self.scenarios.get(r["scenario_id"])
            if r["state"] == RESOLVED and s and r["ready_at"] and r["ended_at"]:
                ratios.append((r["ended_at"] - r["ready_at"]) / s.par_seconds)
        return round(100 * statistics.median(ratios)) if ratios else None

    def history(self, limit: int = 20, mode: str | None = None) -> list[dict[str, Any]]:
        """Recent queues, newest first. Quick tickets also carry their scenario and outcome."""
        rows = self._q(
            """SELECT s.id, s.created_at, s.closed_at, s.mode, s.topic, COUNT(t.id) total,
                      SUM(t.state='resolved') resolved, SUM(t.state='forfeited') forfeited,
                      COALESCE(SUM(t.points),0) score, MAX(t.scenario_id) scenario_id,
                      MAX(t.state) state, MAX(t.ended_at - t.ready_at) seconds, MAX(t.hints_revealed) hints
               FROM shifts s LEFT JOIN tickets t ON t.shift_id=s.id
               WHERE ? IS NULL OR s.mode = ?
               GROUP BY s.id ORDER BY s.id DESC LIMIT ?""",
            mode, mode, limit,
        )
        out = []
        for r in rows:
            d = dict(r)
            d["topic_label"] = topics.label(d["topic"])
            if d["mode"] == QUICK:
                s = self.scenarios.get(d["scenario_id"])
                d["title"] = s.title if s else d["scenario_id"]
                d["par_seconds"] = s.par_seconds if s else None
            else:
                for k in ("scenario_id", "state", "seconds", "hints"):
                    d.pop(k)
            out.append(d)
        return out

    def stats(self, shifts: int = 20, mode: str = "all") -> dict[str, Any]:
        """Career stats over finished tickets (resolved or forfeited), plus recent shifts.

        "Possible" is the ticket's value without par bonus, so a perfect run can exceed 100%.
        """
        if mode not in ("all", *MODES):
            raise LabError(f"unknown mode {mode!r}; use all, shift or quick")
        m = None if mode == "all" else mode
        rows = self._q(
            "SELECT t.* FROM tickets t JOIN shifts s ON s.id = t.shift_id "
            "WHERE t.state IN (?, ?) AND (? IS NULL OR s.mode = ?) ORDER BY t.ended_at, t.id",
            RESOLVED, FORFEITED, m, m)
        pool = self.pool()

        def bucket() -> dict[str, Any]:
            return {"played": 0, "resolved": 0, "forfeited": 0, "points": 0, "possible": 0,
                    "under_par": 0, "hints": 0}

        total, by_type, by_domain, by_scenario = bucket(), {}, {}, {}
        for r in rows:
            s = self.scenarios.get(r["scenario_id"])
            worth = round(scoring.ticket_points(s.difficulty, s.severity, self.cfg.scoring)) if s else 0
            sc = json.loads(r["score_json"]) if r["score_json"] else {}
            buckets = [total]
            if s:
                buckets.append(by_type.setdefault(s.type, bucket()))
                buckets += [by_domain.setdefault(d, bucket()) for d in s.domains]
                buckets.append(by_scenario.setdefault(s.id, {**bucket(), "title": s.title}))
            for b in buckets:
                b["played"] += 1
                b["possible"] += worth
                b["hints"] += r["hints_revealed"]
                if r["state"] == RESOLVED:
                    b["resolved"] += 1
                    b["points"] += r["points"] or 0
                    b["under_par"] += 1 if sc.get("under_par") else 0
                else:
                    b["forfeited"] += 1

        def order(d: dict[str, dict]) -> list[dict[str, Any]]:
            return [{"key": k, **v} for k, v in sorted(d.items(), key=lambda kv: (-kv[1]["played"], kv[0]))]

        return {
            "total": total,
            "by_type": order(by_type),
            "by_domain": order(by_domain),
            # Scenarios you forfeited or needed hints on: the ones worth replaying.
            "struggled": [x for x in order(by_scenario) if x["forfeited"] or x["hints"]][:10],
            "mode": mode,
            "shifts": self.history(shifts, m),
            "shift_count": self._q("SELECT COUNT(*) n FROM shifts WHERE ? IS NULL OR mode = ?", m, m)[0]["n"],
            "streak": self._streak(rows),
            "time_vs_par": self._time_vs_par(rows),
            # How much of the current pool you've finished at least once.
            "coverage": {"seen": len(set(self.play_history()) & {s.id for s in pool}), "pool": len(pool)},
        }


def open_lab(cfg: Config) -> Lab:
    lab = Lab(cfg)
    lab.recover()
    return lab

