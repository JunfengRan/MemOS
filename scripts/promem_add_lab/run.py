"""Build a fixed MemOS revision and run isolated Add conformance suites."""

import argparse
import hashlib
import json
import os
import subprocess
import tempfile
import time
import uuid
import xml.etree.ElementTree as ET

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from urllib.request import urlopen

from review_coverage import coverage_report, diagram_coverage, junit_cases, reference_ddl


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BASELINE = "e6f2eaaad12e1fbfc32610523ec4597019351fb6"
LEGACY_BASELINE = "bf98a62b2723a1c53a6f8da49fe89a87dbeec2ed"
TESTS = ROOT / "tests/lab/promem_add"
HTTP_TESTS = ROOT / "tests/lab/promem_add_judge"
RESULTS = ROOT / ".lab-results/promem-add"
PRIVATE = Path.home() / ".local/share/memos-promem-add-verification/private"
PG_IMAGE = "memos-promem-add-pg17"
JUDGE_IMAGE = "memos-promem-add-judge"
GRAPH_IMAGE = "neo4j:5.26.6"
VECTOR_IMAGE = "qdrant/qdrant:v1.15.3"
PROVIDER_IMAGE = "public.ecr.aws/docker/library/python@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64"
TOKENIZER_REVISION = "607a30d783dfa663caf39e06633721c8d4cfcd7e"
DB_PASSWORD = "addlab-local-only"
DSN = f"postgresql://addlab:{DB_PASSWORD}@postgres:5432/addlab"
GRAPH_PASSWORD = "addlab-graph-local"
PROVIDER = "http://provider:8080/v1"
HEALTH = (
    "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/health', timeout=3).read()"
)
SPECS = (
    "standard/openmem_v1_add_message.md",
    "standard/MemOS 项目记忆PRD.md",
    "standard/存储接口确认.md",
    "standard/项目记忆队列.md",
    "review/算法部分表结构评审-修订版.md",
    "review/Add 算法实现评审.md",
    "review/drawio/Add 算法实现评审.drawio",
)
REVIEW_TABLES = "review/项目记忆MemOS表结构文档(评审版).md"
REVIEW_DIAGRAM = "review/drawio/Add 算法实现评审.drawio"
REVIEW_SPECS = (
    "review/Add 算法实现评审.md",
    "review/Add 算法实现设计.md",
    REVIEW_TABLES,
    REVIEW_DIAGRAM,
)


class LabError(Exception):
    """A prerequisite prevented execution."""


def read_junit(path: Path) -> dict[str, int] | None:
    if not path.is_file():
        return None
    root = ET.parse(path).getroot()
    suites = [root] if root.tag == "testsuite" else root.findall("testsuite")
    counts = {
        key: sum(int(suite.get(key, "0")) for suite in suites)
        for key in ("tests", "failures", "errors", "skipped")
    }
    if counts["tests"] == 0:
        return None
    return {
        "passed": counts["tests"] - counts["failures"] - counts["errors"] - counts["skipped"],
        "failed": counts["failures"],
        "errors": counts["errors"],
        "skipped": counts["skipped"],
    }


def git(*args: str) -> str:
    return subprocess.check_output(["git", "-C", str(ROOT), *args], text=True).strip()


def candidate_env() -> dict[str, str]:
    return {
        "HOME": "/tmp",
        "FILE_LOCAL_PATH": "/tmp/files",
        "MEMOS_ENABLED_PLUGINS": "project_memory",
        "PROJECT_MEMORY_STORE": "postgres",
        "PROJECT_MEMORY_DSN": DSN,
        "PROJECT_DB_HOST": "postgres",
        "PROJECT_DB_SCHEMA_NAME": "project_memory",
        "PROJECT_DB_AUTO_INIT": "true",
        "PROJECT_DB_PORT": "5432",
        "PROJECT_DB_USER": "addlab",
        "PROJECT_DB_PASSWORD": DB_PASSWORD,
        "PROJECT_DB_NAME": "addlab",
        "PROJECT_DB_DB_NAME": "addlab",
        "PROJECT_DB_DATABASE": "addlab",
        "PROJECT_MEMORY_SCHEMA": "project_memory",
        "PROJECT_MEMORY_NAIVE_TZ": "Asia/Shanghai",
        "OPENAI_API_BASE": PROVIDER,
        "OPENAI_BASE_URL": PROVIDER,
        "OPENAI_API_KEY": "synthetic-local-key",
        "MEMRADER_API_BASE": PROVIDER,
        "MEMRADER_API_KEY": "synthetic-local-key",
        "MEMREADER_GENERAL_MODEL": "lab-model",
        "MOS_CHAT_MODEL": "lab-model",
        "MEMRADER_MODEL": "lab-model",
        "IMAGE_PARSER_MODEL": "lab-model",
        "MOS_EMBEDDER_BACKEND": "universal_api",
        "MOS_EMBEDDER_API_BASE": PROVIDER,
        "MOS_EMBEDDER_API_KEY": "synthetic-local-key",
        "MOS_EMBEDDER_MODEL": "lab-embed",
        "EMBEDDING_DIMENSION": "1024",
        "MOS_RERANKER_BACKEND": "cosine_local",
        "MOS_FEEDBACK_RERANKER_BACKEND": "cosine_local",
        "NEO4J_BACKEND": "neo4j-community",
        "NEO4J_URI": "bolt://graph:7687",
        "NEO4J_PASSWORD": GRAPH_PASSWORD,
        "QDRANT_HOST": "vector",
        "QDRANT_PORT": "6333",
        "MEMSCHEDULER_USE_REDIS_QUEUE": "false",
        "ENABLE_CHAT_API": "false",
        "ENABLE_INTERNET": "false",
    }


def flags(values: dict[str, str]) -> list[str]:
    return [item for key, value in values.items() for item in ("--env", f"{key}={value}")]


def mount(source: Path, target: str, *, readonly: bool = True) -> list[str]:
    return [
        "--mount",
        f"type=bind,source={source},target={target}" + (",readonly" if readonly else ""),
    ]


def private_directory(path: Path) -> Path:
    directory = path.expanduser().resolve()
    if directory.is_relative_to(ROOT) or not (directory / "test_http_contract.py").is_file():
        raise LabError("The private case pack must exist outside the Git worktree")
    probe = subprocess.run(
        ["git", "-C", str(directory), "rev-parse", "--is-inside-work-tree"],
        capture_output=True,
        check=False,
        text=True,
    )
    if probe.stdout.strip() == "true" or directory.stat().st_mode & 0o077:
        raise LabError("Use a non-Git private case directory with mode 0700")
    return directory


class DockerLab:
    def __init__(self, docker: list[str], output: Path, timeout: int) -> None:
        self.docker = docker
        self.output = output
        self.timeout = timeout
        self.network = f"memos-add-{uuid.uuid4().hex[:10]}"
        self.containers: list[str] = []

    def call(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([*self.docker, *args], capture_output=True, text=True, check=False)

    def detached(self, alias: str, *args: str) -> str:
        name = f"{self.network}-{alias}"
        result = self.call(
            "run",
            "-d",
            "--pull=never",
            "--name",
            name,
            "--network",
            self.network,
            "--network-alias",
            alias,
            *args,
        )
        if result.returncode:
            (self.output / f"{alias}.start.log").write_text(result.stderr)
            raise LabError(f"Unable to start {alias}")
        self.containers.append(name)
        return name

    def wait(self, name: str, *probe: str) -> None:
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            if self.call("exec", name, *probe).returncode == 0:
                return
            if self.call("inspect", "-f", "{{.State.Running}}", name).stdout.strip() == "false":
                break
            time.sleep(1)
        raise LabError(f"Readiness failed for {name.rsplit('-', 1)[-1]}")

    def start(self, image: str, *, review: bool = False) -> None:
        if self.call("network", "create", "--internal", self.network).returncode:
            raise LabError("Cannot create an isolated Docker network")
        postgres = self.detached(
            "postgres",
            *flags(
                {
                    "POSTGRES_DB": "addlab",
                    "POSTGRES_USER": "addlab",
                    "POSTGRES_PASSWORD": DB_PASSWORD,
                }
            ),
            PG_IMAGE,
        )
        graph = self.detached(
            "graph", *flags({"NEO4J_AUTH": f"neo4j/{GRAPH_PASSWORD}"}), GRAPH_IMAGE
        )
        self.detached("vector", VECTOR_IMAGE)
        provider = self.detached(
            "provider",
            "--read-only",
            "--cap-drop=ALL",
            "--user",
            "65532:65532",
            *flags({"PROMEM_ADD_LAB_REVIEW": "1"} if review else {}),
            *mount(HERE / "fixture_provider.py", "/provider.py"),
            PROVIDER_IMAGE,
            "python",
            "/provider.py",
        )
        provider_health = "from urllib.request import urlopen; urlopen('http://127.0.0.1:8080/health', timeout=3).read()"
        self.wait(provider, "python", "-c", provider_health)
        vector_health = "from urllib.request import urlopen; urlopen('http://vector:6333/readyz', timeout=3).read()"
        self.wait(provider, "python", "-c", vector_health)
        self.wait(postgres, "pg_isready", "-h", "127.0.0.1", "-U", "addlab", "-d", "addlab")
        probe = "SELECT count(*) FROM pg_available_extensions WHERE name IN ('vector','btree_gist','zhparser')"
        result = self.call("exec", postgres, "psql", "-U", "addlab", "-d", "addlab", "-Atc", probe)
        if result.stdout.strip() != "3":
            raise LabError("Required PostgreSQL extensions unavailable")
        extension_setup = (
            "CREATE EXTENSION IF NOT EXISTS vector; "
            "CREATE EXTENSION IF NOT EXISTS btree_gist; "
            "CREATE EXTENSION IF NOT EXISTS zhparser"
        )
        result = self.call(
            "exec",
            postgres,
            "psql",
            "-U",
            "addlab",
            "-d",
            "addlab",
            "-v",
            "ON_ERROR_STOP=1",
            "-c",
            extension_setup,
        )
        if result.returncode:
            (self.output / "postgres.extensions.log").write_text(result.stderr)
            raise LabError("Could not enable PostgreSQL extensions")
        self.wait(graph, "cypher-shell", "-u", "neo4j", "-p", GRAPH_PASSWORD, "RETURN 1")
        candidate = self.detached(
            "candidate",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,nosuid,size=256m,mode=1777",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--user",
            "65532:65532",
            "--workdir",
            "/tmp",
            *flags(
                {
                    **candidate_env(),
                    **({"PROJECT_MEMORY_ENABLE_FLUSH": "true"} if review else {}),
                }
            ),
            image,
            "sh",
            "-c",
            'mkdir -p /tmp/files && exec uvicorn "$@"',
            "uvicorn",
            "memos.api.server_api:app",
            "--host",
            "0.0.0.0",
            "--port",
            "8000",
            "--no-access-log",
        )
        container = json.loads(self.call("inspect", candidate).stdout)[0]
        network = json.loads(self.call("network", "inspect", self.network).stdout)[0]
        if (
            any(entry["Type"] != "tmpfs" for entry in container["Mounts"])
            or container["HostConfig"]["PortBindings"]
            or not container["HostConfig"]["ReadonlyRootfs"]
            or list(container["NetworkSettings"]["Networks"]) != [self.network]
            or not network["Internal"]
        ):
            raise LabError("Candidate isolation check failed")
        self.wait(candidate, "python", "-c", HEALTH)

    def run_tests(
        self, suite: str, image: str, private: Path | None, *, contract: str = "legacy"
    ) -> dict:
        env = {
            "PROMEM_ADD_LAB_BASE_URL": "http://candidate:8000",
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        }
        if suite == "whitebox":
            env.update(
                candidate_env(),
                PROMEM_ADD_LAB="1",
                PROMEM_ADD_LAB_DSN=DSN,
                PROMEM_ADD_LAB_FAULT_PROVIDER="1",
            )
            binds = mount(TESTS, "/verification") + mount(self.output, "/results", readonly=False)
            targets = {
                "storage": ["/verification/test_storage_contract.py"],
                "stages": ["/verification/test_stage_contract.py"],
            }
            if contract == "review":
                env["PROMEM_ADD_LAB_REFERENCE_DDL"] = "/results/reference.sql"
                targets = {
                    "storage": [
                        "/verification/test_review_schema.py",
                        "/verification/test_review_queue.py",
                    ],
                    "stages": [
                        "/verification/test_review_accept.py",
                        "/verification/test_review_extract.py",
                        "/verification/test_review_topics.py",
                        "/verification/test_review_publish.py",
                        "/verification/test_review_add_lifecycle.py",
                    ],
                }
            report_dir = "/results"
        elif contract == "review":
            image = JUDGE_IMAGE
            env["PROMEM_ADD_LAB_HTTP_ONLY"] = "1"
            binds = mount(HTTP_TESTS, "/judge") + mount(self.output, "/results", readonly=False)
            targets = {"blackbox": ["/judge"]}
            report_dir = "/results"
        else:
            image = JUDGE_IMAGE
            if private is None:
                raise LabError("The legacy HTTP suite requires its sealed case pack")
            env["PROMEM_ADD_LAB_FEEDBACK_FILE"] = "/private/cases/results/feedback.json"
            binds = mount(private, "/private/cases")
            binds += mount(self.output, "/private/cases/results", readonly=False)
            targets = {"blackbox": ["/private/cases/test_http_contract.py"]}
            report_dir = "/private/cases/results"

        results = {}
        for group, paths in targets.items():
            candidate = f"{self.network}-candidate"
            test_container = f"{self.network}-test-{group}"
            if group == "storage" and self.call("pause", candidate).returncode:
                raise LabError("Could not pause candidate workers for queue validation")
            try:
                with (self.output / f"{group}.pytest.log").open("w") as log:
                    result = subprocess.run(
                        [
                            *self.docker,
                            "run",
                            "--rm",
                            "--name",
                            test_container,
                            "--pull=never",
                            "--network",
                            self.network,
                            "--read-only",
                            "--tmpfs",
                            "/tmp:rw,nosuid,size=128m,mode=1777",
                            "--cap-drop=ALL",
                            "--security-opt=no-new-privileges",
                            "--user",
                            f"{os.getuid()}:{os.getgid()}",
                            "--workdir",
                            "/tmp",
                            *flags(env),
                            *binds,
                            image,
                            "python",
                            "-m",
                            "pytest",
                            "-q",
                            "--tb=short" if contract == "review" else "--tb=no",
                            "-p",
                            "no:cacheprovider",
                            f"--junitxml={report_dir}/{group}.junit.xml",
                            *paths,
                        ],
                        stdout=log,
                        stderr=subprocess.STDOUT,
                        check=False,
                        timeout=600,
                    )
            finally:
                self.call("rm", "-fv", test_container)
                if group == "storage":
                    self.call("unpause", candidate)
            counts = read_junit(self.output / f"{group}.junit.xml")
            results[group] = {"exit_code": result.returncode, "counts": counts}
            if counts is None or result.returncode not in (0, 1):
                results[group]["blocked"] = (
                    "Pytest did not finish collecting and executing the suite"
                )
        return results

    def stop(self) -> None:
        for name in reversed(self.containers):
            alias = name.rsplit("-", 1)[-1]
            logs = self.call("logs", name)
            (self.output / f"{alias}.service.log").write_text(logs.stdout + logs.stderr)
            self.call("rm", "-fv", name)
        self.call("network", "rm", self.network)


def prepare_tokenizer(context: Path) -> None:
    hub = context / "lab-tokenizer-cache/hub"
    base = hub / "models--gpt2"
    snapshot = base / "snapshots" / TOKENIZER_REVISION
    snapshot.mkdir(parents=True, exist_ok=True)
    (base / "refs").mkdir(exist_ok=True)
    (base / "refs/main").write_text(TOKENIZER_REVISION)
    url = f"https://huggingface.co/openai-community/gpt2/resolve/{TOKENIZER_REVISION}"

    def fetch(filename: str) -> None:
        with urlopen(f"{url}/{filename}", timeout=30) as response:
            (snapshot / filename).write_bytes(response.read())

    files = ("config.json", "merges.txt", "tokenizer.json", "tokenizer_config.json", "vocab.json")
    try:
        with ThreadPoolExecutor() as executor:
            list(executor.map(fetch, files))
    except OSError as error:
        raise LabError("Could not obtain the pinned tokenizer files") from error
    alias = hub / "models--openai-community--gpt2"
    if not alias.is_symlink():
        alias.symlink_to(base.name, target_is_directory=True)


def build_images(docker: list[str], revision: str, output: Path) -> str:
    image = f"memos-promem-add-{revision[:8]}"
    with tempfile.TemporaryDirectory(prefix="memos-add-build-") as directory:
        files = ["src", "pyproject.toml", "README.md", "LICENSE", "docker/requirements.txt"]
        with subprocess.Popen(
            ["git", "-C", str(ROOT), "archive", revision, *files], stdout=subprocess.PIPE
        ) as archive:
            extract = subprocess.run(
                ["tar", "-x", "-C", directory], stdin=archive.stdout, check=False
            )
            if archive.wait() or extract.returncode:
                raise LabError("Could not archive candidate build inputs")
        prepare_tokenizer(Path(directory))
        for kind, name, source in (
            ("candidate", image, directory),
            ("postgres", PG_IMAGE, str(HERE)),
        ):
            with (output / f"{kind}.build.log").open("w") as log:
                result = subprocess.run(
                    [
                        *docker,
                        "build",
                        "--progress=plain",
                        "-f",
                        str(HERE / f"{kind}.Dockerfile"),
                        "-t",
                        name,
                        source,
                    ],
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    check=False,
                )
            if result.returncode:
                raise LabError(f"Could not build {kind} image")
    return image


def spec_hashes(directory: Path, specs: tuple[str, ...] = SPECS) -> dict[str, str]:
    return {
        name: hashlib.sha256((directory / name).read_bytes()).hexdigest()
        for name in specs
        if (directory / name).is_file()
    }


def outcome(report: dict) -> int:
    suites = report["suites"].values()
    groups = [status for suite in suites for status in suite.get("groups", {}).values()]
    if report.get("blocked") or any("blocked" in status for status in [*suites, *groups]):
        return 2
    if any(status["counts"]["skipped"] or status["counts"]["errors"] for status in groups):
        return 2
    return int(any(status["exit_code"] != 0 for status in groups))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision")
    parser.add_argument("--contract", choices=("review", "legacy"), default="review")
    parser.add_argument("--context", default="colima-add-verify")
    parser.add_argument("--suite", choices=("whitebox", "blackbox", "all"), default="all")
    parser.add_argument("--private-cases", type=Path)
    parser.add_argument("--spec-dir", type=Path, default=Path.home() / "design-docs")
    parser.add_argument("--startup-timeout", type=int, default=90)
    parser.add_argument(
        "--reuse-images", action="store_true", help="Use images built for this revision"
    )
    args = parser.parse_args()
    if args.private_cases and args.contract != "legacy":
        parser.error("--private-cases applies only to --contract legacy")
    os.umask(0o077)
    review = args.contract == "review"
    target = args.revision or (BASELINE if review else LEGACY_BASELINE)
    revision = git("rev-parse", "--verify", "--end-of-options", f"{target}^{{commit}}")
    run_id = f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:8]}"
    output = RESULTS / run_id
    output.mkdir(parents=True)
    report = {
        "revision": revision,
        "harness": git("rev-parse", "HEAD"),
        "run_id": run_id,
        "docker_context": args.context,
        "contract": args.contract,
        "spec_sha256": spec_hashes(args.spec_dir, REVIEW_SPECS if review else SPECS),
        "suites": {},
    }
    suites = ("whitebox", "blackbox") if args.suite == "all" else (args.suite,)
    docker = ["docker", "--context", args.context]
    pinned = None
    try:
        ddl = None
        diagram = None
        if review:
            missing = sorted(set(REVIEW_SPECS) - report["spec_sha256"].keys())
            if missing:
                raise LabError(f"Missing review specifications: {', '.join(missing)}")
            if "whitebox" in suites:
                table_bytes = (args.spec_dir / REVIEW_TABLES).read_bytes()
                if hashlib.sha256(table_bytes).hexdigest() != report["spec_sha256"][REVIEW_TABLES]:
                    raise LabError("Table review changed while snapshotting specifications")
                diagram = (args.spec_dir / REVIEW_DIAGRAM).read_bytes()
                if hashlib.sha256(diagram).hexdigest() != report["spec_sha256"][REVIEW_DIAGRAM]:
                    raise LabError("Review diagram changed while snapshotting specifications")
                try:
                    ddl = reference_ddl(table_bytes.decode())
                except (UnicodeError, ValueError) as error:
                    raise LabError(f"Cannot read reviewed DDL: {error}") from error
        private = (
            private_directory(args.private_cases or PRIVATE)
            if not review and "blackbox" in suites
            else None
        )
        image = (
            f"memos-promem-add-{revision[:8]}"
            if args.reuse_images
            else build_images(docker, revision, output)
        )
        image_names = [image, PG_IMAGE, GRAPH_IMAGE, VECTOR_IMAGE, PROVIDER_IMAGE]
        if "blackbox" in suites:
            image_names.append(JUDGE_IMAGE)
        report["images"] = {}
        for name in image_names:
            observed = subprocess.run(
                [*docker, "image", "inspect", "--format", "{{.Id}}", name],
                capture_output=True,
                text=True,
                check=False,
            )
            if observed.returncode:
                raise LabError(f"Required image is unavailable: {name}")
            report["images"][name] = observed.stdout.strip()
        pinned = f"{image}:run-{run_id.lower()}"
        result = subprocess.run(
            [*docker, "image", "tag", report["images"][image], pinned],
            capture_output=True,
            check=False,
        )
        if result.returncode:
            raise LabError("Could not pin the candidate image for this run")
        for suite in suites:
            artifacts = (
                output / suite
                if private is None or suite == "whitebox"
                else private / "results" / run_id
            )
            artifacts.mkdir(parents=True)
            lab = DockerLab(docker, artifacts, args.startup_timeout)
            status = {}
            try:
                if ddl is not None and suite == "whitebox":
                    (artifacts / "reference.sql").write_text(ddl)
                lab.start(pinned, review=review)
                status["groups"] = lab.run_tests(suite, pinned, private, contract=args.contract)
                if review:
                    directory = TESTS if suite == "whitebox" else HTTP_TESTS
                    coverage = coverage_report(
                        list(directory.glob("coverage_*.json")),
                        junit_cases(list(artifacts.glob("*.junit.xml"))),
                        require_figures=suite == "whitebox",
                    )
                    if diagram is not None and suite == "whitebox":
                        flow = diagram_coverage(
                            diagram, list(TESTS.glob("edges_*.json")), coverage["branches"]
                        )
                        coverage["diagram"] = flow
                        status["diagram_counts"] = flow["counts"]
                        if flow["counts"]["not_run"] or flow["stale_mappings"]:
                            status["blocked"] = "Some review decision exits have no current probe"
                    (artifacts / "coverage.json").write_text(
                        json.dumps(coverage, ensure_ascii=False, indent=2) + "\n"
                    )
                    status["branch_counts"] = coverage["counts"]
                    if coverage["counts"]["not_run"] or coverage["missing_figures"]:
                        status["blocked"] = "Some required review branches have no recorded result"
            except LabError as error:
                status["blocked"] = str(error)
            except subprocess.TimeoutExpired:
                status["blocked"] = "Test deadline exceeded"
            except (OSError, ValueError, KeyError, TypeError, ET.ParseError) as error:
                status["blocked"] = f"Could not read runtime or test metadata: {error}"
            finally:
                lab.stop()
                report["suites"][suite] = status
    except LabError as error:
        report["blocked"] = str(error)
    finally:
        if pinned is not None:
            subprocess.run([*docker, "image", "rm", pinned], capture_output=True, check=False)
    (output / "summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(output)
    public_summary = {"suites": report["suites"]}
    if "blocked" in report:
        public_summary["blocked"] = report["blocked"]
    print(json.dumps(public_summary, ensure_ascii=False))
    return outcome(report)


if __name__ == "__main__":
    raise SystemExit(main())
