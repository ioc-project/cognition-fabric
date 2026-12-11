// Copyright 2026 Cisco Systems, Inc. and its affiliates
//
// SPDX-License-Identifier: Apache-2.0

package app

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	cev1 "github.com/ioc-project/cognition-fabric/api/ce/v1"
	enforcementv1 "github.com/ioc-project/cognition-fabric/api/enforcement/v1"
	"github.com/ioc-project/cognition-fabric/cfn/pkg/audit"
	"github.com/ioc-project/cognition-fabric/cfn/pkg/client/database"
	"github.com/ioc-project/cognition-fabric/cfn/pkg/policy"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/proto"
)

func TestPolicyContextFailurePrecedesCEEligibility(t *testing.T) {
	address, ce, stop := startMockCASACE(t, &cev1.EvaluateResponse{Outcome: cev1.Decision_DECISION_ALLOW}, nil)
	defer stop()
	for _, eligibility := range []struct {
		name, category string
		engines        []any
		code           codes.Code
	}{
		{"no CE", audit.FailureNoAssociatedCE, []any{}, codes.NotFound},
		{"disabled", audit.FailureCEDisabled, []any{map[string]any{"ce_id": "ce", "ce_type": "CASA", "enabled": false, "status": "online", "enforcing_url": address}}, codes.Unavailable},
		{"offline", audit.FailureCEOffline, []any{map[string]any{"ce_id": "ce", "ce_type": "CASA", "enabled": true, "status": "offline", "enforcing_url": address}}, codes.Unavailable},
	} {
		for _, version := range []string{"valid", "missing", "invalid"} {
			t.Run(fmt.Sprintf("%s/%s", eligibility.name, version), func(t *testing.T) {
				restore := restoreRoutingGlobals()
				defer restore()
				ce.lastReq.Store(nil)
				mas := map[string]any{
					"id": "mas", "workspace_id": "ws", "agents": []any{}, "mcp_servers": []any{},
					"cognition_engines": eligibility.engines,
				}
				if version != "missing" {
					schema := "1"
					if version == "invalid" {
						schema = "unsupported"
					}
					mas["policy_context"] = map[string]any{"schema_version": schema, "mas_id": "mas", "policies": []any{}, "groups": []any{}, "assignments": []any{}}
				}
				management := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
					w.Header().Set("Content-Type", "application/json")
					_ = json.NewEncoder(w).Encode(mas)
				}))
				defer management.Close()
				MgmtURL = management.URL
				seedParsedConfigFromMAS(mas)
				store := database.NewMockDatabase()
				server := newEnforcementServer(store)
				_, err := server.GetDisposition(context.Background(), &enforcementv1.GetDispositionRequest{Payload: &enforcementv1.GetDispositionPayload{
					MasId: "mas", SourceAgentId: "a", DestinationAgentId: "b", Protocol: enforcementv1.InteractionProtocol_INTERACTION_PROTOCOL_LLM,
					TraceId: "precedence-trace", SpanId: "precedence-span",
				}})
				wantCode, wantCategory := eligibility.code, eligibility.category
				if version != "valid" {
					wantCode, wantCategory = codes.Internal, audit.FailurePolicyContext
				}
				if status.Code(err) != wantCode {
					t.Fatalf("error=%v, want %v", err, wantCode)
				}
				if !server.WaitTimeout(time.Second) {
					t.Fatal("audit did not finish")
				}
				events, err := store.ListAuditEvents(context.Background(), "", "", 0, 10)
				if err != nil || len(events.Data) != 1 {
					t.Fatalf("audit: %v %v", events, err)
				}
				var info audit.DispositionInformation
				if err := json.Unmarshal(events.Data[0].AuditInformation, &info); err != nil {
					t.Fatal(err)
				}
				if info.FailureCategory != wantCategory || info.CEInvoked || events.Data[0].AuditType != audit.AuditTypeCENotInvoked || ce.lastReq.Load() != nil {
					t.Fatalf("unexpected failure precedence or CE invocation: %+v", info)
				}
			})
		}
	}
}

func TestGetDispositionPolicyDeliveryFreshnessAndAudit(t *testing.T) {
	const definitionID = "11111111-1111-4111-8111-111111111111"
	const rootID = "22222222-2222-4222-8222-222222222222"
	const childID = "33333333-3333-4333-8333-333333333333"
	const groupID = "44444444-4444-4444-8444-444444444444"
	const cfAgentAID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
	const cfAgentBID = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
	address, ce, stop := startMockCASACE(t, &cev1.EvaluateResponse{Outcome: cev1.Decision_DECISION_ALLOW}, nil)
	defer stop()
	definition := map[string]any{"id": definitionID, "schema_version": "1", "name": "PII", "description": "Personal data", "readonly": false, "extensions": map[string]any{"opaque": []any{true, 1.5, "☃", nil}}, "created_at": "2026-12-08T00:00:00Z", "updated_at": "2026-12-08T00:00:00Z", "created_by": "admin", "updated_by": "admin"}
	root := map[string]any{"id": rootID, "effect": "deny", "mas_id": "mas-123", "policy_id": definitionID, "protocol": "a2a", "coverage": "any", "enabled": true, "source": map[string]any{"type": "group", "group_id": groupID}, "destination": map[string]any{"type": "agent", "cf_agent_id": cfAgentBID}}
	child := map[string]any{"id": childID, "effect": "allow", "mas_id": "mas-123", "policy_id": definitionID, "protocol": "a2a", "coverage": "response", "enabled": true, "exception_to_assignment_id": rootID, "source": map[string]any{"type": "agent", "cf_agent_id": cfAgentAID}, "destination": map[string]any{"type": "agent", "cf_agent_id": cfAgentBID}}
	group := map[string]any{"name": "Travel team", "id": groupID, "mas_id": "mas-123", "members": []string{"a"}}
	contextDoc := map[string]any{"schema_version": "1", "mas_id": "mas-123", "policies": []any{definition}, "groups": []any{group}, "assignments": []any{child, root}}
	mas := map[string]any{"id": "mas-123", "workspace_id": "ws-test-123", "updated_at": "2026-12-08T00:00:00Z", "agents": []any{map[string]any{"agent_id": "a", "cf_agent_id": cfAgentAID}, map[string]any{"agent_id": "b", "cf_agent_id": cfAgentBID}}, "mcp_servers": []any{}, "policy_context": contextDoc, "cognition_engines": []any{map[string]any{"ce_id": "ce", "ce_type": "CASA", "enabled": true, "status": "online", "enforcing_url": address}}}
	var body atomic.Pointer[[]byte]
	publish := func() {
		t.Helper()
		b, err := json.Marshal(mas)
		if err != nil {
			t.Fatal(err)
		}
		body.Store(&b)
	}
	publish()
	var calls atomic.Int32
	queries := make(chan string, 20)
	management := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		queries <- r.URL.RawQuery
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write(*body.Load())
	}))
	defer management.Close()
	restore := restoreRoutingGlobals()
	defer restore()
	MgmtURL = management.URL
	seedParsedConfigFromMAS(mas)
	var lastAudit audit.DispositionInformation
	invoke := func(protocol enforcementv1.InteractionProtocol, direction enforcementv1.Direction, extra map[string]string, want codes.Code) *cev1.EvaluateRequest {
		t.Helper()
		ce.lastReq.Store(nil)
		store := database.NewMockDatabase()
		server := newEnforcementServer(store)
		req := &enforcementv1.GetDispositionRequest{Payload: &enforcementv1.GetDispositionPayload{MasId: "mas-123", SourceAgentId: "a", DestinationId: proto.String("b"), TraceId: "trace", SpanId: "span", Protocol: protocol, Direction: direction.Enum()}, Extra: extra}
		before := proto.Clone(req)
		previous := calls.Load()
		_, err := server.GetDisposition(context.Background(), req)
		if status.Code(err) != want {
			t.Fatalf("GetDisposition error=%v want=%v", err, want)
		}
		if !proto.Equal(before, req) {
			t.Fatal("mutated proxy request")
		}
		if calls.Load() != previous+1 || <-queries != "include_policy_context=true" {
			t.Fatal("expected exactly one opt-in Management read")
		}
		if !server.WaitTimeout(time.Second) {
			t.Fatal("audit did not finish")
		}
		events, err := store.ListAuditEvents(context.Background(), "", "", 0, 10)
		if err != nil || len(events.Data) != 1 {
			t.Fatalf("audit: %v %v", events, err)
		}
		var info audit.DispositionInformation
		if err := json.Unmarshal(events.Data[0].AuditInformation, &info); err != nil {
			t.Fatal(err)
		}
		lastAudit = info
		if info.SourceAgentID != "a" || info.DestinationID != "b" || info.DestinationAgentID != "b" {
			t.Fatalf("outer audit runtime identities changed: %+v", info)
		}
		received := ce.lastReq.Load()
		if want != codes.OK {
			if received != nil || info.CEInvoked || events.Data[0].AuditType != audit.AuditTypeCENotInvoked || info.FailureCategory == "" {
				t.Fatalf("operational failure was delivered/unaudited: %+v", info)
			}
			return nil
		}
		if received == nil || received.PolicySelection == nil || info.PolicySelection == nil || !info.CEInvoked || events.Data[0].AuditType != audit.AuditTypeCEInvoked {
			t.Fatalf("missing delivery/audit: %v %+v", received, info)
		}
		actualJSON, _ := json.Marshal(info.PolicySelection)
		if info.PolicySelection.Status != received.PolicySelection.Status || len(info.PolicySelection.Policies) != len(received.PolicySelection.Policies) {
			t.Fatal("audit and CE selection differ")
		}
		if received.PolicySelection.Status == "matched" {
			if !strings.Contains(string(actualJSON), `"cf_agent_id":"`+cfAgentBID+`"`) || strings.Contains(string(actualJSON), `"agent_id"`) {
				t.Fatalf("audit did not retain the declared CF selector: %s", actualJSON)
			}
			rootAudit := info.PolicySelection.Policies[0]
			if rootAudit.Effect != root["effect"] || rootAudit.Effect != received.PolicySelection.Policies[0].Effect || rootAudit.AssignmentID != rootID || rootAudit.PolicyID != definitionID || rootAudit.Protocol != "a2a" || rootAudit.Coverage != "any" || rootAudit.Source != (policy.SelectorSnapshot{Type: "group", GroupID: groupID, GroupName: group["name"].(string)}) || rootAudit.Destination != (policy.SelectorSnapshot{Type: "agent", CFAgentID: cfAgentBID}) {
				t.Fatalf("wrong filtering snapshot: %+v", rootAudit)
			}
			if len(rootAudit.Exceptions) != len(received.PolicySelection.Policies[0].Exceptions) {
				t.Fatal("audit exceptions differ from CE")
			}
			for _, childAudit := range rootAudit.Exceptions {
				if childAudit.Effect != child["effect"] || childAudit.Effect != received.PolicySelection.Policies[0].Exceptions[0].Effect || childAudit.AssignmentID != childID || childAudit.PolicyID != definitionID || childAudit.Protocol != "a2a" || childAudit.Coverage != "response" || childAudit.Source != (policy.SelectorSnapshot{Type: "agent", CFAgentID: cfAgentAID}) || childAudit.Destination != (policy.SelectorSnapshot{Type: "agent", CFAgentID: cfAgentBID}) {
					t.Fatalf("wrong exception scope: %+v", childAudit)
				}
			}
		}
		if strings.Contains(string(actualJSON), "opaque") || strings.Contains(string(actualJSON), "Protect data") {
			t.Fatal("audit leaks definition contents")
		}
		return received
	}
	for _, direction := range []enforcementv1.Direction{0, 1, 2} {
		received := invoke(0, direction, nil, codes.OK)
		if received.Protocol != cev1.InteractionProtocol_INTERACTION_PROTOCOL_A2A || received.SourceAgentId != "a" || received.GetDestinationId() != "b" || len(received.PolicySelection.Policies) != 1 {
			t.Fatal(received)
		}
		exceptions := 0
		if direction == 2 {
			exceptions = 1
		}
		if len(received.PolicySelection.Policies[0].Exceptions) != exceptions {
			t.Fatal(received)
		}
	}
	// Changing a root decision changes the fresh derived child, not an earlier audit.
	oldAudit := lastAudit.PolicySelection
	root["effect"], child["effect"] = "allow", "deny"
	publish()
	flipped := invoke(2, 2, nil, codes.OK).PolicySelection.Policies[0]
	if flipped.Effect != "allow" || flipped.Exceptions[0].Effect != "deny" || oldAudit.Policies[0].Effect != "deny" || oldAudit.Policies[0].Exceptions[0].Effect != "allow" {
		t.Fatal("root flip was not propagated or rewrote historical audit")
	}
	if _, obsolete := flipped.Policy.Fields["effect"]; obsolete {
		t.Fatal("definition has obsolete effect")
	}
	root["effect"], child["effect"] = "deny", "allow"
	publish()
	// The next request must capture the edited name; immutable scope ownership
	// is checked directly by policy and audit snapshot tests.
	group["name"] = "Renamed travel team"
	publish()
	invoke(2, 1, nil, codes.OK)
	definition["name"] = "Updated immediately"
	publish()
	received := invoke(2, 1, nil, codes.OK)
	if received.PolicySelection.Policies[0].Policy.Fields["name"].GetStringValue() != "Updated immediately" {
		t.Fatal(received)
	}
	// Legacy, mixed and unknown CF selectors fail before invoking the CE even
	// when an otherwise valid runtime inventory would have matched the request.
	for _, selector := range []map[string]any{
		{"type": "agent", "agent_id": "b"},
		{"type": "agent", "cf_agent_id": cfAgentBID, "agent_id": "b"},
		{"type": "agent", "cf_agent_id": "cccccccc-cccc-4ccc-8ccc-cccccccccccc"},
	} {
		root["destination"] = selector
		publish()
		invoke(2, 1, nil, codes.Internal)
		if lastAudit.FailureCategory != audit.FailurePolicyContext || lastAudit.PolicySelection != nil {
			t.Fatalf("invalid selector was not a policy-context failure: %+v", lastAudit)
		}
	}
	root["destination"] = map[string]any{"type": "agent", "cf_agent_id": cfAgentBID}
	publish()
	// Group/assignment edits take effect with the same MAS updated_at. Remove the
	// child too so the edited root retains valid exception containment.
	group["members"] = []string{}
	contextDoc["assignments"] = []any{root}
	publish()
	if received := invoke(2, 1, nil, codes.OK); received.PolicySelection.Status != "none" {
		t.Fatal(received)
	}
	if received := invoke(1, 1, nil, codes.OK); received.PolicySelection.Status != "none" {
		t.Fatal(received)
	}
	if received := invoke(99, 1, nil, codes.OK); received.PolicySelection.Status != "protocol_unresolved" {
		t.Fatal(received)
	}
	// No context is an incompatible Management version, even for LLM/unknown.
	// Trusted inventory inference must still survive in the failure audit.
	delete(mas, "policy_context")
	publish()
	for _, tc := range []struct {
		protocol  enforcementv1.InteractionProtocol
		wantAudit string
	}{{0, "a2a"}, {1, "llm"}, {2, "a2a"}, {3, "mcp"}, {99, ""}} {
		invoke(tc.protocol, 0, nil, codes.Internal)
		if lastAudit.FailureCategory != audit.FailurePolicyContext || lastAudit.Protocol != tc.wantAudit || lastAudit.PolicySelection != nil {
			t.Fatalf("protocol=%v: incorrect policy-context failure audit: %+v", tc.protocol, lastAudit)
		}
	}
	// A mismatched MAS identity must not supply inventory for inference.
	for _, field := range []string{"id", "workspace_id"} {
		original := mas[field]
		mas[field] = "different-identity"
		publish()
		invoke(0, 0, nil, codes.Internal)
		if lastAudit.FailureCategory != audit.FailurePolicyContext || lastAudit.Protocol != "" {
			t.Fatalf("inferred protocol from mismatched %s: %+v", field, lastAudit)
		}
		mas[field] = original
	}
	contextDoc["schema_version"] = "2"
	mas["policy_context"] = contextDoc
	publish()
	invoke(1, 0, nil, codes.Internal)
	contextDoc["schema_version"] = "1"
	publish()
	invoke(2, 0, map[string]string{"invalid_text": string([]byte{0xff})}, codes.Internal)
	invoke(2, 0, map[string]string{"too_large": strings.Repeat("x", policy.MaxRequestBytes)}, codes.ResourceExhausted)
}
