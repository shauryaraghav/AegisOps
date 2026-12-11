import asyncio
import logging
import sys
from contextlib import asynccontextmanager
from typing import Any, Dict, List

import httpx
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from agent.graph import AegisPipelineRunner
from config import Settings, get_settings
from models import (
    ContainerInfo,
    IncidentRecord,
    SimulateCrashRequest,
    SimulateCrashResponse,
)
from store import StateStore
from watcher import DockerWatcher
from ws_manager import WebSocketManager

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger("aegis.main")


class AppRuntime:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.store = StateStore()
        self.ws_manager = WebSocketManager()
        self.pipeline_runner = AegisPipelineRunner(
            settings=settings,
            store=self.store,
            broadcast=self.ws_manager.broadcast,
        )
        self.watcher = DockerWatcher(
            settings=settings,
            store=self.store,
            ws_manager=self.ws_manager,
            pipeline_runner=self.pipeline_runner,
        )


def create_app() -> FastAPI:
    settings = get_settings()
    runtime = AppRuntime(settings)

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI):
        app_instance.state.runtime = runtime
        await runtime.watcher.start()
        try:
            yield
        finally:
            await runtime.watcher.stop()

    app = FastAPI(
        title="AegisOps Autonomous Self-Healing Agent",
        version="1.0.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/health")
    async def get_health() -> Dict[str, Any]:
        active_ws = await runtime.ws_manager.active_count()
        return {
            "status": "ok",
            "docker_available": runtime.watcher.docker_available,
            "dry_run": settings.dry_run,
            "llm_provider": runtime.pipeline_runner.llm.provider_label,
            "websocket_clients": active_ws,
        }

    @app.get("/api/containers", response_model=List[ContainerInfo])
    async def list_containers() -> List[ContainerInfo]:
        return await runtime.watcher.refresh_monitored_containers()

    @app.get("/api/incidents", response_model=List[IncidentRecord])
    async def list_incidents() -> List[IncidentRecord]:
        return await runtime.store.list_incidents()

    @app.get("/api/incidents/{incident_id}", response_model=IncidentRecord)
    async def get_incident(incident_id: str) -> IncidentRecord:
        record = await runtime.store.get_incident(incident_id)
        if record is None:
            raise HTTPException(status_code=404, detail=f"Incident '{incident_id}' not found.")
        return record

    @app.post("/api/incidents/simulate", response_model=SimulateCrashResponse)
    async def simulate_crash(payload: SimulateCrashRequest) -> SimulateCrashResponse:
        target_name = settings.demo_service_container_name
        if payload.container_name:
            target_name = payload.container_name

        container = await runtime.store.find_container_by_name(target_name)
        if container is None:
            all_containers = await runtime.watcher.refresh_monitored_containers()
            if all_containers:
                container = all_containers[0]

        if container is not None:
            runtime.watcher.clear_container_cooldown(container.id)

        endpoint_url = f"{settings.demo_service_url.rstrip('/')}/calculate"
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                await client.post(
                    endpoint_url,
                    json={
                        "numerator": payload.numerator,
                        "denominator": payload.denominator,
                        "operation": payload.operation,
                    },
                )
            if container is not None and runtime.watcher.docker_available:
                return SimulateCrashResponse(
                    triggered=True,
                    mode="live_container",
                    message=(
                        f"Injected failing request to {endpoint_url}. "
                        f"DockerWatcher is streaming traceback from '{container.name}'."
                    ),
                )
        except httpx.HTTPError as exc:
            logger.info("Demo service HTTP probe unavailable (%s); using synthetic crash injection.", exc)

        fallback_cid = "demo-service-local"
        if container is not None:
            fallback_cid = container.id

        synthetic_trace = (
            "Traceback (most recent call last):\n"
            '  File "/app/app.py", line 55, in calculate_metric\n'
            "    result = payload.numerator / payload.denominator\n"
            "ZeroDivisionError: float division by zero"
        )
        incident_id = await runtime.watcher.handle_detected_crash(
            container_id=fallback_cid,
            trigger_reason="Simulated Unhandled Exception: ZeroDivisionError: float division by zero",
            error_logs=synthetic_trace,
        )
        if incident_id is None:
            return SimulateCrashResponse(
                triggered=False,
                mode="cooldown",
                message="Crash suppressed by active container cooldown lock.",
            )

        return SimulateCrashResponse(
            triggered=True,
            mode="synthetic",
            message=f"Simulated crash dispatched into AegisOps pipeline ({incident_id}).",
            incident_id=incident_id,
        )

    @app.websocket("/ws/stream")
    async def websocket_stream(websocket: WebSocket) -> None:
        await runtime.ws_manager.connect(websocket)
        try:
            containers = await runtime.watcher.refresh_monitored_containers()
            incidents = await runtime.store.list_incidents()
            await websocket.send_json(
                {
                    "type": "snapshot",
                    "payload": {
                        "containers": [c.model_dump() for c in containers],
                        "incidents": [inc.model_dump() for inc in incidents],
                        "docker_available": runtime.watcher.docker_available,
                        "dry_run": settings.dry_run,
                        "llm_provider": runtime.pipeline_runner.llm.provider_label,
                    },
                }
            )
            while True:
                try:
                    raw_msg = await asyncio.wait_for(websocket.receive_text(), timeout=30.0)
                    if raw_msg == "ping":
                        await websocket.send_json({"type": "pong", "payload": {}})
                except asyncio.TimeoutError:
                    await websocket.send_json({"type": "heartbeat", "payload": {}})
        except WebSocketDisconnect:
            await runtime.ws_manager.disconnect(websocket)
        except Exception:
            await runtime.ws_manager.disconnect(websocket)

    return app


app = create_app()
