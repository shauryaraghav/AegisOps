import asyncio
import logging
import os
import re
import shutil
import uuid
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple, TypedDict
from urllib.parse import urlparse

import docker
from docker.errors import BuildError, ContainerError, DockerException
from git import Repo
from github import Github
from langgraph.graph import END, StateGraph

from agent.llm import AegisLLMClient
from config import Settings
from models import StatusEvent, utc_now_iso
from store import StateStore

logger = logging.getLogger("aegis.graph")

SENSITIVE_ENV_MARKERS = ("KEY", "TOKEN", "SECRET", "PASSWORD", "PASS", "AUTH", "CREDENTIAL")
STACK_TRACE_FILE_RE = re.compile(r'File "([^"]+)", line (\d+)')


class AgentState(TypedDict, total=False):
    incident_id: str
    container_id: str
    container_name: str
    container_workdir: str
    repo_url: str
    error_logs: str
    container_metadata: Dict[str, Any]
    sandbox_dir: str
    relevant_files: Dict[str, str]
    test_files: Dict[str, str]
    root_cause_analysis: Dict[str, Any]
    proposed_patch: str
    patched_files: Dict[str, str]
    test_output: str
    tests_passed: bool
    retry_count: int
    pr_url: str
    branch_name: str
    dry_run: bool
    status_events: List[Dict[str, Any]]


EventBroadcastFn = Callable[[str, Dict[str, Any]], Awaitable[None]]


def _redact_metadata(metadata: Dict[str, Any]) -> Dict[str, Any]:
    sanitized: Dict[str, Any] = {}
    for key, value in metadata.items():
        if key == "env" and isinstance(value, dict):
            safe_env: Dict[str, str] = {}
            for env_key, env_val in value.items():
                upper_key = str(env_key).upper()
                is_sensitive = False
                for marker in SENSITIVE_ENV_MARKERS:
                    if marker in upper_key:
                        is_sensitive = True
                        break
                if is_sensitive:
                    safe_env[str(env_key)] = "***REDACTED***"
                else:
                    safe_env[str(env_key)] = str(env_val)
            sanitized["env"] = safe_env
        else:
            sanitized[key] = value
    return sanitized


def _parse_traceback_locations(error_logs: str) -> List[Tuple[str, int]]:
    locations: List[Tuple[str, int]] = []
    for match in STACK_TRACE_FILE_RE.finditer(error_logs):
        raw_path = match.group(1)
        try:
            line_no = int(match.group(2))
        except ValueError:
            line_no = 0
        locations.append((raw_path, line_no))
    return locations


def _map_container_path_to_repo(
    raw_path: str,
    sandbox_path: Path,
    container_workdir: str,
) -> Optional[str]:
    normalized = raw_path.replace("\\", "/")
    workdir_norm = container_workdir.replace("\\", "/").rstrip("/")
    if workdir_norm and normalized.startswith(workdir_norm + "/"):
        rel = normalized[len(workdir_norm) + 1 :]
        candidate = sandbox_path / rel
        if candidate.is_file():
            return rel

    parts = [p for p in normalized.split("/") if p]
    for index in range(len(parts)):
        subpath = "/".join(parts[index:])
        candidate = sandbox_path / subpath
        if candidate.is_file():
            return subpath
    return None


def _is_remote_git_url(repo_url: str) -> bool:
    lowered = repo_url.lower()
    if lowered.startswith("http://") or lowered.startswith("https://"):
        return True
    if lowered.startswith("git@") or lowered.startswith("ssh://"):
        return True
    if lowered.startswith("file://"):
        return True
    return False


def _prepare_sandbox_repo(repo_url: str, sandbox_dir: str, incident_id: str) -> Repo:
    sandbox_path = Path(sandbox_dir)
    if sandbox_path.exists():
        shutil.rmtree(sandbox_path)
    sandbox_path.parent.mkdir(parents=True, exist_ok=True)

    if _is_remote_git_url(repo_url):
        repo = Repo.clone_from(repo_url, sandbox_dir)
    else:
        source_path = Path(repo_url)
        if not source_path.exists():
            raise FileNotFoundError(f"Repository path not found: {repo_url}")

        def _ignore_artifacts(directory: str, names: List[str]) -> List[str]:
            ignored: List[str] = []
            for item in names:
                if item in ("__pycache__", ".pytest_cache", "node_modules", ".venv", "venv", ".git"):
                    ignored.append(item)
            return ignored

        shutil.copytree(source_path, sandbox_path, ignore=_ignore_artifacts)
        repo = Repo.init(sandbox_dir)

    with repo.config_writer() as config:
        config.set_value("user", "name", "AegisOps Bot")
        config.set_value("user", "email", "aegisops@autonomous.local")

    if not repo.head.is_valid():
        repo.git.add(A=True)
        repo.index.commit(f"chore: baseline snapshot for incident {incident_id}")

    return repo


def _collect_repo_files(
    sandbox_path: Path,
    error_logs: str,
    container_workdir: str,
) -> Tuple[Dict[str, str], Dict[str, str]]:
    relevant_files: Dict[str, str] = {}
    test_files: Dict[str, str] = {}

    locations = _parse_traceback_locations(error_logs)
    for raw_path, _line_no in locations:
        if "site-packages" in raw_path or "/usr/local/lib" in raw_path:
            continue
        mapped = _map_container_path_to_repo(raw_path, sandbox_path, container_workdir)
        if mapped is not None:
            file_path = sandbox_path / mapped
            relevant_files[mapped] = file_path.read_text(encoding="utf-8", errors="replace")

    for path in sandbox_path.rglob("*.py"):
        if any(part in (".git", "__pycache__", ".pytest_cache", "venv", ".venv") for part in path.parts):
            continue
        rel = path.relative_to(sandbox_path).as_posix()
        is_test = path.name.startswith("test_") or path.name.endswith("_test.py") or "tests/" in rel
        content = path.read_text(encoding="utf-8", errors="replace")
        if is_test:
            test_files[rel] = content
        elif not relevant_files:
            relevant_files[rel] = content

    return relevant_files, test_files


def _safe_write_sandbox_file(sandbox_dir: str, rel_path: str, content: str) -> None:
    sandbox_root = Path(sandbox_dir).resolve()
    target = (sandbox_root / rel_path).resolve()
    if sandbox_root not in target.parents and target != sandbox_root:
        raise ValueError(f"Unsafe path traversal attempt: {rel_path}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def _extract_github_slug(repo_url: str, configured_repo: str) -> str:
    if configured_repo:
        return configured_repo
    parsed = urlparse(repo_url)
    path = parsed.path.strip("/")
    if path.endswith(".git"):
        path = path[:-4]
    if repo_url.startswith("git@") and ":" in repo_url:
        after_colon = repo_url.split(":", 1)[1]
        if after_colon.endswith(".git"):
            after_colon = after_colon[:-4]
        return after_colon
    return path


def _run_docker_sandbox_verification(
    sandbox_dir: str,
    incident_id: str,
    retry_count: int,
    cpu_quota: int,
    mem_limit: str,
) -> Tuple[bool, str]:
    sandbox_path = Path(sandbox_dir)
    dockerfile_path = sandbox_path / "Dockerfile"
    cleanup_synthetic_dockerfile = False
    if not dockerfile_path.is_file():
        dockerfile_path.write_text(
            "FROM python:3.12-slim\n"
            "WORKDIR /app\n"
            "COPY . .\n"
            "RUN pip install --no-cache-dir pytest\n",
            encoding="utf-8",
        )
        cleanup_synthetic_dockerfile = True

    image_tag = f"aegis-sandbox-{incident_id.lower()}:attempt-{retry_count}"
    client = docker.from_env()
    container = None
    output_sections: List[str] = []

    try:
        image, build_logs = client.images.build(
            path=sandbox_dir,
            tag=image_tag,
            rm=True,
            forcerm=True,
        )
        for chunk in build_logs:
            stream_line = chunk.get("stream")
            if isinstance(stream_line, str) and stream_line.strip():
                output_sections.append(stream_line.rstrip())

        verification_script = (
            "set -e\n"
            "echo '=== [1/2] Running pytest suite inside isolated sandbox (--network=none) ==='\n"
            "pytest -v\n"
            "echo '=== [2/2] Running FastAPI app smoke check ==='\n"
            "python -c \"import importlib.util; "
            "spec = importlib.util.find_spec('app'); "
            "assert spec is not None, 'app module not found'; "
            "from fastapi.testclient import TestClient; "
            "from app import app; "
            "res = TestClient(app).get('/health'); "
            "assert res.status_code == 200, f'Health check failed: {res.status_code}'; "
            "print('Smoke test passed:', res.json())\"\n"
        )

        container = client.containers.run(
            image=image.id,
            command=["sh", "-c", verification_script],
            network_mode="none",
            cpu_quota=cpu_quota,
            mem_limit=mem_limit,
            detach=True,
        )
        wait_result = container.wait(timeout=120)
        exit_code = int(wait_result.get("StatusCode", 1))
        logs_bytes = container.logs(stdout=True, stderr=True)
        logs_text = logs_bytes.decode("utf-8", errors="replace")
        output_sections.append(logs_text.strip())

        passed = exit_code == 0
        return passed, "\n".join(output_sections)
    except (BuildError, ContainerError, DockerException) as exc:
        output_sections.append(f"Sandbox Docker error: {exc}")
        return False, "\n".join(output_sections)
    finally:
        if container is not None:
            try:
                container.remove(force=True)
            except DockerException:
                pass
        try:
            client.images.remove(image=image_tag, force=True)
        except DockerException:
            pass
        if cleanup_synthetic_dockerfile and dockerfile_path.exists():
            dockerfile_path.unlink()


class AegisPipelineRunner:
    def __init__(
        self,
        settings: Settings,
        store: StateStore,
        broadcast: EventBroadcastFn,
    ) -> None:
        self.settings = settings
        self.store = store
        self.broadcast = broadcast
        self.llm = AegisLLMClient(settings)
        self.graph = build_aegis_graph(self)

    async def emit_event(
        self,
        incident_id: str,
        node: str,
        stage: str,
        level: str,
        message: str,
        *,
        status: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        relevant_files: Optional[Dict[str, str]] = None,
        root_cause_analysis: Optional[Dict[str, Any]] = None,
        proposed_patch: Optional[str] = None,
        patched_files: Optional[Dict[str, str]] = None,
        test_output: Optional[str] = None,
        retry_count: Optional[int] = None,
        pr_url: Optional[str] = None,
        branch_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        meta_payload: Dict[str, Any] = {}
        if metadata is not None:
            meta_payload = metadata

        event = StatusEvent(
            id=uuid.uuid4().hex[:10],
            timestamp=utc_now_iso(),
            node=node,
            stage=stage,
            level=level,
            message=message,
            metadata=meta_payload,
        )

        updated_record = await self.store.update_incident(
            incident_id,
            status=status,
            current_node=node,
            relevant_files=relevant_files,
            root_cause_analysis=root_cause_analysis,
            proposed_patch=proposed_patch,
            patched_files=patched_files,
            test_output=test_output,
            retry_count=retry_count,
            pr_url=pr_url,
            branch_name=branch_name,
            event=event,
        )

        incident_payload: Optional[Dict[str, Any]] = None
        if updated_record is not None:
            incident_payload = updated_record.model_dump()

        await self.broadcast(
            "pipeline_event",
            {
                "incident_id": incident_id,
                "event": event.model_dump(),
                "incident": incident_payload,
            },
        )
        return event.model_dump()

    async def run_incident(self, initial_state: AgentState) -> AgentState:
        incident_id = initial_state["incident_id"]
        await self.emit_event(
            incident_id,
            node="log_watcher",
            stage="started",
            level="warning",
            message=f"Crash detected in container '{initial_state.get('container_name', '')}'. Launching AegisOps workflow.",
            status="running",
        )
        try:
            final_state = await self.graph.ainvoke(initial_state)
            return final_state
        except Exception as exc:
            logger.exception("AegisOps pipeline failed for incident %s", incident_id)
            await self.emit_event(
                incident_id,
                node="escalate_failure",
                stage="failed",
                level="error",
                message=f"Workflow aborted with unexpected error: {exc}",
                status="failed",
            )
            raise

    async def retrieve_context(self, state: AgentState) -> AgentState:
        incident_id = state["incident_id"]
        repo_url = state["repo_url"]
        error_logs = state["error_logs"]
        workdir = state.get("container_workdir", "/app")
        sandbox_dir = os.path.join(self.settings.sandbox_base_dir, incident_id)

        await self.emit_event(
            incident_id,
            node="retrieve_context",
            stage="started",
            level="info",
            message=f"Cloning/copying '{repo_url}' into isolated sandbox '{sandbox_dir}'.",
        )

        await asyncio.to_thread(_prepare_sandbox_repo, repo_url, sandbox_dir, incident_id)
        sandbox_path = Path(sandbox_dir)
        relevant_files, test_files = await asyncio.to_thread(
            _collect_repo_files, sandbox_path, error_logs, workdir
        )

        locations = _parse_traceback_locations(error_logs)
        event_record = await self.emit_event(
            incident_id,
            node="retrieve_context",
            stage="completed",
            level="success",
            message=(
                f"Extracted {len(relevant_files)} source file(s) and {len(test_files)} test file(s) "
                f"from {len(locations)} stack frame(s)."
            ),
            metadata={
                "sandbox_dir": sandbox_dir,
                "source_files": list(relevant_files.keys()),
                "test_files": list(test_files.keys()),
            },
            relevant_files=relevant_files,
        )

        events = list(state.get("status_events", []))
        events.append(event_record)

        return {
            **state,
            "sandbox_dir": sandbox_dir,
            "relevant_files": relevant_files,
            "test_files": test_files,
            "status_events": events,
        }

    async def diagnose_root_cause(self, state: AgentState) -> AgentState:
        incident_id = state["incident_id"]
        await self.emit_event(
            incident_id,
            node="diagnose_root_cause",
            stage="started",
            level="info",
            message=f"Debugger Agent ({self.llm.provider_label}) analyzing traceback and container metadata.",
        )

        redacted_meta = _redact_metadata(state.get("container_metadata", {}))
        rca = await self.llm.diagnose_root_cause(
            error_logs=state["error_logs"],
            container_metadata=redacted_meta,
            relevant_files=state.get("relevant_files", {}),
        )

        event_record = await self.emit_event(
            incident_id,
            node="diagnose_root_cause",
            stage="completed",
            level="success",
            message=f"[{rca.get('severity', 'high').upper()}] {rca.get('root_cause', '')}",
            metadata={"root_cause_analysis": rca},
            root_cause_analysis=rca,
        )

        events = list(state.get("status_events", []))
        events.append(event_record)

        return {
            **state,
            "root_cause_analysis": rca,
            "status_events": events,
        }

    async def generate_patch(self, state: AgentState) -> AgentState:
        incident_id = state["incident_id"]
        retry_count = state.get("retry_count", 0)
        sandbox_dir = state["sandbox_dir"]

        attempt_label = ""
        if retry_count > 0:
            attempt_label = f" (retry {retry_count}/3)"
        await self.emit_event(
            incident_id,
            node="generate_patch",
            stage="started",
            level="info",
            message=f"Patch Writer Agent drafting code fix{attempt_label}.",
        )

        patched_files = await self.llm.generate_patches(
            error_logs=state["error_logs"],
            root_cause_analysis=state.get("root_cause_analysis", {}),
            relevant_files=state.get("relevant_files", {}),
            test_files=state.get("test_files", {}),
            test_output=state.get("test_output", ""),
            retry_count=retry_count,
        )

        def _apply_and_diff() -> str:
            for rel_path, new_content in patched_files.items():
                _safe_write_sandbox_file(sandbox_dir, rel_path, new_content)
            repo = Repo(sandbox_dir)
            return repo.git.diff("HEAD")

        diff_text = await asyncio.to_thread(_apply_and_diff)

        event_record = await self.emit_event(
            incident_id,
            node="generate_patch",
            stage="completed",
            level="success",
            message=f"Generated patch touching {len(patched_files)} file(s) ({len(diff_text.splitlines())} diff lines).",
            metadata={"patched_files": list(patched_files.keys())},
            proposed_patch=diff_text,
            patched_files=patched_files,
        )

        events = list(state.get("status_events", []))
        events.append(event_record)

        return {
            **state,
            "proposed_patch": diff_text,
            "patched_files": patched_files,
            "status_events": events,
        }

    async def verify_in_sandbox(self, state: AgentState) -> AgentState:
        incident_id = state["incident_id"]
        sandbox_dir = state["sandbox_dir"]
        current_retry = state.get("retry_count", 0)

        await self.emit_event(
            incident_id,
            node="verify_in_sandbox",
            stage="started",
            level="info",
            message=(
                f"Building ephemeral Docker image and running pytest + smoke test "
                f"(--network=none, mem={self.settings.sandbox_mem_limit})."
            ),
        )

        passed, output_log = await asyncio.to_thread(
            _run_docker_sandbox_verification,
            sandbox_dir,
            incident_id,
            current_retry,
            self.settings.sandbox_cpu_quota,
            self.settings.sandbox_mem_limit,
        )

        next_retry = current_retry
        level = "success"
        summary = "Sandbox verification PASSED: pytest suite and smoke check succeeded."
        if not passed:
            next_retry = current_retry + 1
            level = "warning"
            summary = f"Sandbox verification FAILED (attempt {next_retry}/3)."

        event_record = await self.emit_event(
            incident_id,
            node="verify_in_sandbox",
            stage="completed",
            level=level,
            message=summary,
            metadata={"tests_passed": passed, "retry_count": next_retry},
            test_output=output_log,
            retry_count=next_retry,
        )

        events = list(state.get("status_events", []))
        events.append(event_record)

        return {
            **state,
            "tests_passed": passed,
            "test_output": output_log,
            "retry_count": next_retry,
            "status_events": events,
        }

    async def create_github_pr(self, state: AgentState) -> AgentState:
        incident_id = state["incident_id"]
        sandbox_dir = state["sandbox_dir"]
        branch_name = f"aegis/fix-{incident_id}"
        rca = state.get("root_cause_analysis", {})
        diff_text = state.get("proposed_patch", "")
        test_output = state.get("test_output", "")

        await self.emit_event(
            incident_id,
            node="create_github_pr",
            stage="started",
            level="info",
            message=f"Committing verified fix to branch '{branch_name}'.",
            branch_name=branch_name,
        )

        def _commit_local_branch() -> None:
            repo = Repo(sandbox_dir)
            if branch_name in repo.heads:
                branch_ref = repo.heads[branch_name]
            else:
                branch_ref = repo.create_head(branch_name)
            branch_ref.checkout()
            repo.git.add(A=True)
            if repo.is_dirty(untracked_files=True):
                repo.index.commit(
                    f"fix(aegisops): resolve {incident_id} - {rca.get('root_cause', 'runtime crash')[:72]}"
                )

        await asyncio.to_thread(_commit_local_branch)

        pr_url = f"local://branch/{branch_name}"
        mode_note = "DRY_RUN local git mode (no external push)"

        if not self.settings.dry_run and self.settings.github_token:
            repo_slug = _extract_github_slug(state["repo_url"], self.settings.github_repo)
            if repo_slug and "/" in repo_slug:
                def _push_and_open_pr() -> str:
                    repo = Repo(sandbox_dir)
                    auth_remote_url = (
                        f"https://x-access-token:{self.settings.github_token}"
                        f"@github.com/{repo_slug}.git"
                    )
                    if "aegis_origin" in [r.name for r in repo.remotes]:
                        remote = repo.remote("aegis_origin")
                        remote.set_url(auth_remote_url)
                    else:
                        remote = repo.create_remote("aegis_origin", auth_remote_url)
                    remote.push(refspec=f"{branch_name}:{branch_name}", force=True)

                    gh = Github(self.settings.github_token)
                    gh_repo = gh.get_repo(repo_slug)
                    pr_body = (
                        f"## AegisOps Autonomous Self-Healing RCA Report\n\n"
                        f"- **Incident ID:** `{incident_id}`\n"
                        f"- **Container:** `{state.get('container_name', '')}` (`{state['container_id'][:12]}`)\n"
                        f"- **Severity:** `{rca.get('severity', 'high')}`\n\n"
                        f"### Root Cause Analysis\n{rca.get('root_cause', '')}\n\n"
                        f"### Fix Strategy\n{rca.get('fix_strategy', '')}\n\n"
                        f"### Crash Stack Trace\n```text\n{state['error_logs'][-3000:]}\n```\n\n"
                        f"### Verified Patch (`git diff`)\n```diff\n{diff_text}\n```\n\n"
                        f"### Isolated Sandbox Test Results\n```text\n{test_output[-3000:]}\n```\n"
                    )
                    pr = gh_repo.create_pull(
                        title=f"[AegisOps] Fix {incident_id}: {rca.get('root_cause', 'Runtime crash')[:65]}",
                        body=pr_body,
                        head=branch_name,
                        base=self.settings.github_base_branch,
                    )
                    return pr.html_url

                pr_url = await asyncio.to_thread(_push_and_open_pr)
                mode_note = "GitHub Pull Request opened"

        event_record = await self.emit_event(
            incident_id,
            node="create_github_pr",
            stage="completed",
            level="success",
            message=f"{mode_note}: {pr_url}",
            status="resolved",
            pr_url=pr_url,
            branch_name=branch_name,
        )

        events = list(state.get("status_events", []))
        events.append(event_record)

        return {
            **state,
            "pr_url": pr_url,
            "branch_name": branch_name,
            "status_events": events,
        }

    async def escalate_failure(self, state: AgentState) -> AgentState:
        incident_id = state["incident_id"]
        retry_count = state.get("retry_count", 3)

        event_record = await self.emit_event(
            incident_id,
            node="escalate_failure",
            stage="completed",
            level="error",
            message=(
                f"Escalating incident {incident_id}: sandbox verification failed after "
                f"{retry_count} autonomous repair attempt(s). Human review required."
            ),
            status="escalated",
        )

        events = list(state.get("status_events", []))
        events.append(event_record)

        return {
            **state,
            "status_events": events,
        }


def route_after_verification(state: AgentState) -> str:
    if state.get("tests_passed", False):
        return "create_github_pr"
    if state.get("retry_count", 0) < 3:
        return "generate_patch"
    return "escalate_failure"


def build_aegis_graph(runner: AegisPipelineRunner):
    workflow = StateGraph(AgentState)

    workflow.add_node("retrieve_context", runner.retrieve_context)
    workflow.add_node("diagnose_root_cause", runner.diagnose_root_cause)
    workflow.add_node("generate_patch", runner.generate_patch)
    workflow.add_node("verify_in_sandbox", runner.verify_in_sandbox)
    workflow.add_node("create_github_pr", runner.create_github_pr)
    workflow.add_node("escalate_failure", runner.escalate_failure)

    workflow.set_entry_point("retrieve_context")
    workflow.add_edge("retrieve_context", "diagnose_root_cause")
    workflow.add_edge("diagnose_root_cause", "generate_patch")
    workflow.add_edge("generate_patch", "verify_in_sandbox")
    workflow.add_conditional_edges(
        "verify_in_sandbox",
        route_after_verification,
        {
            "create_github_pr": "create_github_pr",
            "generate_patch": "generate_patch",
            "escalate_failure": "escalate_failure",
        },
    )
    workflow.add_edge("create_github_pr", END)
    workflow.add_edge("escalate_failure", END)

    return workflow.compile()
