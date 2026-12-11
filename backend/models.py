from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class StatusEvent(BaseModel):
    id: str
    timestamp: str = Field(default_factory=utc_now_iso)
    node: str
    stage: str
    level: str = "info"
    message: str
    metadata: Dict[str, Any] = Field(default_factory=dict)


class RootCauseAnalysis(BaseModel):
    root_cause: str
    affected_files: List[str] = Field(default_factory=list)
    severity: str = "high"
    fix_strategy: str
    provider: str = "heuristic"


class ContainerInfo(BaseModel):
    id: str
    short_id: str
    name: str
    image: str
    status: str
    health: str = "unknown"
    labels: Dict[str, str] = Field(default_factory=dict)
    recent_logs: List[str] = Field(default_factory=list)
    last_incident_at: Optional[str] = None
    monitored: bool = True


class IncidentRecord(BaseModel):
    incident_id: str
    container_id: str
    container_name: str
    repo_url: str
    trigger_reason: str
    error_logs: str
    status: str = "detected"
    current_node: str = "log_watcher"
    relevant_files: Dict[str, str] = Field(default_factory=dict)
    root_cause_analysis: Optional[RootCauseAnalysis] = None
    proposed_patch: str = ""
    patched_files: Dict[str, str] = Field(default_factory=dict)
    test_output: str = ""
    retry_count: int = 0
    pr_url: str = ""
    branch_name: str = ""
    dry_run: bool = True
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)
    status_events: List[StatusEvent] = Field(default_factory=list)


class SimulateCrashRequest(BaseModel):
    container_name: Optional[str] = None
    numerator: float = 100.0
    denominator: float = 0.0
    operation: str = "divide"


class SimulateCrashResponse(BaseModel):
    triggered: bool
    mode: str
    message: str
    incident_id: Optional[str] = None
