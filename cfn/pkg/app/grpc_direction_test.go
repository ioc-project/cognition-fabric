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

func TestGetDispositionDirection(t *testing.T) {
	field := (&enforcementv1.GetDispositionPayload{}).ProtoReflect().Descriptor().Fields().ByName("direction")
	if field.Number() != 8 || !field.HasPresence() {
		t.Fatal("incoming direction must retain optional field 8")
	}
	for _, tc := range []struct {
		name             string
		direction        *enforcementv1.Direction
		protocol         enforcementv1.InteractionProtocol
		want             cev1.Direction
		wantAudit        string
		invalid          bool
		disabled         bool
		managementAbsent bool
		ceError          bool
		wantCode         codes.Code
	}{
		{name: "omitted"},
		{name: "explicit unspecified", direction: enforcementv1.Direction_DIRECTION_UNSPECIFIED.Enum()},
		{name: "request", direction: enforcementv1.Direction_DIRECTION_REQUEST.Enum(), want: cev1.Direction_DIRECTION_REQUEST, wantAudit: "request"},
		{name: "response", direction: enforcementv1.Direction_DIRECTION_RESPONSE.Enum(), want: cev1.Direction_DIRECTION_RESPONSE, wantAudit: "response"},
		{name: "MCP request", direction: enforcementv1.Direction_DIRECTION_REQUEST.Enum(), protocol: 3, want: cev1.Direction_DIRECTION_REQUEST, wantAudit: "request"},
		{name: "MCP response", direction: enforcementv1.Direction_DIRECTION_RESPONSE.Enum(), protocol: 3, want: cev1.Direction_DIRECTION_RESPONSE, wantAudit: "response"},
		{name: "LLM response", direction: enforcementv1.Direction_DIRECTION_RESPONSE.Enum(), protocol: 1, want: cev1.Direction_DIRECTION_RESPONSE, wantAudit: "response"},
		{name: "unknown", direction: enforcementv1.Direction(99).Enum()},
		{name: "negative", direction: enforcementv1.Direction(-1).Enum()},
		{name: "validation failure", direction: enforcementv1.Direction_DIRECTION_REQUEST.Enum(), wantAudit: "request", invalid: true, wantCode: codes.InvalidArgument},
		{name: "management failure", direction: enforcementv1.Direction_DIRECTION_RESPONSE.Enum(), wantAudit: "response", managementAbsent: true, wantCode: codes.NotFound},
		{name: "eligibility failure", direction: enforcementv1.Direction_DIRECTION_REQUEST.Enum(), wantAudit: "request", disabled: true, wantCode: codes.Unavailable},
		{name: "CE failure", direction: enforcementv1.Direction_DIRECTION_RESPONSE.Enum(), want: cev1.Direction_DIRECTION_RESPONSE, wantAudit: "response", ceError: true, wantCode: codes.Internal},
	} {
		t.Run(tc.name, func(t *testing.T) {
			var ceErr error
			if tc.ceError {
				ceErr = status.Error(codes.Internal, "evaluation unavailable")
			}
			address, ce, stop := startMockCASACE(t, &cev1.EvaluateResponse{Outcome: cev1.Decision_DECISION_ALLOW}, ceErr)
			defer stop()
			mas := map[string]any{
				"id": "mas-123", "workspace_id": "ws-test-123",
				"agents": []map[string]any{{"agent_id": "target", "cf_agent_id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"}}, "mcp_servers": []map[string]any{},
				"cognition_engines": []map[string]any{{"ce_id": "test-ce", "ce_type": "CASA", "enabled": !tc.disabled, "status": "online", "enforcing_url": address}},
			}
			var paths []string
			cleanup, _ := setupTestEnvRecording(t, mas, &paths)
			defer cleanup()
			if tc.managementAbsent {
				MgmtURL += "/missing"
			}
			store := database.NewMockDatabase()
			server := newEnforcementServer(store)
			request := &enforcementv1.GetDispositionRequest{Payload: &enforcementv1.GetDispositionPayload{
				MasId: "mas-123", SourceAgentId: "source", DestinationId: proto.String("target"),
				TraceId: "trace", SpanId: "span", Protocol: tc.protocol, Direction: tc.direction,
			}}
			if tc.invalid {
				request.Payload.TraceId = ""
			}
			wire, err := proto.Marshal(request)
			if err != nil {
				t.Fatal(err)
			}
			decoded := new(enforcementv1.GetDispositionRequest)
			if err := proto.Unmarshal(wire, decoded); err != nil || !proto.Equal(request, decoded) {
				t.Fatalf("incoming direction presence changed over protobuf: %v", err)
			}
			before := proto.Clone(decoded)
			response, err := server.GetDisposition(context.Background(), decoded)
			if status.Code(err) != tc.wantCode {
				t.Fatalf("GetDisposition() = %v, %v; want %v", response, err, tc.wantCode)
			}
			called := tc.wantCode == codes.OK || tc.ceError
			if got := ce.lastReq.Load(); called {
				if got == nil || got.GetDirection() != tc.want || got.GetSourceAgentId() != "source" || got.GetDestinationId() != "target" || got.GetDestinationAgentId() != "target" {
					t.Fatalf("CE direction or unchanged caller/callee IDs: %v", got)
				}
			} else if got != nil {
				t.Fatalf("unexpected CE call: %v", got)
			}
			if !proto.Equal(before, decoded) {
				t.Fatal("mutated incoming request")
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
			if value, present := info["direction"]; present != (tc.wantAudit != "") || present && value != tc.wantAudit {
				t.Fatalf("audit direction: %v; want %q", info, tc.wantAudit)
			}
		})
	}
}
