// Copyright 2026 Cisco Systems, Inc. and its affiliates
//
// SPDX-License-Identifier: Apache-2.0

package app

import (
	"context"
	"encoding/json"
	"testing"
	"time"

	cev1 "github.com/ioc-project/cognition-fabric/api/ce/v1"
	enforcementv1 "github.com/ioc-project/cognition-fabric/api/enforcement/v1"
	"github.com/ioc-project/cognition-fabric/cfn/pkg/audit"
	"github.com/ioc-project/cognition-fabric/cfn/pkg/client/database"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/proto"
)

func TestGetDispositionProtocolInference(t *testing.T) {
	const serverID = "11111111-1111-4111-8111-111111111111"
	for _, tc := range []struct {
		name, destination, alias string
		protocol                 enforcementv1.InteractionProtocol
		wantProtocol             cev1.InteractionProtocol
		wantAudit                string
		badInventory             bool
		missingInventory         bool
		ambiguous                bool
		disabled                 bool
		missingTrace             bool
		managementMissing        bool
		ceError                  bool
		wantCode                 codes.Code
	}{
		{name: "new alias agent", destination: "agent-target", wantProtocol: cev1.InteractionProtocol_INTERACTION_PROTOCOL_A2A, wantAudit: "a2a"},
		{name: "legacy alias agent", alias: "agent-target", wantProtocol: cev1.InteractionProtocol_INTERACTION_PROTOCOL_A2A, wantAudit: "a2a"},
		{name: "equal aliases", destination: serverID, alias: serverID, wantProtocol: cev1.InteractionProtocol_INTERACTION_PROTOCOL_MCP, wantAudit: "mcp"},
		{name: "new alias MCP", destination: serverID, wantProtocol: cev1.InteractionProtocol_INTERACTION_PROTOCOL_MCP, wantAudit: "mcp"},
		{name: "legacy alias MCP", alias: serverID, wantProtocol: cev1.InteractionProtocol_INTERACTION_PROTOCOL_MCP, wantAudit: "mcp"},
		{name: "unknown or other MAS destination", destination: "another-mas-agent"},
		{name: "LLM literal", destination: "llm"},
		{name: "missing inventory", destination: "agent-target", missingInventory: true, wantCode: codes.Internal},
		{name: "malformed inventory after match", destination: "agent-target", badInventory: true, wantCode: codes.Internal},
		{name: "ambiguous destination", destination: "agent-target", ambiguous: true},
		{name: "explicit LLM wins", destination: "agent-target", protocol: 1, wantProtocol: cev1.InteractionProtocol_INTERACTION_PROTOCOL_LLM, wantAudit: "llm"},
		{name: "explicit A2A wins", destination: serverID, protocol: 2, wantProtocol: cev1.InteractionProtocol_INTERACTION_PROTOCOL_A2A, wantAudit: "a2a"},
		{name: "explicit MCP wins", destination: "agent-target", protocol: 3, wantProtocol: cev1.InteractionProtocol_INTERACTION_PROTOCOL_MCP, wantAudit: "mcp"},
		{name: "explicit protocol rejects invalid policy inventory", destination: "agent-target", protocol: 2, badInventory: true, wantCode: codes.Internal, wantProtocol: cev1.InteractionProtocol_INTERACTION_PROTOCOL_A2A, wantAudit: "a2a"},
		{name: "unknown enum is not inferred", destination: "agent-target", protocol: 99},
		{name: "negative enum is not inferred", destination: serverID, protocol: -1},
		{name: "inferred protocol before CE eligibility failure", destination: "agent-target", disabled: true, wantAudit: "a2a", wantCode: codes.Unavailable},
		{name: "inferred protocol on CE RPC error", destination: serverID, ceError: true, wantProtocol: cev1.InteractionProtocol_INTERACTION_PROTOCOL_MCP, wantAudit: "mcp", wantCode: codes.Internal},
		{name: "no inference before validation", destination: "agent-target", missingTrace: true, wantCode: codes.InvalidArgument},
		{name: "explicit protocol before validation", destination: "agent-target", protocol: 1, missingTrace: true, wantAudit: "llm", wantCode: codes.InvalidArgument},
		{name: "no inference before management succeeds", destination: "agent-target", managementMissing: true, wantCode: codes.NotFound},
		{name: "explicit protocol before management failure", destination: "agent-target", protocol: 3, managementMissing: true, wantAudit: "mcp", wantCode: codes.NotFound},
		{name: "conflicting aliases never infer", destination: "agent-target", alias: serverID, wantCode: codes.InvalidArgument},
	} {
		t.Run(tc.name, func(t *testing.T) {
			var ceErr error
			if tc.ceError {
				ceErr = status.Error(codes.Internal, "evaluation unavailable")
			}
			addr, ce, closeCE := startMockCASACE(t, &cev1.EvaluateResponse{Outcome: cev1.Decision_DECISION_ALLOW}, ceErr)
			defer closeCE()
			mas := map[string]any{
				"id": "mas-123", "workspace_id": "ws-test-123",
				"agents":      []map[string]any{{"agent_id": "agent-target", "cf_agent_id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"}},
				"mcp_servers": []map[string]any{{"id": serverID}},
				"cognition_engines": []map[string]any{{
					"ce_id": "test-ce", "ce_type": "CASA", "enabled": !tc.disabled, "status": "online", "enforcing_url": addr,
				}},
			}
			if tc.badInventory {
				mas["agents"] = []map[string]any{{"agent_id": "agent-target", "cf_agent_id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"}, {"agent_id": 42, "cf_agent_id": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"}}
			}
			if tc.missingInventory {
				mas["mcp_servers"] = nil
			}
			if tc.ambiguous {
				mas["mcp_servers"] = []map[string]any{{"id": "agent-target"}}
			}
			var paths []string
			cleanup, _ := setupTestEnvRecording(t, mas, &paths)
			defer cleanup()
			if tc.managementMissing {
				MgmtURL += "/missing"
			}
			store := database.NewMockDatabase()
			server := newEnforcementServer(store)
			payload := &enforcementv1.GetDispositionPayload{
				MasId: "mas-123", SourceAgentId: "source", TraceId: "trace", SpanId: "span",
				DestinationAgentId: tc.alias, Protocol: tc.protocol,
			}
			if tc.destination != "" {
				payload.DestinationId = proto.String(tc.destination)
			}
			if tc.missingTrace {
				payload.TraceId = ""
			}
			req := &enforcementv1.GetDispositionRequest{Payload: payload}
			before := proto.Clone(req)
			response, err := server.GetDisposition(context.Background(), req)
			if status.Code(err) != tc.wantCode {
				t.Fatalf("GetDisposition() = %v, %v; want %v", response, err, tc.wantCode)
			}
			called := tc.wantCode == codes.OK || tc.ceError
			if got := ce.lastReq.Load(); called {
				if got == nil || got.GetProtocol() != tc.wantProtocol {
					t.Fatalf("CE request protocol: %v; want %v", got, tc.wantProtocol)
				}
				dest := tc.destination
				if dest == "" {
					dest = tc.alias
				}
				if got.GetDestinationId() != dest || got.GetDestinationAgentId() != dest {
					t.Fatalf("CE destination changed: %v", got)
				}
			} else if got != nil {
				t.Fatalf("unexpected CE request: %v", got)
			}
			if !proto.Equal(before, req) {
				t.Fatal("mutated caller request")
			}
			wantCalls := 1
			if tc.wantCode == codes.InvalidArgument {
				wantCalls = 0
			}
			if len(paths) != wantCalls {
				t.Fatalf("Management paths = %v; want %d calls", paths, wantCalls)
			}
			if !server.WaitTimeout(time.Second) {
				t.Fatal("audit did not finish")
			}
			events, err := store.ListAuditEvents(context.Background(), "", "", 0, 10)
			if err != nil || len(events.Data) != 1 {
				t.Fatalf("audit: %v, %v", events, err)
			}
			var info map[string]any
			if err := json.Unmarshal(events.Data[0].AuditInformation, &info); err != nil {
				t.Fatal(err)
			}
			value, present := info["protocol"]
			if present != (tc.wantAudit != "") || present && value != tc.wantAudit {
				t.Fatalf("audit protocol: %v; want %q", info, tc.wantAudit)
			}
			wantType := audit.AuditTypeCENotInvoked
			if called {
				wantType = audit.AuditTypeCEInvoked
			}
			if events.Data[0].AuditType != wantType {
				t.Fatalf("audit type = %v; want %v", events.Data[0].AuditType, wantType)
			}
		})
	}
}

func TestAppendAuditPreservesProducerProtocol(t *testing.T) {
	record := appProxyFixture(t, "mediation")
	record.Protocol = "http"
	record.DestinationId = proto.String("agent-target")
	record.DestinationAgentId = "agent-target"
	mas := map[string]any{
		"id": record.MasId, "workspace_id": "ws-test-123",
		"agents": []map[string]any{{"agent_id": "agent-target", "cf_agent_id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"}}, "mcp_servers": []any{},
	}
	var paths []string
	cleanup, _ := setupTestEnvRecording(t, mas, &paths)
	defer cleanup()
	store := database.NewMockDatabase()
	server := newEnforcementServer(store)
	req := &enforcementv1.AppendAuditRecordRequest{Record: record}
	before := proto.Clone(req)
	for i := 0; i < 2; i++ {
		receipt, err := server.AppendAuditRecord(context.Background(), req)
		if err != nil || receipt.GetAuditRecordId() != record.AuditRecordId {
			t.Fatalf("receipt = %v, %v", receipt, err)
		}
	}
	if !proto.Equal(before, req) || len(paths) != 0 {
		t.Fatalf("Proxy evidence was mutated or triggered Management lookup: %v", paths)
	}
	events, err := store.ListAuditEvents(context.Background(), "", "", 0, 10)
	if err != nil || len(events.Data) != 1 {
		t.Fatalf("Proxy retry added rows: %v, %v", events, err)
	}
	var info map[string]any
	if err := json.Unmarshal(events.Data[0].AuditInformation, &info); err != nil {
		t.Fatal(err)
	}
	if info["protocol"] != "http" || events.Data[0].Source != audit.SourceProxy {
		t.Fatalf("Proxy audit was reclassified: %v", info)
	}
}
