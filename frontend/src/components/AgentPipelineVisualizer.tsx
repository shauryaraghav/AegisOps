import React from "react";
import {
  AlertTriangle,
  ArrowRight,
  BrainCircuit,
  CheckCircle2,
  Code2,
  Container,
  Eye,
  FolderGit2,
  GitPullRequest,
  Loader2,
} from "lucide-react";
import { IncidentRecord } from "../types/aegis";

interface AgentPipelineVisualizerProps {
  incident: IncidentRecord | null;
  selectedNode: string | null;
  onSelectNode: (nodeId: string) => void;
}

interface PipelineNodeSpec {
  id: string;
  label: string;
  subtitle: string;
  icon: React.FC<{ className?: string }>;
}

const PIPELINE_NODES: PipelineNodeSpec[] = [
  {
    id: "log_watcher",
    label: "Log Watcher",
    subtitle: "Docker stream & regex",
    icon: Eye,
  },
  {
    id: "retrieve_context",
    label: "Context Retriever",
    subtitle: "Sandbox clone & stack map",
    icon: FolderGit2,
  },
  {
    id: "diagnose_root_cause",
    label: "Debugger",
    subtitle: "Structured RCA JSON",
    icon: BrainCircuit,
  },
  {
    id: "generate_patch",
    label: "Patch Writer",
    subtitle: "Code fix & git diff",
    icon: Code2,
  },
  {
    id: "verify_in_sandbox",
    label: "Sandbox Verifier",
    subtitle: "Isolated pytest + smoke",
    icon: Container,
  },
  {
    id: "create_github_pr",
    label: "GitHub PR",
    subtitle: "Branch, commit & RCA",
    icon: GitPullRequest,
  },
];

type NodeVisualState = "idle" | "running" | "completed" | "failed";

function computeNodeState(incident: IncidentRecord | null, nodeId: string): NodeVisualState {
  if (incident === null) {
    return "idle";
  }

  const events = incident.status_events.filter((ev) => ev.node === nodeId);
  if (events.length > 0) {
    const latest = events[events.length - 1];
    if (latest.stage === "started") {
      return "running";
    }
    if (latest.stage === "completed") {
      if (latest.level === "error") {
        return "failed";
      }
      if (nodeId === "verify_in_sandbox" && latest.level === "warning") {
        return "failed";
      }
      return "completed";
    }
    if (latest.stage === "failed") {
      return "failed";
    }
  }

  if (incident.current_node === nodeId && incident.status === "running") {
    return "running";
  }

  return "idle";
}

function getCardStyle(state: NodeVisualState, isSelected: boolean): string {
  let base = "border-slate-800 bg-slate-900/60 text-slate-400";
  if (state === "running") {
    base = "border-cyan-400/70 bg-cyan-500/15 text-cyan-100 shadow-lg shadow-cyan-500/15";
  } else if (state === "completed") {
    base = "border-emerald-500/50 bg-emerald-500/10 text-emerald-100";
  } else if (state === "failed") {
    base = "border-rose-500/60 bg-rose-500/10 text-rose-200";
  }

  if (isSelected) {
    return `${base} ring-2 ring-cyan-400/60`;
  }
  return base;
}

export const AgentPipelineVisualizer: React.FC<AgentPipelineVisualizerProps> = ({
  incident,
  selectedNode,
  onSelectNode,
}) => {
  const isEscalated = incident !== null && incident.status === "escalated";

  return (
    <section className="rounded-xl border border-panelBorder bg-panel p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
            LangGraph Autonomous Healing Pipeline
          </h2>
          {incident !== null && (
            <span className="rounded-md border border-slate-700 bg-slate-800 px-2 py-0.5 font-mono text-[11px] text-cyan-300">
              {incident.incident_id}
            </span>
          )}
        </div>

        <div className="flex items-center gap-3 text-[11px] text-slate-400">
          {incident !== null && (
            <span>
              Retries:{" "}
              <strong className="font-mono text-slate-200">
                {incident.retry_count}/3
              </strong>
            </span>
          )}
          {isEscalated && (
            <span className="inline-flex items-center gap-1 rounded-full border border-rose-500/40 bg-rose-500/15 px-2.5 py-0.5 font-semibold text-rose-300">
              <AlertTriangle className="h-3 w-3" />
              Escalated After Max Retries
            </span>
          )}
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2 lg:flex-nowrap">
        {PIPELINE_NODES.map((node, idx) => {
          const IconComponent = node.icon;
          const visualState = computeNodeState(incident, node.id);
          const isSelected = selectedNode === node.id;
          const cardClass = getCardStyle(visualState, isSelected);

          return (
            <React.Fragment key={node.id}>
              <button
                type="button"
                onClick={() => onSelectNode(node.id)}
                className={`group flex min-w-[150px] flex-1 items-center gap-3 rounded-xl border px-3 py-2.5 text-left transition hover:border-slate-600 ${cardClass}`}
              >
                <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-slate-950/60">
                  {visualState === "running" && (
                    <Loader2 className="h-4 w-4 animate-spin text-cyan-300" />
                  )}
                  {visualState === "completed" && (
                    <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                  )}
                  {visualState === "failed" && (
                    <AlertTriangle className="h-4 w-4 text-rose-400" />
                  )}
                  {visualState === "idle" && (
                    <IconComponent className="h-4 w-4 text-slate-400 group-hover:text-slate-200" />
                  )}
                </div>

                <div className="min-w-0">
                  <div className="truncate text-xs font-semibold">{node.label}</div>
                  <div className="truncate text-[11px] opacity-75">{node.subtitle}</div>
                </div>
              </button>

              {idx < PIPELINE_NODES.length - 1 && (
                <ArrowRight className="hidden h-4 w-4 shrink-0 text-slate-600 lg:block" />
              )}
            </React.Fragment>
          );
        })}
      </div>
    </section>
  );
};
