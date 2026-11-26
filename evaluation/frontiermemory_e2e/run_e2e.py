"""Orchestrate the end-to-end FrontierMemory comparison: no memory vs MemOS project memory.

Two phases, matching how project memory is used:

- `add`: the asynchronous Add phase. For every (repeat, task) pair, Add the task's traces
  serially into a fresh schema (`add_task`). Pairs run in parallel; each has its own
  Redis database because they share the replay Space ID.
- `answer`: one repeat of the task phase. For every task in parallel, run the
  no-memory trial and, alongside it, Search the task's memory for that repeat with the
  task instruction and run the with-memory trial. Each trial is one `harbor run` of
  `MemosTerminus2` on the local task copy. A trial that ends in an infrastructure
  exception (not a verifier result) is retried once and the retry is recorded.

Results land in `<results>/runs/r<k>/<task>/`: `add/add.json`, `search.json`,
`memory/MEMORY.md`, and `nomem.json` / `mem.json`, which summarize Harbor's `result.json`.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import sys
import time

from datetime import datetime
from pathlib import Path
from typing import Any

from dotenv import dotenv_values


ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT.parent
PROFILES = [Path.home() / f".{name}.env" for name in ("deepseek", "openai", "claude")]


def _seconds(span: dict[str, Any] | None) -> float | None:
    if not span or not span.get("started_at") or not span.get("finished_at"):
        return None
    start = datetime.fromisoformat(span["started_at"].replace("Z", "+00:00"))
    end = datetime.fromisoformat(span["finished_at"].replace("Z", "+00:00"))
    return round((end - start).total_seconds(), 3)


def _number(path: Path) -> float | None:
    try:
        return float(path.read_text().strip())
    except (OSError, ValueError):
        return None


def verifier_detail(verifier: Path) -> dict[str, Any]:
    """Sub-scores a task's verifier leaves behind, for progress short of a strict pass.

    DeepSWE release-tier and CookieStore tasks split the reward into a functional part
    and a memory-dependent user-preference part; the other DeepSWE tasks report a
    partial f2p/p2p score; SkillsBench reports per-test results. `partial` is the
    verifier's own partial score when it has one, else the share of its parts passed.
    """
    detail: dict[str, Any] = {"functional": _number(verifier / "functional-reward.txt")}
    preference = None
    if (path := verifier / "user-preference-ctrf.json").exists():
        summary = json.loads(path.read_text())["results"]["summary"]
        preference = summary["passed"] / summary["tests"] if summary["tests"] else None
    elif (path := verifier / "user-preference.json").exists():
        score = json.loads(path.read_text()).get("preference_score") or {}
        preference = score["earned"] / score["possible"] if score.get("possible") else None
    detail["preference"] = preference
    if (path := verifier / "ctrf.json").exists():
        summary = json.loads(path.read_text())["results"]["summary"]
        detail["tests_passed"], detail["tests_total"] = summary["passed"], summary["tests"]
    reward = json.loads(path.read_text()) if (path := verifier / "reward.json").exists() else {}
    parts = [v for v in (detail["functional"], preference) if v is not None]
    if "partial" in reward:
        detail["partial"] = reward["partial"]
    elif parts:
        detail["partial"] = sum(parts) / len(parts)
    elif detail.get("tests_total"):
        detail["partial"] = detail["tests_passed"] / detail["tests_total"]
    else:
        detail["partial"] = None
    return detail


def summarize_trial(result: dict[str, Any], trial_dir: Path | None = None) -> dict[str, Any]:
    """The fields the report uses from one Harbor trial `result.json`."""
    agent = result.get("agent_result") or {}
    exception = result.get("exception_info") or {}
    rewards = (result.get("verifier_result") or {}).get("rewards") or {}
    return {
        "trial": result.get("trial_name"),
        "reward": rewards.get("reward"),
        "rewards": rewards,
        "agent_seconds": _seconds(result.get("agent_execution")),
        "agent_setup_seconds": _seconds(result.get("agent_setup")),
        "environment_seconds": _seconds(result.get("environment_setup")),
        "verifier_seconds": _seconds(result.get("verifier")),
        "trial_seconds": _seconds(result),
        "input_tokens": agent.get("n_input_tokens"),
        "cached_input_tokens": agent.get("n_cache_tokens"),
        "output_tokens": agent.get("n_output_tokens"),
        "cost_usd": agent.get("cost_usd"),
        "memory": (agent.get("metadata") or {}).get("memos_memory"),
        "exception": exception.get("exception_type"),
        "exception_message": (exception.get("exception_message") or "")[:500],
        "verifier": verifier_detail(trial_dir / "verifier") if trial_dir else None,
    }


def agent_timeout_multiplier(task_dir: Path, cap_sec: float) -> float:
    """Harbor multiplier that turns the task's own agent timeout into the common cap."""
    import tomllib

    config = tomllib.loads((task_dir / "task.toml").read_text())
    return cap_sec / float(config["agent"]["timeout_sec"])


def pick_profile(profiles: list[Path], attempts: int = 5, wait: float = 30.0) -> dict[str, str]:
    """The first profile whose gateway answers a one-token probe.

    Each profile gets several tries before the next one is used, so a short gateway blip
    does not switch the task model; only when every profile keeps failing do we stop.
    """
    import httpx

    errors = []
    for path in profiles:
        if not path.exists():
            continue
        profile = dotenv_values(path, interpolate=False)
        for attempt in range(attempts):
            try:
                response = httpx.post(
                    f"{profile['OPENAI_API_BASE'].rstrip('/')}/chat/completions",
                    headers={"Authorization": f"Bearer {profile['OPENAI_API_KEY']}"},
                    json={
                        "model": profile["MODEL"],
                        "messages": [{"role": "user", "content": "Reply only OK."}],
                        "max_tokens": 16,
                    },
                    timeout=60,
                )
                if response.is_success:
                    return {**profile, "PROFILE": path.name}
                errors.append(f"{path.name}: HTTP {response.status_code}")
            except Exception as exc:
                errors.append(f"{path.name}: {type(exc).__name__}")
            if attempt + 1 < attempts:
                time.sleep(wait)
    raise RuntimeError(f"No model profile answered; stopping ({errors[-6:]})")


async def _run(cmd: list[str], log: Path, env: dict[str, str], cwd: Path) -> int:
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("ab") as out:
        process = await asyncio.create_subprocess_exec(
            *cmd, stdout=out, stderr=asyncio.subprocess.STDOUT, env=env, cwd=cwd
        )
        return await process.wait()


class Runner:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.results = args.results.resolve()
        self.base_env = {**os.environ, "TOKENIZERS_PARALLELISM": "false"}

    def memos_env(self, redis_db: int | None = None) -> dict[str, str]:
        env = {
            **self.base_env,
            "PYTHONPATH": f"{ROOT}:{ROOT / 'src'}",
            "MEMOS_BASE_PATH": str(self.results / ".memos"),
            "FRONTIER_PG_DSN": self.args.pg_dsn,
        }
        if redis_db is not None:
            env["FRONTIER_REDIS_URL"] = f"{self.args.redis}/{redis_db}"
        return env

    def task_dir(self, repeat: int, task: str) -> Path:
        return self.results / "runs" / f"r{repeat}" / task

    async def add(self, repeat: int, task: str, redis_db: int, slots: asyncio.Semaphore) -> None:
        out = self.task_dir(repeat, task) / "add"
        if (out / "add.json").exists():
            return
        if out.exists():
            shutil.rmtree(out)
        cmd = [
            self.args.memos_python,
            "-m",
            "evaluation.frontiermemory_e2e.add_task",
            "--manifest",
            str(self.args.manifests / f"{task}.json"),
            "--out",
            str(out),
            "--embedding-path",
            str(self.args.embedding_path),
        ]
        async with slots:
            began = time.monotonic()
            code = await _run(cmd, out.parent / "add.log", self.memos_env(redis_db), ROOT)
            print(
                f"add r{repeat} {task}: exit {code} in {time.monotonic() - began:.0f}s", flush=True
            )

    async def search(self, repeat: int, task: str) -> Path | None:
        folder = self.task_dir(repeat, task)
        if not (folder / "add" / "add.json").exists():
            return None
        cmd = [
            self.args.memos_python,
            "-m",
            "evaluation.frontiermemory_e2e.memory",
            "--add",
            str(folder / "add" / "add.json"),
            "--instruction",
            str(self.args.tasks / task / "instruction.md"),
            "--embedding-path",
            str(self.args.embedding_path),
            "--out",
            str(folder / "memory"),
        ]
        code = await _run(cmd, folder / "search.log", self.memos_env(), ROOT)
        memory = folder / "memory" / "MEMORY.md"
        return memory if code == 0 and memory.exists() else None

    async def trial(self, repeat: int, task: str, condition: str, memory: Path | None) -> None:
        folder = self.task_dir(repeat, task)
        summary_path = folder / f"{condition}.json"
        if summary_path.exists():
            return
        attempts = []
        for attempt in (1, 2):
            profile = await asyncio.to_thread(pick_profile, PROFILES)
            job = f"r{repeat}-{condition}-{task}-a{attempt}"
            jobs = self.args.jobs.resolve()
            if (jobs / job).exists():
                shutil.rmtree(jobs / job)
            cmd = [
                self.args.harbor,
                "run",
                "-p",
                str(self.args.tasks / task),
                "--agent-import-path",
                "evaluation.frontiermemory_e2e.agent:MemosTerminus2",
                "-m",
                f"openai/{profile['MODEL']}",
                "--ak",
                f"api_base={profile['OPENAI_API_BASE']}",
                "--ak",
                "record_terminal_session=false",
                "--agent-timeout-multiplier",
                f"{agent_timeout_multiplier(self.args.tasks / task, self.args.agent_timeout_sec):.6f}",
                "-e",
                "docker",
                "-o",
                str(jobs),
                "--job-name",
                job,
                "-y",
                "-q",
            ]
            if memory is not None:
                cmd += ["--ak", f"memory_file={memory}"]
            env = {
                **self.base_env,
                "PYTHONPATH": str(ROOT),
                "OPENAI_API_KEY": profile["OPENAI_API_KEY"],
                "DOCKER_HOST": self.args.docker_host,
            }
            began = time.monotonic()
            await _run(cmd, folder / f"{condition}.log", env, WORK)
            results = sorted((jobs / job).glob("*__*/result.json"))
            summary = (
                summarize_trial(json.loads(results[0].read_text()), results[0].parent)
                if results
                else {"exception": "NoTrialResult"}
            )
            summary |= {
                "condition": condition,
                "repeat": repeat,
                "task": task,
                "attempt": attempt,
                "job": job,
                "profile": profile["PROFILE"],
                "model": profile["MODEL"],
                "wall_seconds": round(time.monotonic() - began, 3),
            }
            attempts.append(summary)
            print(
                f"r{repeat} {condition} {task}: reward {summary.get('reward')} "
                f"exc {summary.get('exception')} in {summary['wall_seconds']:.0f}s",
                flush=True,
            )
            if summary.get("reward") is not None:
                break
        final = attempts[-1] | {"attempts": len(attempts), "retried": attempts[:-1]}
        summary_path.write_text(json.dumps(final, indent=2) + "\n")

    async def answer_task(self, repeat: int, task: str) -> None:
        folder = self.task_dir(repeat, task)
        folder.mkdir(parents=True, exist_ok=True)

        async def with_memory() -> None:
            memory = await self.search(repeat, task)
            if memory is None:
                (folder / "mem.json").write_text(
                    json.dumps(
                        {
                            "condition": "mem",
                            "task": task,
                            "repeat": repeat,
                            "exception": "NoMemory",
                        }
                    )
                    + "\n"
                )
                return
            await self.trial(repeat, task, "mem", memory)

        await asyncio.gather(self.trial(repeat, task, "nomem", None), with_memory())


async def _main(args: argparse.Namespace) -> None:
    runner = Runner(args)
    if args.phase == "resummarize":
        for path in sorted(runner.results.glob("runs/r*/*/*mem.json")):
            summary = json.loads(path.read_text())
            if not summary.get("job"):
                continue
            results = sorted((args.jobs.resolve() / summary["job"]).glob("*__*/result.json"))
            if results:
                fresh = summarize_trial(json.loads(results[0].read_text()), results[0].parent)
                path.write_text(json.dumps(summary | fresh, indent=2) + "\n")
        return
    if args.phase == "add":
        slots = asyncio.Semaphore(args.add_concurrency)
        pairs = [(r, t) for r in args.repeats for t in args.task]
        await asyncio.gather(
            *(runner.add(r, t, args.redis_first_db + i, slots) for i, (r, t) in enumerate(pairs))
        )
    else:
        for repeat in args.repeats:
            began = time.monotonic()
            await asyncio.gather(*(runner.answer_task(repeat, t) for t in args.task))
            print(f"repeat {repeat} answered in {time.monotonic() - began:.0f}s", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=["add", "answer", "resummarize"])
    parser.add_argument("--task", action="append", default=[])
    parser.add_argument("--repeats", type=int, nargs="+", default=[1, 2, 3])
    parser.add_argument(
        "--results", type=Path, default=ROOT / "evaluation/frontiermemory_e2e/results"
    )
    parser.add_argument(
        "--manifests", type=Path, default=ROOT / "evaluation/frontiermemory_e2e/results/manifests"
    )
    parser.add_argument("--tasks", type=Path, default=WORK / "fm-tasks-local")
    parser.add_argument("--jobs", type=Path, default=WORK / "e2e-jobs/main")
    parser.add_argument("--harbor", default=str(WORK / "harbor-venv/bin/harbor"))
    parser.add_argument("--memos-python", default=sys.executable)
    parser.add_argument("--embedding-path", type=Path, default=WORK / "run/minilm")
    parser.add_argument("--pg-dsn", default="postgresql://frontier@127.0.0.1:55449/frontier")
    parser.add_argument("--redis", default="redis://127.0.0.1:56490")
    parser.add_argument("--redis-first-db", type=int, default=30)
    parser.add_argument("--add-concurrency", type=int, default=24)
    parser.add_argument(
        "--agent-timeout-sec",
        type=float,
        default=900,
        help="Same agent time cap for every task and both conditions (keeps a run near 20 min)",
    )
    parser.add_argument(
        "--docker-host", default=f"unix://{Path.home()}/.colima/frontier-e2e/docker.sock"
    )
    asyncio.run(_main(parser.parse_args()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
