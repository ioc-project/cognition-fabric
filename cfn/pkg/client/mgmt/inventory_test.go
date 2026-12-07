// Copyright 2026 Cisco Systems, Inc. and its affiliates
//
// SPDX-License-Identifier: Apache-2.0

package mgmt

import (
	"encoding/json"
	"testing"
)

func TestClassifyDestination(t *testing.T) {
	const agents = `[{"agent_id":"agent-a","cf_agent_id":"storage-uuid","name":"Agent A"}]`
	const servers = `[{"id":"server-uuid","name":"Server A"}]`
	for _, tc := range []struct {
		name, agents, servers, id string
		want                      DestinationKind
		wantErr                   bool
	}{
		{"agent runtime ID", agents, servers, "agent-a", DestinationAgent, false},
		{"MCP server ID", agents, servers, "server-uuid", DestinationMCPServer, false},
		{"agent with no servers", agents, `[]`, "agent-a", DestinationAgent, false},
		{"server with no agents", `[]`, servers, "server-uuid", DestinationMCPServer, false},
		{"storage UUID is not runtime ID", agents, servers, "storage-uuid", DestinationUnknown, false},
		{"agent name is not ID", agents, servers, "Agent A", DestinationUnknown, false},
		{"server name is not ID", agents, servers, "Server A", DestinationUnknown, false},
		{"unknown ID", agents, servers, "other-mas-agent", DestinationUnknown, false},
		{"empty inventories", `[]`, `[]`, "agent-a", DestinationUnknown, false},
		{"literal llm is not a classification", agents, servers, "llm", DestinationUnknown, false},
		{"byte exact matching", agents, servers, " agent-a", DestinationUnknown, false},
		{"ID is not trimmed", `[{"agent_id":" agent-a"}]`, `[]`, " agent-a", DestinationAgent, false},
		{"UUID-shaped agent", `[{"agent_id":"11111111-1111-4111-8111-111111111111"}]`, `[]`, "11111111-1111-4111-8111-111111111111", DestinationAgent, false},
		{"ambiguous ID", agents, `[{"id":"agent-a"}]`, "agent-a", DestinationUnknown, true},
		{"missing agents", ``, servers, "server-uuid", DestinationUnknown, true},
		{"null agents", `null`, servers, "server-uuid", DestinationUnknown, true},
		{"missing servers", agents, ``, "agent-a", DestinationUnknown, true},
		{"null servers", agents, `null`, "agent-a", DestinationUnknown, true},
		{"non-array agents", `{}`, servers, "server-uuid", DestinationUnknown, true},
		{"non-array servers", agents, `"private configuration"`, "agent-a", DestinationUnknown, true},
		{"malformed agents JSON", `[{`, servers, "server-uuid", DestinationUnknown, true},
		{"partial agent decode", `[{"agent_id":"agent-a"},{"agent_id":42}]`, servers, "agent-a", DestinationUnknown, true},
		{"partial server decode", agents, `[{"id":"server-uuid"},{"id":42}]`, "server-uuid", DestinationUnknown, true},
		{"null agent item", `[null]`, servers, "server-uuid", DestinationUnknown, true},
		{"null server item", agents, `[null]`, "agent-a", DestinationUnknown, true},
		{"missing agent ID after match", `[{"agent_id":"agent-a"},{}]`, servers, "agent-a", DestinationUnknown, true},
		{"empty server ID after match", agents, `[{"id":"server-uuid"},{"id":""}]`, "server-uuid", DestinationUnknown, true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			mas := &MASResponse{Agents: json.RawMessage(tc.agents), MCPServers: json.RawMessage(tc.servers)}
			got, err := mas.ClassifyDestination(tc.id)
			if got != tc.want || (err != nil) != tc.wantErr {
				t.Fatalf("ClassifyDestination() = %v, %v; want %v, error=%v", got, err, tc.want, tc.wantErr)
			}
		})
	}
	var absent *MASResponse
	if got, err := absent.ClassifyDestination("agent-a"); got != DestinationUnknown || err != nil {
		t.Fatalf("nil MAS = %v, %v", got, err)
	}
}
