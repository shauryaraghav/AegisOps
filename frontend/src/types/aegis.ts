export interface StatusEvent {
  id: string;
  timestamp: string;
  node: string;
  stage: string;
  level: "info" | "success" | "warning" | "error" | string;
  message: string;
  metadata: Record<string, unknown>;
}

export interface RootCauseAnalysis {
  root_cause: string;
  affected_files: string[];
  severity: string;
  fix_strategy: string;
  provider: string;
}

export interface ContainerInfo {
  id: string;
  short_id: string;
  name: string;
  image: string;
  status: string;
  health: string;
  labels: Record<string, string>;
  recent_logs: string[];
  last_incident_at: string | null;
  monitored: boolean;
}

export interface IncidentRecord {
  incident_id: string;
  container_id: string;
  container_name: string;
  repo_url: string;
  trigger_reason: string;
  error_logs: string;
  status: "detected" | "running" | "resolved" | "failed" | "escalated" | string;
  current_node: string;
  relevant_files: Record<string, string>;
  root_cause_analysis: RootCauseAnalysis | null;
  proposed_patch: string;
  patched_files: Record<string, string>;
  test_output: string;
  retry_count: number;
  pr_url: string;
  branch_name: string;
  dry_run: boolean;
  created_at: string;
  updated_at: string;
  status_events: StatusEvent[];
}

export interface SystemHealth {
  dockerAvailable: boolean;
  dryRun: boolean;
  llmProvider: string;
  wsConnected: boolean;
}

export interface SimulateResponse {
  triggered: boolean;
  mode: string;
  message: string;
  incident_id?: string | null;
}
