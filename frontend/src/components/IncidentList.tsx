import React from "react";
import { AlertOctagon, CheckCircle2, Clock, Loader2, ShieldAlert } from "lucide-react";
import { IncidentRecord } from "../types/aegis";

interface IncidentListProps {
  incidents: IncidentRecord[];
  selectedIncidentId: string | null;
  onSelectIncident: (incidentId: string) => void;
}

function getStatusBadge(status: string): { label: string; className: string } {
  if (status === "resolved") {
    return {
      label: "Resolved",
      className: "border-emerald-500/40 bg-emerald-500/15 text-emerald-300",
    };
  }
  if (status === "running") {
    return {
      label: "Healing",
      className: "border-cyan-500/40 bg-cyan-500/15 text-cyan-300",
    };
  }
  if (status === "escalated" || status === "failed") {
    return {
      label: status,
      className: "border-rose-500/40 bg-rose-500/15 text-rose-300",
    };
  }
  return {
    label: "Detected",
    className: "border-amber-500/40 bg-amber-500/15 text-amber-300",
  };
}

export const IncidentList: React.FC<IncidentListProps> = ({
  incidents,
  selectedIncidentId,
  onSelectIncident,
}) => {
  return (
    <aside className="flex flex-col rounded-xl border border-panelBorder bg-panel">
      <div className="flex items-center justify-between border-b border-panelBorder px-4 py-3">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
          Incidents ({incidents.length})
        </h2>
        <span className="text-[11px] text-slate-500">Live Queue</span>
      </div>

      <div className="max-h-[680px] space-y-2 overflow-y-auto p-3">
        {incidents.length === 0 && (
          <div className="rounded-lg border border-dashed border-slate-800 p-5 text-center text-xs text-slate-500">
            <ShieldAlert className="mx-auto mb-2 h-6 w-6 text-slate-600" />
            No crashes detected yet. Trigger a test crash or send an invalid payload to{" "}
            <code className="text-cyan-400">demo-service</code>.
          </div>
        )}

        {incidents.map((incident) => {
          const isSelected = incident.incident_id === selectedIncidentId;
          const badge = getStatusBadge(incident.status);

          let cardClass =
            "border-slate-800/90 bg-slate-900/50 hover:border-slate-700 hover:bg-slate-900";
          if (isSelected) {
            cardClass = "border-cyan-500/60 bg-cyan-500/10 ring-1 ring-cyan-500/30";
          }

          return (
            <button
              key={incident.incident_id}
              type="button"
              onClick={() => onSelectIncident(incident.incident_id)}
              className={`w-full rounded-xl border p-3 text-left transition ${cardClass}`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-mono text-xs font-semibold text-white">
                  {incident.incident_id}
                </span>
                <span
                  className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase ${badge.className}`}
                >
                  {incident.status === "running" && (
                    <Loader2 className="h-2.5 w-2.5 animate-spin" />
                  )}
                  {incident.status === "resolved" && (
                    <CheckCircle2 className="h-2.5 w-2.5" />
                  )}
                  {(incident.status === "escalated" || incident.status === "failed") && (
                    <AlertOctagon className="h-2.5 w-2.5" />
                  )}
                  {badge.label}
                </span>
              </div>

              <div className="mt-1.5 truncate text-xs font-medium text-slate-300">
                {incident.trigger_reason}
              </div>

              <div className="mt-2 flex items-center justify-between text-[11px] text-slate-500">
                <span className="truncate font-mono">{incident.container_name}</span>
                <span className="inline-flex items-center gap-1">
                  <Clock className="h-3 w-3" />
                  {new Date(incident.created_at).toLocaleTimeString()}
                </span>
              </div>
            </button>
          );
        })}
      </div>
    </aside>
  );
};
