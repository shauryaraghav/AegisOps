import { useCallback, useEffect, useRef, useState } from "react";
import {
  ContainerInfo,
  IncidentRecord,
  SimulateResponse,
  SystemHealth,
} from "../types/aegis";

interface StreamState {
  containers: ContainerInfo[];
  incidents: IncidentRecord[];
  health: SystemHealth;
  simulating: boolean;
  lastBannerMessage: string | null;
  triggerTestCrash: () => Promise<void>;
  refreshAll: () => Promise<void>;
}

function buildWebSocketUrl(): string {
  let protocol = "ws:";
  if (window.location.protocol === "https:") {
    protocol = "wss:";
  }
  return `${protocol}//${window.location.host}/ws/stream`;
}

export function useAegisStream(): StreamState {
  const [containers, setContainers] = useState<ContainerInfo[]>([]);
  const [incidents, setIncidents] = useState<IncidentRecord[]>([]);
  const [simulating, setSimulating] = useState<boolean>(false);
  const [lastBannerMessage, setLastBannerMessage] = useState<string | null>(null);
  const [health, setHealth] = useState<SystemHealth>({
    dockerAvailable: false,
    dryRun: true,
    llmProvider: "heuristic",
    wsConnected: false,
  });

  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimerRef = useRef<number | null>(null);

  const upsertIncident = useCallback((incoming: IncidentRecord) => {
    setIncidents((prev) => {
      const existingIdx = prev.findIndex(
        (item) => item.incident_id === incoming.incident_id
      );
      if (existingIdx === -1) {
        return [incoming, ...prev];
      }
      const next = [...prev];
      next[existingIdx] = incoming;
      return next;
    });
  }, []);

  const refreshAll = useCallback(async () => {
    try {
      const [containersRes, incidentsRes, healthRes] = await Promise.all([
        fetch("/api/containers"),
        fetch("/api/incidents"),
        fetch("/api/health"),
      ]);

      if (containersRes.ok) {
        const containerData = (await containersRes.json()) as ContainerInfo[];
        setContainers(containerData);
      }
      if (incidentsRes.ok) {
        const incidentData = (await incidentsRes.json()) as IncidentRecord[];
        setIncidents(incidentData);
      }
      if (healthRes.ok) {
        const healthData = (await healthRes.json()) as {
          docker_available: boolean;
          dry_run: boolean;
          llm_provider: string;
        };
        setHealth((prev) => ({
          ...prev,
          dockerAvailable: Boolean(healthData.docker_available),
          dryRun: Boolean(healthData.dry_run),
          llmProvider: String(healthData.llm_provider || "heuristic"),
        }));
      }
    } catch {
      // Keep UI resilient while backend initializes
    }
  }, []);

  useEffect(() => {
    void refreshAll();
  }, [refreshAll]);

  useEffect(() => {
    let unmounted = false;

    const connect = () => {
      if (unmounted) {
        return;
      }

      const ws = new WebSocket(buildWebSocketUrl());
      wsRef.current = ws;

      ws.onopen = () => {
        if (unmounted) {
          return;
        }
        setHealth((prev) => ({ ...prev, wsConnected: true }));
      };

      ws.onmessage = (event) => {
        try {
          const parsed = JSON.parse(String(event.data)) as {
            type: string;
            payload?: Record<string, unknown>;
          };

          const payload = parsed.payload || {};

          if (parsed.type === "snapshot") {
            if (Array.isArray(payload.containers)) {
              setContainers(payload.containers as ContainerInfo[]);
            }
            if (Array.isArray(payload.incidents)) {
              setIncidents(payload.incidents as IncidentRecord[]);
            }
            setHealth((prev) => ({
              ...prev,
              wsConnected: true,
              dockerAvailable: Boolean(payload.docker_available),
              dryRun: Boolean(payload.dry_run),
              llmProvider: String(payload.llm_provider || prev.llmProvider),
            }));
            return;
          }

          if (parsed.type === "containers_updated") {
            if (Array.isArray(payload.containers)) {
              setContainers(payload.containers as ContainerInfo[]);
            }
            return;
          }

          if (parsed.type === "incident_detected" || parsed.type === "pipeline_event") {
            const inc = payload.incident as IncidentRecord | null | undefined;
            if (inc) {
              upsertIncident(inc);
            }
          }
        } catch {
          // Ignore malformed frame
        }
      };

      ws.onclose = () => {
        if (unmounted) {
          return;
        }
        setHealth((prev) => ({ ...prev, wsConnected: false }));
        reconnectTimerRef.current = window.setTimeout(() => {
          connect();
        }, 2500);
      };

      ws.onerror = () => {
        ws.close();
      };
    };

    connect();

    return () => {
      unmounted = true;
      if (reconnectTimerRef.current !== null) {
        window.clearTimeout(reconnectTimerRef.current);
      }
      if (wsRef.current !== null) {
        wsRef.current.close();
      }
    };
  }, [upsertIncident]);

  const triggerTestCrash = useCallback(async () => {
    setSimulating(true);
    setLastBannerMessage(null);
    try {
      const response = await fetch("/api/incidents/simulate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          numerator: 100,
          denominator: 0,
          operation: "divide",
        }),
      });
      const data = (await response.json()) as SimulateResponse;
      setLastBannerMessage(data.message);
      await refreshAll();
    } catch (err) {
      setLastBannerMessage(`Failed to trigger test crash: ${String(err)}`);
    } finally {
      setSimulating(false);
    }
  }, [refreshAll]);

  return {
    containers,
    incidents,
    health,
    simulating,
    lastBannerMessage,
    triggerTestCrash,
    refreshAll,
  };
}
