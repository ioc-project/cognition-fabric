// Copyright 2026 Cisco Systems, Inc. and its affiliates
//
// SPDX-License-Identifier: Apache-2.0

package mgmt

import (
	"encoding/json"
	"errors"
)

// DestinationKind identifies an endpoint in one MAS's declared inventory.
type DestinationKind uint8

const (
	DestinationUnknown DestinationKind = iota
	DestinationAgent
	DestinationMCPServer
)

// ClassifyDestination compares exact runtime agent IDs and MCP server IDs.
// Both inventories must be complete arrays, even when one is empty. A missing
// or malformed inventory cannot establish that an ID belongs to only one type.
// Errors describe the inventory shape without exposing its contents.
func (m *MASResponse) ClassifyDestination(id string) (DestinationKind, error) {
	if m == nil || id == "" {
		return DestinationUnknown, nil
	}
	var agents []struct {
		ID string `json:"agent_id"`
	}
	if err := json.Unmarshal(m.Agents, &agents); err != nil || agents == nil {
		return DestinationUnknown, errors.New("agent inventory is missing or malformed")
	}
	var servers []struct {
		ID string `json:"id"`
	}
	if err := json.Unmarshal(m.MCPServers, &servers); err != nil || servers == nil {
		return DestinationUnknown, errors.New("MCP server inventory is missing or malformed")
	}
	var agentMatch, serverMatch bool
	for _, agent := range agents {
		if agent.ID == "" {
			return DestinationUnknown, errors.New("agent inventory contains a missing or empty agent_id")
		}
		agentMatch = agentMatch || agent.ID == id
	}
	for _, server := range servers {
		if server.ID == "" {
			return DestinationUnknown, errors.New("MCP server inventory contains a missing or empty id")
		}
		serverMatch = serverMatch || server.ID == id
	}
	if agentMatch && serverMatch {
		return DestinationUnknown, errors.New("destination matches both agent and MCP server inventories")
	}
	if agentMatch {
		return DestinationAgent, nil
	}
	if serverMatch {
		return DestinationMCPServer, nil
	}
	return DestinationUnknown, nil
}
