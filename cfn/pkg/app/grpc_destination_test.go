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
	"github.com/ioc-project/cognition-fabric/cfn/pkg/client/database"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/proto"
)

func TestGetDispositionDestinationAndProtocol(t *testing.T) {
	for _, tc := range []struct {
		name, id, legacy string
		protocol         enforcementv1.InteractionProtocol
		ceProtocol       cev1.InteractionProtocol
		auditProtocol    string
		invalid          bool
	}{
		{"new-only", "target", "", 1, cev1.InteractionProtocol_INTERACTION_PROTOCOL_LLM, "llm", false},
		{"legacy-only", "", "target", 0, cev1.InteractionProtocol_INTERACTION_PROTOCOL_UNSPECIFIED, "", false},
		{"both-matching", "target", "target", 2, cev1.InteractionProtocol_INTERACTION_PROTOCOL_A2A, "a2a", false},
		{"mcp", "target", "", 3, cev1.InteractionProtocol_INTERACTION_PROTOCOL_MCP, "mcp", false},
		{"conflicting", "target", "other", 1, 0, "llm", true},
		{"missing", "", "", 0, 0, "", true},
		{"unknown", "target", "", 99, cev1.InteractionProtocol_INTERACTION_PROTOCOL_UNSPECIFIED, "", false},
		{"negative", "target", "", -1, cev1.InteractionProtocol_INTERACTION_PROTOCOL_UNSPECIFIED, "", false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			addr, ce, closeCE := startMockCASACE(t, &cev1.EvaluateResponse{Outcome: cev1.Decision_DECISION_ALLOW}, nil)
			defer closeCE()
			mas := map[string]any{"id": "mas-123", "workspace_id": "ws-test-123", "cognition_engines": []map[string]any{
				{"ce_id": "test-ce", "ce_type": "CASA", "enabled": true, "status": "online", "enforcing_url": addr},
			}}
			var paths []string
			cleanup, _ := setupTestEnvRecording(t, mas, &paths)
			defer cleanup()
			store := database.NewMockDatabase()
			server := newEnforcementServer(store)
			payload := &enforcementv1.GetDispositionPayload{MasId: "mas-123", SourceAgentId: "source", DestinationAgentId: tc.legacy, TraceId: "trace", SpanId: "span", Protocol: tc.protocol}
			if tc.id != "" {
				payload.DestinationId = proto.String(tc.id)
			}
			req := &enforcementv1.GetDispositionRequest{Payload: payload}
			before := proto.Clone(req)
			response, err := server.GetDisposition(context.Background(), req)
			if tc.invalid {
				if status.Code(err) != codes.InvalidArgument || ce.lastReq.Load() != nil || len(paths) != 0 {
					t.Fatalf("invalid destination contacted a neighbor: %v, %v", err, paths)
				}
			} else {
				if err != nil || response.GetAction() != enforcementv1.GetDispositionResponse_ACTION_ALLOW {
					t.Fatalf("disposition: %v %v", response, err)
				}
				got := ce.lastReq.Load()
				if got == nil || got.GetDestinationId() != "target" || got.GetDestinationAgentId() != "target" || got.GetProtocol() != tc.ceProtocol {
					t.Fatalf("CE metadata: %v", got)
				}
			}
			if !proto.Equal(before, req) {
				t.Fatal("mutated caller request")
			}
			if !server.WaitTimeout(time.Second) {
				t.Fatal("audit did not finish")
			}
			events, err := store.ListAuditEvents(context.Background(), "", "", 0, 10)
			if err != nil || len(events.Data) != 1 {
				t.Fatalf("audit: %v %v", events, err)
			}
			var info map[string]any
			if err := json.Unmarshal(events.Data[0].AuditInformation, &info); err != nil {
				t.Fatal(err)
			}
			if value, present := info["protocol"]; present != (tc.auditProtocol != "") || present && value != tc.auditProtocol {
				t.Fatalf("audit protocol: %v", info)
			}
			if !tc.invalid && (info["destination_id"] != "target" || info["destination_agent_id"] != "target") {
				t.Fatalf("audit destinations: %v", info)
			}
		})
	}
}
