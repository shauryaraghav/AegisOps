import React, { useState } from "react";
import {
  BrainCircuit,
  Bug,
  CheckCircle2,
  ExternalLink,
  FileDiff,
  GitBranch,
  GitPullRequest,
  Terminal,
  XCircle,
} from "lucide-react";
import { IncidentRecord, StatusEvent } from "../types/aegis";
import { DiffViewer } from "./DiffViewer";

interface IncidentInspectorProps {
  incident: IncidentRecord | null;
  selectedNode: string | null;
  onClearNodeFilter: () => void;
}

type InspectorTab = "overview" | "diff" | "tests" | "timeline";

function getSeverityBadgeClass(severity: string): string {
  const lowered = severity.toLowerCase();
  if (lowered === "critical") {
    return "border-rose-500/40 bg-rose-500/15 text-rose-300";
  }
  if (lowered === "high") {
    return "border-orange-500/40 bg-orange-500/15 text-orange-300";
  }
  if (lowered === "medium") {
    return "border-amber-500/40 bg-amber-500/15 text-amber-300";
  }
  return "border-cyan-500/40 bg-cyan-500/15 text-cyan-300";
}

function getEventDotClass(level: string): string {
  if (level === "success") {
    return "bg-emerald-400";
  }
  if (level === "warning") {
    return "bg-amber-400";
  }
  if (level === "error") {
    return "bg-rose-400";
  }
  return "bg-cyan-400";
}

export const IncidentInspector: React.FC<IncidentInspectorProps> = ({
  incident,
  selectedNode,
  onClearNodeFilter,
}) => {
  const [activeTab, setActiveTab] = useState<InspectorTab>("overview");

  if (incident === null) {
    return (
      <div className="flex min-h-[540px] flex-col items-center justify-center rounded-xl border border-panelBorder bg-panel p-8 text-center">
        <Bug className="mb-3 h-10 w-10 text-slate-600" />
        <h3 className="text-sm font-semibold text-slate-200">
          Select an Incident to Inspect
        </h3>
        <p className="mt-1 max-w-md text-xs text-slate-400">
          When AegisOps detects a container crash or unhandled exception, you can inspect the raw traceback, Root Cause Analysis, side-by-side git diff, sandbox pytest output, and Pull Request here.
        </p>
      </div>
    );
  }

  let filteredEvents: StatusEvent[] = incident.status_events;
  if (selectedNode !== null) {
    filteredEvents = incident.status_events.filter((ev) => ev.node === selectedNode);
  }

  const isExternalPr =
    incident.pr_url.startsWith("http://") || incident.pr_url.startsWith("https://");

  const tabs: Array<{ id: InspectorTab; label: string; icon: React.FC<{ className?: string }> }> = [
    { id: "overview", label: "Trace & RCA", icon: BrainCircuit },
    { id: "diff", label: "Side-by-Side Diff", icon: FileDiff },
    { id: "tests", label: "Sandbox Pytest Logs", icon: Terminal },
    { id: "timeline", label: `Live Stream (${filteredEvents.length})`, icon: GitBranch },
  ];

  return (
    <section className="flex flex-col rounded-xl border border-panelBorder bg-panel">
      {/* Header bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-panelBorder px-4 py-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-sm font-semibold text-white">
              {incident.incident_id}
            </span>
            <span className="rounded-md border border-slate-700 bg-slate-800/80 px-2 py-0.5 font-mono text-[11px] text-slate-300">
              {incident.container_name}
            </span>
            {incident.branch_name && (
              <span className="inline-flex items-center gap-1 rounded-md border border-cyan-500/30 bg-cyan-500/10 px-2 py-0.5 font-mono text-[11px] text-cyan-300">
                <GitBranch className="h-3 w-3" />
                {incident.branch_name}
              </span>
            )}
          </div>
          <p className="mt-1 text-xs text-slate-400">{incident.trigger_reason}</p>
        </div>

        <div className="flex items-center gap-2">
          {isExternalPr && (
            <a
              href={incident.pr_url}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white shadow-lg shadow-emerald-600/20 transition hover:bg-emerald-500"
            >
              <GitPullRequest className="h-3.5 w-3.5" />
              View GitHub PR
              <ExternalLink className="h-3 w-3" />
            </a>
          )}

          {!isExternalPr && incident.pr_url && (
            <span className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-3 py-1.5 font-mono text-xs text-emerald-300">
              <CheckCircle2 className="h-3.5 w-3.5" />
              {incident.pr_url}
            </span>
          )}
        </div>
      </div>

      {/* Tab strip */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-panelBorder bg-slate-900/40 px-4 py-2">
        <div className="flex flex-wrap items-center gap-1.5">
          {tabs.map((tab) => {
            const IconComp = tab.icon;
            const isActive = activeTab === tab.id;
            let tabClass =
              "border-transparent text-slate-400 hover:bg-slate-800/70 hover:text-slate-200";
            if (isActive) {
              tabClass = "border-cyan-500/40 bg-cyan-500/15 text-cyan-200";
            }

            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setActiveTab(tab.id)}
                className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium transition ${tabClass}`}
              >
                <IconComp className="h-3.5 w-3.5" />
                {tab.label}
              </button>
            );
          })}
        </div>

        {selectedNode !== null && (
          <button
            type="button"
            onClick={onClearNodeFilter}
            className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-800 px-2 py-1 text-[11px] text-slate-300 hover:bg-slate-700"
          >
            Node filter: <code className="text-cyan-300">{selectedNode}</code> ×
          </button>
        )}
      </div>

      {/* Body content */}
      <div className="p-4">
        {activeTab === "overview" && (
          <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
            {/* Left pane: Raw Crash Stack Trace */}
            <div className="flex flex-col rounded-xl border border-slate-800 bg-slate-950/90">
              <div className="flex items-center justify-between border-b border-slate-800 px-3.5 py-2.5">
                <span className="flex items-center gap-2 text-xs font-semibold text-rose-300">
                  <XCircle className="h-3.5 w-3.5" />
                  Raw Crash Stack Trace
                </span>
                <span className="font-mono text-[11px] text-slate-500">stderr / logs</span>
              </div>
              <pre className="max-h-[420px] overflow-auto p-3.5 font-mono text-xs leading-5 text-rose-200/90">
                {incident.error_logs || "No crash logs captured."}
              </pre>
            </div>

            {/* Right pane: Debugger's Root Cause Analysis */}
            <div className="flex flex-col rounded-xl border border-slate-800 bg-slate-950/90">
              <div className="flex items-center justify-between border-b border-slate-800 px-3.5 py-2.5">
                <span className="flex items-center gap-2 text-xs font-semibold text-cyan-300">
                  <BrainCircuit className="h-3.5 w-3.5" />
                  Debugger Root Cause Analysis
                </span>
                {incident.root_cause_analysis !== null && (
                  <span
                    className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase ${getSeverityBadgeClass(
                      incident.root_cause_analysis.severity
                    )}`}
                  >
                    {incident.root_cause_analysis.severity}
                  </span>
                )}
              </div>

              {incident.root_cause_analysis === null && (
                <div className="flex h-64 items-center justify-center p-6 text-xs text-slate-500">
                  Waiting for Debugger Agent to emit structured RCA...
                </div>
              )}

              {incident.root_cause_analysis !== null && (
                <div className="space-y-4 p-4 text-xs">
                  <div>
                    <div className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                      Root Cause
                    </div>
                    <p className="rounded-lg border border-slate-800 bg-slate-900/70 p-3 leading-relaxed text-slate-200">
                      {incident.root_cause_analysis.root_cause}
                    </p>
                  </div>

                  <div>
                    <div className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                      Fix Strategy
                    </div>
                    <p className="rounded-lg border border-slate-800 bg-slate-900/70 p-3 leading-relaxed text-slate-200">
                      {incident.root_cause_analysis.fix_strategy}
                    </p>
                  </div>

                  <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="text-[11px] text-slate-400">Affected Files:</span>
                      {incident.root_cause_analysis.affected_files.map((filePath) => (
                        <span
                          key={filePath}
                          className="rounded-md border border-slate-700 bg-slate-800 px-2 py-0.5 font-mono text-[11px] text-cyan-300"
                        >
                          {filePath}
                        </span>
                      ))}
                    </div>
                    <span className="font-mono text-[11px] text-slate-500">
                      Provider: {incident.root_cause_analysis.provider}
                    </span>
                  </div>
                </div>
              )}
            </div>
          </div>
        )}

        {activeTab === "diff" && <DiffViewer diffText={incident.proposed_patch} />}

        {activeTab === "tests" && (
          <div className="rounded-xl border border-slate-800 bg-slate-950">
            <div className="flex items-center justify-between border-b border-slate-800 px-3.5 py-2.5">
              <span className="flex items-center gap-2 text-xs font-semibold text-emerald-300">
                <Terminal className="h-3.5 w-3.5" />
                Isolated Docker Sandbox Output (--network=none)
              </span>
              <span className="font-mono text-[11px] text-slate-400">
                Retries: {incident.retry_count}/3
              </span>
            </div>
            <pre className="max-h-[480px] overflow-auto p-4 font-mono text-xs leading-5 text-slate-200">
              {incident.test_output || "Waiting for Sandbox Verifier to execute pytest..."}
            </pre>
          </div>
        )}

        {activeTab === "timeline" && (
          <div className="space-y-2.5">
            {filteredEvents.length === 0 && (
              <div className="rounded-lg border border-dashed border-slate-800 p-6 text-center text-xs text-slate-500">
                No events recorded for this filter yet.
              </div>
            )}

            {filteredEvents.map((ev) => (
              <div
                key={ev.id}
                className="flex items-start gap-3 rounded-lg border border-slate-800/90 bg-slate-950/70 px-3.5 py-2.5 text-xs"
              >
                <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${getEventDotClass(ev.level)}`} />
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-cyan-300">
                        {ev.node}
                      </span>
                      <span className="font-mono text-[11px] uppercase text-slate-500">
                        {ev.stage}
                      </span>
                    </div>
                    <span className="font-mono text-[11px] text-slate-500">
                      {new Date(ev.timestamp).toLocaleTimeString()}
                    </span>
                  </div>
                  <p className="mt-1 text-slate-200">{ev.message}</p>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </section>
  );
};
