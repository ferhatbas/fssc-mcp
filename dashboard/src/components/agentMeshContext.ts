import { createContext, useContext } from 'react';
import { Agent } from '../types/telemetry';

/**
 * Live agent data and selection state are written to this context, not to React Flow node objects.
 * This way the node array is not rebuilt on every telemetry event; React Flow's measurement/handle internals are preserved.
 */
export interface AgentMeshContextValue {
  agentsById: Map<string, Agent>;
  selectedAgentId: string | null;
}

export const AgentMeshContext = createContext<AgentMeshContextValue>({
  agentsById: new Map(),
  selectedAgentId: null,
});

export const useAgentMeshContext = () => useContext(AgentMeshContext);
