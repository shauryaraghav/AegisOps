import React from "react";
import {
  Activity,
  Box,
  Cpu,
  Flame,
  RefreshCw,
  ShieldCheck,
  Wifi,
  WifiOff,
} from "lucide-react";
import { ContainerInfo, SystemHealth } from "../types/aegis";

interface ContainerHealthStripProps {
  containers: ContainerInfo[];
  health: SystemHealth;
  simulating: boolean;
  bannerMessage: string | null;
  onTriggerCrash: () => void;
  onRefresh: () => void;
}

function getContainerStatusStyle(status: string, health: string): string {
  if (status === "running" && (health === "healthy" || health === "running")) {
    return "border-emerald-500/40 bg-emerald-500/10 text-emerald-300";
  }
  if (status === "running") {
    return "border-cyan-500/40 bg-cyan-500/10 text-cyan-300";
  }
  return "border-rose-500/40 bg-rose-500/10 text-rose-300";
}

export const ContainerHealthStrip: React.FC<ContainerHealthStripProps> = ({
  containers,
  health,
  simulating,
  bannerMessage,
  onTriggerCrash,
  onRefresh,
}) => {
  let wsBadgeClass = "border-rose-500/30 bg-rose-500/10 text-rose-300";
  let wsLabel = "WS Disconnected";
  if (health.wsConnected) {
    wsBadgeClass = "border-emerald-500/30 bg-emerald-500/10 text-emerald-300";
    wsLabel = "Live Stream";
  }

  let modeLabel = "GitHub PR Live";
  let modeClass = "border-violet-500/30 bg-violet-500/10 text-violet-300";
  if (health.dryRun) {
    modeLabel = "DRY_RUN Local Git";
    modeClass = "border-amber-500/30 bg-amber-500/10 text-amber-300";
  }

  let dockerLabel = "Docker Offline";
  let dockerClass = "border-slate-700 bg-slate-800/70 text-slate-400";
  if (health.dockerAvailable) {
    dockerLabel = "Docker Connected";
    dockerClass = "border-cyan-500/30 bg-cyan-500/10 text-cyan-300";
  }

  let crashBtnText = "Trigger Test Crash";
  if (simulating) {
    crashBtnText = "Injecting Fault...";
  }

  return (
    <header className="border-b border-panelBorder bg-panel/90 backdrop-blur">
      <div className="mx-auto max-w-[1600px] px-5 py-3.5">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl border border-cyan-500/30 bg-cyan-500/10 text-cyan-400 shadow-lg shadow-cyan-500/10">
              <ShieldCheck className="h-5 w-5" />
            </div>
            <div>
              <div className="flex items-center gap-2.5">
                <h1 className="text-lg font-semibold tracking-tight text-white">
                  AegisOps
                </h1>
                <span className="rounded-md border border-slate-700 bg-slate-800/80 px-2 py-0.5 font-mono text-[11px] text-slate-300">
                  Autonomous SRE Agent
                </span>
              </div>
              <p className="text-xs text-slate-400">
                Real-time Docker crash detection, LangGraph RCA, isolated sandbox verification &amp; PR automation
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium ${wsBadgeClass}`}
            >
              {health.wsConnected && <Wifi className="h-3.5 w-3.5" />}
              {!health.wsConnected && <WifiOff className="h-3.5 w-3.5" />}
              {wsLabel}
            </span>

            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium ${dockerClass}`}
            >
              <Box className="h-3.5 w-3.5" />
              {dockerLabel}
            </span>

            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium ${modeClass}`}
            >
              <Cpu className="h-3.5 w-3.5" />
              {modeLabel} · {health.llmProvider}
            </span>

            <button
              type="button"
              onClick={onRefresh}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800/70 px-3 py-1.5 text-xs font-medium text-slate-200 transition hover:border-slate-600 hover:bg-slate-800"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Refresh
            </button>

            <button
              type="button"
              onClick={onTriggerCrash}
              disabled={simulating}
              className="inline-flex items-center gap-2 rounded-lg bg-gradient-to-r from-rose-600 to-orange-600 px-3.5 py-1.5 text-xs font-semibold text-white shadow-lg shadow-rose-600/20 transition hover:from-rose-500 hover:to-orange-500 disabled:cursor-not-allowed disabled:opacity-60"
            >
              <Flame className="h-3.5 w-3.5" />
              {crashBtnText}
            </button>
          </div>
        </div>

        <div className="mt-3 flex flex-wrap items-center gap-2.5 border-t border-slate-800/80 pt-3">
          <span className="inline-flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            <Activity className="h-3.5 w-3.5 text-cyan-400" />
            Monitored Containers ({containers.length})
          </span>

          {containers.length === 0 && (
            <span className="rounded-md border border-dashed border-slate-700 px-2.5 py-1 text-xs text-slate-400">
              No active containers with label <code className="text-cyan-300">aegis.monitor=true</code> detected yet. Click &quot;Trigger Test Crash&quot; to test end-to-end.
            </span>
          )}

          {containers.map((container) => {
            const pillClass = getContainerStatusStyle(container.status, container.health);
            return (
              <div
                key={container.id}
                className="flex items-center gap-2.5 rounded-lg border border-slate-800 bg-slate-900/70 px-3 py-1.5 text-xs"
              >
                <span className="h-2 w-2 rounded-full bg-emerald-400 shadow-sm shadow-emerald-400/50" />
                <span className="font-mono font-semibold text-slate-100">
                  {container.name}
                </span>
                <span className="font-mono text-[11px] text-slate-500">
                  {container.short_id}
                </span>
                <span className="text-slate-400">{container.image}</span>
                <span className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${pillClass}`}>
                  {container.status}
                </span>
              </div>
            );
          })}
        </div>

        {bannerMessage !== null && (
          <div className="mt-2.5 rounded-lg border border-cyan-500/30 bg-cyan-500/10 px-3 py-1.5 text-xs text-cyan-200">
            {bannerMessage}
          </div>
        )}
      </div>
    </header>
  );
};
