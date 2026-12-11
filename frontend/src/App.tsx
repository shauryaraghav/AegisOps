import React, { useEffect, useState } from "react";
import { AgentPipelineVisualizer } from "./components/AgentPipelineVisualizer";
import { ContainerHealthStrip } from "./components/ContainerHealthStrip";
import { IncidentInspector } from "./components/IncidentInspector";
import { IncidentList } from "./components/IncidentList";
import { useAegisStream } from "./hooks/useAegisStream";
import { IncidentRecord } from "./types/aegis";

export const App: React.FC = () => {
  const {
    containers,
    incidents,
    health,
    simulating,
    lastBannerMessage,
    triggerTestCrash,
    refreshAll,
  } = useAegisStream();

  const [selectedIncidentId, setSelectedIncidentId] = useState<string | null>(null);
  const [selectedNode, setSelectedNode] = useState<string | null>(null);

  useEffect(() => {
    if (incidents.length === 0) {
      return;
    }
    if (selectedIncidentId === null) {
      setSelectedIncidentId(incidents[0].incident_id);
      return;
    }
    const stillExists = incidents.some(
      (item) => item.incident_id === selectedIncidentId
    );
    if (!stillExists) {
      setSelectedIncidentId(incidents[0].incident_id);
    }
  }, [incidents, selectedIncidentId]);

  let activeIncident: IncidentRecord | null = null;
  if (selectedIncidentId !== null) {
    const found = incidents.find((item) => item.incident_id === selectedIncidentId);
    if (found !== undefined) {
      activeIncident = found;
    }
  } else if (incidents.length > 0) {
    activeIncident = incidents[0];
  }

  const handleSelectNode = (nodeId: string) => {
    if (selectedNode === nodeId) {
      setSelectedNode(null);
      return;
    }
    setSelectedNode(nodeId);
  };

  let activeIncidentId: string | null = null;
  if (activeIncident !== null) {
    activeIncidentId = activeIncident.incident_id;
  }

  return (
    <div className="min-h-screen bg-obsidian text-slate-100">
      <ContainerHealthStrip
        containers={containers}
        health={health}
        simulating={simulating}
        bannerMessage={lastBannerMessage}
        onTriggerCrash={() => {
          void triggerTestCrash();
        }}
        onRefresh={() => {
          void refreshAll();
        }}
      />

      <main className="mx-auto max-w-[1600px] space-y-4 px-5 py-4">
        <AgentPipelineVisualizer
          incident={activeIncident}
          selectedNode={selectedNode}
          onSelectNode={handleSelectNode}
        />

        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          <div className="lg:col-span-4 xl:col-span-3">
            <IncidentList
              incidents={incidents}
              selectedIncidentId={activeIncidentId}
              onSelectIncident={(id) => {
                setSelectedIncidentId(id);
                setSelectedNode(null);
              }}
            />
          </div>

          <div className="lg:col-span-8 xl:col-span-9">
            <IncidentInspector
              incident={activeIncident}
              selectedNode={selectedNode}
              onClearNodeFilter={() => setSelectedNode(null)}
            />
          </div>
        </div>
      </main>
    </div>
  );
};

export default App;
