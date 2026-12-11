import asyncio
import hashlib
import logging
import os
import re
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Tuple

import docker
from docker.errors import DockerException
from docker.models.containers import Container

from agent.graph import AgentState, AegisPipelineRunner
from config import Settings
from models import ContainerInfo, IncidentRecord, utc_now_iso
from store import StateStore
from ws_manager import WebSocketManager

logger = logging.getLogger("aegis.watcher")

TRACEBACK_START_RE = re.compile(r"Traceback \(most recent call last\):")
EXCEPTION_END_RE = re.compile(
    r"^[A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception|Fault|Interrupt|Exit)(?::.*)?$"
)
CRITICAL_LOG_RE = re.compile(
    r"(?:\b(?:CRITICAL|FATAL)\b|Unhandled exception|Segmentation fault|Out of memory|MemoryError)",
    re.IGNORECASE,
)


class CrashDetector:
    """Buffers container logs and detects Python tracebacks or critical failures."""

    def __init__(self, buffer_size: int = 100) -> None:
        self.buffer: Deque[str] = deque(maxlen=buffer_size)
        self._in_traceback = False
        self._traceback_lines: List[str] = []

    def feed_line(self, raw_line: str) -> Optional[Tuple[str, str]]:
        line = raw_line.rstrip("\r\n")
        if not line:
            if self._in_traceback and self._traceback_lines:
                return self._flush_traceback("Unhandled Python Traceback")
            return None

        self.buffer.append(line)

        if TRACEBACK_START_RE.search(line) is not None:
            self._in_traceback = True
            self._traceback_lines = [line]
            return None

        if self._in_traceback:
            self._traceback_lines.append(line)
            if EXCEPTION_END_RE.match(line.strip()) is not None and not line.startswith(" "):
                return self._flush_traceback(f"Unhandled Exception: {line.strip()}")
            if len(self._traceback_lines) >= 45:
                return self._flush_traceback("Unhandled Python Traceback")
            return None

        if CRITICAL_LOG_RE.search(line) is not None:
            context_block = "\n".join(list(self.buffer)[-25:])
            return f"Critical Runtime Error: {line[:120]}", context_block

        return None

    def flush_pending(self) -> Optional[Tuple[str, str]]:
        if self._in_traceback and self._traceback_lines:
            return self._flush_traceback("Unhandled Python Traceback")
        return None

    def get_recent_logs(self) -> List[str]:
        return list(self.buffer)

    def _flush_traceback(self, reason: str) -> Tuple[str, str]:
        block = "\n".join(self._traceback_lines)
        self._in_traceback = False
        self._traceback_lines = []
        return reason, block


def _parse_env_list(raw_env: List[str]) -> Dict[str, str]:
    parsed: Dict[str, str] = {}
    for item in raw_env:
        if "=" in item:
            key, val = item.split("=", 1)
            parsed[key] = val
    return parsed


def _parse_monitor_label(label_spec: str) -> Tuple[str, str]:
    if "=" in label_spec:
        key, value = label_spec.split("=", 1)
        return key.strip(), value.strip()
    return label_spec.strip(), "true"


class DockerWatcher:
    def __init__(
        self,
        settings: Settings,
        store: StateStore,
        ws_manager: WebSocketManager,
        pipeline_runner: AegisPipelineRunner,
    ) -> None:
        self.settings = settings
        self.store = store
        self.ws_manager = ws_manager
        self.pipeline_runner = pipeline_runner

        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._client: Optional[docker.DockerClient] = None
        self._docker_available = False
        self._stop_event = threading.Event()

        self._detectors: Dict[str, CrashDetector] = {}
        self._log_threads: Dict[str, threading.Thread] = {}
        self._events_thread: Optional[threading.Thread] = None
        self._container_locks: Dict[str, asyncio.Lock] = {}
        self._cooldowns: Dict[str, float] = {}
        self._recent_signatures: Dict[str, float] = {}
        self._active_tasks: List[asyncio.Task[Any]] = []

    @property
    def docker_available(self) -> bool:
        return self._docker_available

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._stop_event.clear()

        try:
            self._client = await asyncio.to_thread(docker.from_env)
            await asyncio.to_thread(self._client.ping)
            self._docker_available = True
            logger.info("Connected to Docker daemon successfully.")
        except DockerException as exc:
            self._docker_available = False
            logger.warning("Docker daemon unavailable at startup: %s", exc)
            return

        await self.refresh_monitored_containers()

        self._events_thread = threading.Thread(
            target=self._listen_docker_events,
            name="aegis-docker-events",
            daemon=True,
        )
        self._events_thread.start()

    async def stop(self) -> None:
        self._stop_event.set()
        for task in list(self._active_tasks):
            if not task.done():
                task.cancel()
        if self._client is not None:
            try:
                self._client.close()
            except Exception:
                pass

    async def refresh_monitored_containers(self) -> List[ContainerInfo]:
        if not self._docker_available or self._client is None:
            return await self.store.list_containers()

        label_key, label_val = _parse_monitor_label(self.settings.docker_monitor_label)
        containers = await asyncio.to_thread(
            self._client.containers.list,
            True,
            {"label": f"{label_key}={label_val}"},
        )

        refreshed: List[ContainerInfo] = []
        for container in containers:
            info = self._build_container_info(container)
            await self.store.upsert_container(info)
            refreshed.append(info)
            if container.status == "running":
                self._ensure_log_stream(container)

        return refreshed

    def _build_container_info(self, container: Container) -> ContainerInfo:
        attrs = container.attrs or {}
        state = attrs.get("State", {})
        health_state = state.get("Health", {})
        health_status = health_state.get("Status")
        if not health_status:
            if container.status == "running":
                health_status = "healthy"
            else:
                health_status = container.status

        config = attrs.get("Config", {})
        labels = config.get("Labels") or {}
        image_tags: List[str] = []
        if container.image is not None:
            image_tags = container.image.tags

        if image_tags:
            image_name = image_tags[0]
        else:
            image_name = str(config.get("Image", "unknown"))

        detector = self._detectors.get(container.id)
        recent_logs: List[str] = []
        if detector is not None:
            recent_logs = detector.get_recent_logs()

        return ContainerInfo(
            id=container.id,
            short_id=container.short_id,
            name=container.name,
            image=image_name,
            status=container.status,
            health=str(health_status),
            labels=dict(labels),
            recent_logs=recent_logs,
            monitored=True,
        )

    def _ensure_log_stream(self, container: Container) -> None:
        cid = container.id
        existing = self._log_threads.get(cid)
        if existing is not None and existing.is_alive():
            return

        if cid not in self._detectors:
            self._detectors[cid] = CrashDetector(buffer_size=self.settings.log_buffer_size)

        thread = threading.Thread(
            target=self._stream_container_logs,
            args=(cid, container.name),
            name=f"aegis-logs-{container.short_id}",
            daemon=True,
        )
        self._log_threads[cid] = thread
        thread.start()

    def _stream_container_logs(self, container_id: str, container_name: str) -> None:
        if self._client is None:
            return
        detector = self._detectors[container_id]

        try:
            container = self._client.containers.get(container_id)
            log_stream = container.logs(
                stream=True,
                follow=True,
                stdout=True,
                stderr=True,
                tail=20,
            )
            for chunk in log_stream:
                if self._stop_event.is_set():
                    break
                text = chunk.decode("utf-8", errors="replace")
                for line in text.splitlines():
                    result = detector.feed_line(line)
                    if result is not None:
                        reason, trace_block = result
                        self._schedule_crash_handling(container_id, reason, trace_block)
        except DockerException as exc:
            logger.debug("Log stream ended for container %s: %s", container_name, exc)
        finally:
            pending = detector.flush_pending()
            if pending is not None and not self._stop_event.is_set():
                reason, trace_block = pending
                self._schedule_crash_handling(container_id, reason, trace_block)

    def _listen_docker_events(self) -> None:
        if self._client is None:
            return
        label_key, label_val = _parse_monitor_label(self.settings.docker_monitor_label)
        try:
            events = self._client.events(
                decode=True,
                filters={"type": "container"},
            )
            for event in events:
                if self._stop_event.is_set():
                    break
                action = str(event.get("Action", ""))
                actor = event.get("Actor", {})
                attributes = actor.get("Attributes", {})
                if attributes.get(label_key) != label_val:
                    continue

                container_id = str(event.get("id", ""))
                if not container_id:
                    continue

                if action in ("start", "restart", "unpause"):
                    self._schedule_refresh()
                elif action in ("die", "oom"):
                    exit_code_raw = attributes.get("exitCode", "0")
                    try:
                        exit_code = int(exit_code_raw)
                    except ValueError:
                        exit_code = 1

                    if action == "oom" or exit_code != 0:
                        reason = f"Container '{action}' event (exitCode={exit_code})"
                        logs = self._collect_tail_logs(container_id)
                        self._schedule_crash_handling(container_id, reason, logs)
                    self._schedule_refresh()
                elif action in ("stop", "destroy"):
                    self._schedule_refresh()
        except DockerException as exc:
            if not self._stop_event.is_set():
                logger.warning("Docker event listener stopped: %s", exc)

    def _collect_tail_logs(self, container_id: str) -> str:
        detector = self._detectors.get(container_id)
        if detector is not None and detector.buffer:
            return "\n".join(detector.get_recent_logs())
        if self._client is None:
            return "Container exited with non-zero status; no logs captured."
        try:
            container = self._client.containers.get(container_id)
            raw = container.logs(stdout=True, stderr=True, tail=self.settings.log_buffer_size)
            return raw.decode("utf-8", errors="replace")
        except DockerException:
            return "Container exited with non-zero status; logs unavailable."

    def _schedule_refresh(self) -> None:
        if self._loop is None or self._loop.is_closed():
            return
        asyncio.run_coroutine_threadsafe(self._refresh_and_broadcast(), self._loop)

    async def _refresh_and_broadcast(self) -> None:
        containers = await self.refresh_monitored_containers()
        await self.ws_manager.broadcast(
            "containers_updated",
            {"containers": [c.model_dump() for c in containers]},
        )

    def _schedule_crash_handling(
        self,
        container_id: str,
        trigger_reason: str,
        error_logs: str,
    ) -> None:
        if self._loop is None or self._loop.is_closed():
            return
        asyncio.run_coroutine_threadsafe(
            self.handle_detected_crash(container_id, trigger_reason, error_logs),
            self._loop,
        )

    def _resolve_repo_url(self, labels: Dict[str, str]) -> str:
        labeled_repo = labels.get("aegis.repo_url", "").strip()
        if labeled_repo:
            if os.path.exists(labeled_repo) or labeled_repo.startswith(("http://", "https://", "git@")):
                return labeled_repo

        if self.settings.demo_repo_path and os.path.exists(self.settings.demo_repo_path):
            return self.settings.demo_repo_path

        local_demo = Path(__file__).resolve().parent.parent / "demo-service"
        if local_demo.exists():
            return str(local_demo)

        if labeled_repo:
            return labeled_repo
        return str(local_demo)

    def _extract_container_metadata(self, container_id: str) -> Tuple[str, str, Dict[str, str], Dict[str, Any]]:
        if self._client is None:
            return container_id[:12], "/app", {}, {}
        try:
            container = self._client.containers.get(container_id)
            attrs = container.attrs or {}
            config = attrs.get("Config", {})
            host_config = attrs.get("HostConfig", {})
            labels = dict(config.get("Labels") or {})
            workdir = labels.get("aegis.workdir") or str(config.get("WorkingDir") or "/app")
            env_map = _parse_env_list(list(config.get("Env") or []))
            metadata = {
                "image": str(config.get("Image", "")),
                "memory_limit": host_config.get("Memory", 0),
                "nano_cpus": host_config.get("NanoCpus", 0),
                "restart_count": attrs.get("RestartCount", 0),
                "env": env_map,
                "labels": labels,
            }
            return container.name, workdir, labels, metadata
        except DockerException:
            return container_id[:12], "/app", {}, {}

    def clear_container_cooldown(self, container_id: str) -> None:
        if container_id in self._cooldowns:
            del self._cooldowns[container_id]
        prefix = f"{container_id}:"
        keys_to_remove: List[str] = []
        for sig_key in self._recent_signatures:
            if sig_key.startswith(prefix):
                keys_to_remove.append(sig_key)
        for sig_key in keys_to_remove:
            del self._recent_signatures[sig_key]

    async def handle_detected_crash(
        self,
        container_id: str,
        trigger_reason: str,
        error_logs: str,
    ) -> Optional[str]:
        if container_id not in self._container_locks:
            self._container_locks[container_id] = asyncio.Lock()

        lock = self._container_locks[container_id]
        async with lock:
            now = time.monotonic()
            last_triggered = self._cooldowns.get(container_id, 0.0)
            digest = hashlib.sha256(trigger_reason.encode("utf-8")).hexdigest()
            sig_hash = f"{container_id}:{digest}"
            last_sig_time = self._recent_signatures.get(sig_hash, 0.0)

            if now - last_triggered < self.settings.watcher_cooldown_seconds:
                logger.info(
                    "Cooldown active for container %s (%ds remaining); skipping duplicate trigger.",
                    container_id[:12],
                    int(self.settings.watcher_cooldown_seconds - (now - last_triggered)),
                )
                return None

            if now - last_sig_time < self.settings.watcher_cooldown_seconds:
                return None

            self._cooldowns[container_id] = now
            self._recent_signatures[sig_hash] = now

        container_name, workdir, labels, metadata = await asyncio.to_thread(
            self._extract_container_metadata, container_id
        )
        repo_url = self._resolve_repo_url(labels)
        incident_id = f"INC-{uuid.uuid4().hex[:8].upper()}"

        incident = IncidentRecord(
            incident_id=incident_id,
            container_id=container_id,
            container_name=container_name,
            repo_url=repo_url,
            trigger_reason=trigger_reason,
            error_logs=error_logs,
            status="detected",
            current_node="log_watcher",
            dry_run=self.settings.dry_run,
            created_at=utc_now_iso(),
            updated_at=utc_now_iso(),
        )

        await self.store.create_incident(incident)
        await self.store.mark_container_incident(container_id)
        await self.ws_manager.broadcast(
            "incident_detected",
            {"incident": incident.model_dump()},
        )

        initial_state: AgentState = {
            "incident_id": incident_id,
            "container_id": container_id,
            "container_name": container_name,
            "container_workdir": workdir,
            "repo_url": repo_url,
            "error_logs": error_logs,
            "container_metadata": metadata,
            "relevant_files": {},
            "test_files": {},
            "root_cause_analysis": {},
            "proposed_patch": "",
            "patched_files": {},
            "test_output": "",
            "tests_passed": False,
            "retry_count": 0,
            "pr_url": "",
            "branch_name": "",
            "dry_run": self.settings.dry_run,
            "status_events": [],
        }

        task = asyncio.create_task(self.pipeline_runner.run_incident(initial_state))
        self._active_tasks.append(task)
        return incident_id
