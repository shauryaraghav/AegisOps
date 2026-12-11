import asyncio
from typing import Dict, List, Optional

from models import ContainerInfo, IncidentRecord, StatusEvent, utc_now_iso


class StateStore:
    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._containers: Dict[str, ContainerInfo] = {}
        self._incidents: Dict[str, IncidentRecord] = {}
        self._incident_order: List[str] = []

    async def upsert_container(self, container: ContainerInfo) -> None:
        async with self._lock:
            existing = self._containers.get(container.id)
            if existing is not None and container.last_incident_at is None:
                container.last_incident_at = existing.last_incident_at
            self._containers[container.id] = container

    async def remove_container(self, container_id: str) -> None:
        async with self._lock:
            if container_id in self._containers:
                del self._containers[container_id]

    async def list_containers(self) -> List[ContainerInfo]:
        async with self._lock:
            return list(self._containers.values())

    async def get_container(self, container_id: str) -> Optional[ContainerInfo]:
        async with self._lock:
            return self._containers.get(container_id)

    async def find_container_by_name(self, name: str) -> Optional[ContainerInfo]:
        async with self._lock:
            for item in self._containers.values():
                if item.name == name or item.short_id == name or item.id == name:
                    return item
            return None

    async def mark_container_incident(self, container_id: str) -> None:
        async with self._lock:
            container = self._containers.get(container_id)
            if container is not None:
                container.last_incident_at = utc_now_iso()

    async def create_incident(self, incident: IncidentRecord) -> None:
        async with self._lock:
            self._incidents[incident.incident_id] = incident
            if incident.incident_id not in self._incident_order:
                self._incident_order.insert(0, incident.incident_id)

    async def get_incident(self, incident_id: str) -> Optional[IncidentRecord]:
        async with self._lock:
            return self._incidents.get(incident_id)

    async def list_incidents(self) -> List[IncidentRecord]:
        async with self._lock:
            results: List[IncidentRecord] = []
            for inc_id in self._incident_order:
                record = self._incidents.get(inc_id)
                if record is not None:
                    results.append(record)
            return results

    async def update_incident(
        self,
        incident_id: str,
        *,
        status: Optional[str] = None,
        current_node: Optional[str] = None,
        relevant_files: Optional[Dict[str, str]] = None,
        root_cause_analysis: Optional[Dict[str, object]] = None,
        proposed_patch: Optional[str] = None,
        patched_files: Optional[Dict[str, str]] = None,
        test_output: Optional[str] = None,
        retry_count: Optional[int] = None,
        pr_url: Optional[str] = None,
        branch_name: Optional[str] = None,
        event: Optional[StatusEvent] = None,
    ) -> Optional[IncidentRecord]:
        async with self._lock:
            record = self._incidents.get(incident_id)
            if record is None:
                return None

            if status is not None:
                record.status = status
            if current_node is not None:
                record.current_node = current_node
            if relevant_files is not None:
                record.relevant_files = relevant_files
            if root_cause_analysis is not None:
                from models import RootCauseAnalysis

                record.root_cause_analysis = RootCauseAnalysis(**root_cause_analysis)
            if proposed_patch is not None:
                record.proposed_patch = proposed_patch
            if patched_files is not None:
                record.patched_files = patched_files
            if test_output is not None:
                record.test_output = test_output
            if retry_count is not None:
                record.retry_count = retry_count
            if pr_url is not None:
                record.pr_url = pr_url
            if branch_name is not None:
                record.branch_name = branch_name
            if event is not None:
                record.status_events.append(event)

            record.updated_at = utc_now_iso()
            return record.model_copy(deep=True)
