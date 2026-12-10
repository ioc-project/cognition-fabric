// Copyright 2026 Cisco Systems, Inc. and its affiliates
//
// SPDX-License-Identifier: Apache-2.0

package engine

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	cev1 "github.com/ioc-project/cognition-fabric/api/ce/v1"
	"github.com/ioc-project/cognition-fabric/samples/demo-ce/internal/oxp"
	"github.com/ioc-project/cognition-fabric/samples/demo-ce/pkg/config"
	"google.golang.org/protobuf/proto"
)

func TestResponsePhaseCannotFallBackToIdentityAllow(t *testing.T) {
	e := New(config.Set{Single: &config.Config{Rules: []config.Rule{{ID: "ALLOW", Effect: "ALLOW", Sources: []string{"caller"}, Destinations: []string{"target"}}}}}, Options{MasID: func() (string, error) { return "mas", nil }})
	r := spanRequest(span)
	r.Extra["ioc.enforcement.phase"] = "a2a_response"
	out, err := e.Evaluate(context.Background(), r)
	if err != nil || out.Outcome != cev1.Decision_DECISION_DENY {
		t.Fatalf("response without an output rule must fail closed: %v %v", out, err)
	}
}

// The request span is deliberately absent: it can still be open while Envoy holds
// the response. Only the server's completed spans are needed from the session.
func outputHandler(mode string, returnedText ...string) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		event := func(id, typ, sid, parent string, data map[string]any) map[string]any {
			return map[string]any{"event_id": id, "type": typ, "correlation": map[string]any{"trace_id": trace, "span_id": sid, "parent_event_id": parent}, "session": map[string]any{"id": sessionID}, "data": data}
		}
		encode := func(v any) { _ = json.NewEncoder(w).Encode(v) }
		if strings.Contains(r.URL.Path, "/sessions/") {
			rows := []any{}
			for i := 1; i <= 2; i++ {
				anchor := fmt.Sprintf("%016x", i)
				handler := fmt.Sprintf("%016x", i+10)
				agent := fmt.Sprintf("%016x", i+20)
				if mode == "missing" && i == 1 {
					continue
				}
				h := evidenceSpan(handler, anchor, "on_message_send", nil)
				if mode == "wrong_parent" && i == 1 {
					h["parent_span_id"] = "ffffffffffffffff"
				}
				h["span_name"] = "a2a.server.request_handlers.default_request_handler_v2.DefaultRequestHandlerV2.on_message_send"
				rows = append(rows, h, evidenceSpan(agent, handler, "agent", map[string]string{"ioa_observe.entity.name": "Schedule Agent"}))
			}
			encode(map[string]any{"spans": rows})
			return
		}
		for i := 1; i <= 2; i++ {
			anchor := fmt.Sprintf("%016x", i)
			agent := fmt.Sprintf("%016x", i+20)
			sent := fmt.Sprintf("sent-%d", i)
			message := fmt.Sprintf("message-%d", i)
			if strings.HasSuffix(r.URL.Path, "/events/"+sent) {
				e := event(sent, "a2a.message.sent", anchor, "", map[string]any{"message_id": message, "target_agent": "Schedule Agent"})
				if mode == "wrong_trace" {
					e["correlation"].(map[string]any)["trace_id"] = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
				}
				if mode == "wrong_session" {
					e["session"].(map[string]any)["id"] = "other"
				}
				if mode == "wrong_message" {
					e["data"].(map[string]any)["message_id"] = "other"
				}
				encode(e)
				return
			}
			if strings.Contains(r.URL.Path, "/spans/"+anchor+"/") {
				encode(map[string]any{"events": []any{event("received-"+sent, "a2a.message.received", anchor, sent, map[string]any{"message_id": message, "target_agent": "Schedule Agent"})}, "has_more": false})
				return
			}
			if strings.Contains(r.URL.Path, "/spans/"+agent+"/") {
				output := "ordinary trip"
				if i == 2 {
					output = "secret-value"
				}
				if len(returnedText) > 0 {
					output = returnedText[0]
				}
				serialized, _ := json.Marshal(output) // The SDK serializes agent text once.
				events := []any{event("completed-"+sent, "topology.node.completed", agent, "", map[string]any{"agent": map[string]any{"name": "Schedule Agent"}, "output": string(serialized)})}
				if mode == "missing_output" {
					delete(events[0].(map[string]any)["data"].(map[string]any), "output")
				}
				if mode == "foreign_completion" {
					events[0].(map[string]any)["correlation"].(map[string]any)["trace_id"] = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
				}
				if mode == "duplicate" {
					events = append(events, event("different-completion", "topology.node.completed", agent, "", map[string]any{"agent": map[string]any{"name": "Schedule Agent"}, "output": output}))
				}
				encode(map[string]any{"events": events, "has_more": false})
				return
			}
		}
		http.NotFound(w, r)
	}
}

func TestSDKOutputPreservesLiteralTextForContentRules(t *testing.T) {
	for _, tc := range []struct {
		name, text, pattern string
		want                cev1.Decision
	}{
		{"literal_null", "null", "null", cev1.Decision_DECISION_DENY},
		{"literal_quotes", `"secret-value"`, `^"secret-value"$`, cev1.Decision_DECISION_DENY},
		{"quotes_are_significant", `"ordinary"`, `^ordinary$`, cev1.Decision_DECISION_ALLOW},
		{"empty_text", "", "null", cev1.Decision_DECISION_ALLOW},
	} {
		t.Run(tc.name, func(t *testing.T) {
			srv := httptest.NewServer(outputHandler("valid", tc.text))
			defer srv.Close()
			e := New(config.Set{Single: &config.Config{
				Rules: []config.Rule{{ID: "ALLOW_ROUTE", Effect: "ALLOW", Sources: []string{"caller"}, Destinations: []string{"target"}}},
				ContentRules: []config.ContentRule{{ID: "LITERAL_OUTPUT", Pattern: tc.pattern,
					Evidence: config.EvidenceA2AResponseOutput, Destinations: []string{"target"}}},
			}}, Options{MasID: func() (string, error) { return "mas", nil }, OXPURL: srv.URL, Wait: time.Second})
			out, err := e.Evaluate(context.Background(), outputRequest(1))
			if err != nil {
				t.Fatal(err)
			}
			contextState := diagnostics(t, out).GetContextSufficiency()
			if out.Outcome != tc.want || contextState != cev1.ContextSufficiency_CONTEXT_SUFFICIENCY_COMPLETE {
				t.Fatalf("text %q, pattern %q: want %v with complete context, got %v (context %v)", tc.text, tc.pattern, tc.want, out.Outcome, contextState)
			}
		})
	}
}
func outputRequest(i int) *cev1.EvaluateRequest {
	r := spanRequest(fmt.Sprintf("%016x", i))
	r.Extra["ioc.enforcement.phase"] = "a2a_response"
	r.Extra["ioc.item.kind"] = "l9_message"
	r.Extra["ioc.observe.event_id"] = fmt.Sprintf("sent-%d", i)
	r.Extra["ioc.observe.message_id"] = fmt.Sprintf("message-%d", i)
	return r
}
func TestSDKOutputSeparatesConcurrentCallsInOneTraceAndSession(t *testing.T) {
	e := spanEngine(t, "a2a_response_output", time.Second, outputHandler("valid"))
	var wg sync.WaitGroup
	for i := 1; i <= 2; i++ {
		wg.Go(func() {
			out, err := e.Evaluate(context.Background(), outputRequest(i))
			want := cev1.Decision_DECISION_ALLOW
			if i == 2 {
				want = cev1.Decision_DECISION_DENY
			}
			if err != nil || out.Outcome != want || (i == 2 && !strings.Contains(out.Reason, "NO_SECRET")) {
				t.Errorf("call %d: %v %v", i, out, err)
			}
		})
	}
	wg.Wait()
}
func TestSDKOutputFailsClosedOnMissingOrContradictoryEvidence(t *testing.T) {
	for _, mode := range []string{"missing", "wrong_trace", "wrong_session", "wrong_message", "wrong_parent", "missing_output", "foreign_completion", "duplicate"} {
		t.Run(mode, func(t *testing.T) {
			e := spanEngine(t, "a2a_response_output", 60*time.Millisecond, outputHandler(mode))
			start := time.Now()
			out, err := e.Evaluate(context.Background(), outputRequest(1))
			if err != nil || out.Outcome != cev1.Decision_DECISION_DENY || diagnostics(t, out).GetDenialReason() != cev1.DenialReason_DENIAL_REASON_MISSING_CONTEXT {
				t.Fatalf("%v %v", out, err)
			}
			if time.Since(start) > time.Second {
				t.Fatal("context timeout not bounded")
			}
		})
	}
}

func TestSDKOutputHonorsCallerCancellation(t *testing.T) {
	e := spanEngine(t, "a2a_response_output", time.Second, outputHandler("missing"))
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Millisecond)
	defer cancel()
	start := time.Now()
	out, err := e.Evaluate(ctx, outputRequest(1))
	if err != nil || out.Outcome != cev1.Decision_DECISION_DENY || time.Since(start) > 300*time.Millisecond {
		t.Fatalf("%v %v", out, err)
	}
}

func TestSDKOutputWaitsForServerSpansWithoutWaitingForCallerSpan(t *testing.T) {
	var polls atomic.Int32
	ready := outputHandler("valid")
	e := spanEngine(t, "a2a_response_output", time.Second, func(w http.ResponseWriter, r *http.Request) {
		if strings.Contains(r.URL.Path, "/sessions/") && polls.Add(1) < 3 {
			_ = json.NewEncoder(w).Encode(map[string]any{"spans": []any{}})
			return
		}
		ready(w, r)
	})
	out, err := e.Evaluate(context.Background(), outputRequest(1))
	if err != nil || out.Outcome != cev1.Decision_DECISION_ALLOW || polls.Load() < 3 {
		t.Fatalf("%v %v polls=%d", out, err, polls.Load())
	}
}
func TestOutputRulesAreNotEvaluatedForRequests(t *testing.T) {
	e := spanEngine(t, "a2a_response_output", time.Second, func(w http.ResponseWriter, r *http.Request) {
		t.Error("request used response reader")
		http.Error(w, "unexpected", 500)
	})
	r := outputRequest(1)
	delete(r.Extra, "ioc.enforcement.phase")
	out, err := e.Evaluate(context.Background(), r)
	if err != nil || out.Outcome != cev1.Decision_DECISION_ALLOW {
		t.Fatalf("%v %v", out, err)
	}
}

func TestResponseActionClassCannotBypassOutputChecks(t *testing.T) {
	e := spanEngine(t, "a2a_response_output", time.Second, outputHandler("valid"))
	r := outputRequest(2)
	r.ActionClass = cev1.ActionClass_ACTION_CLASS_AGENT_RESPONSE
	out, err := e.Evaluate(context.Background(), r)
	if err != nil || out.Outcome != cev1.Decision_DECISION_DENY || !strings.Contains(out.Reason, "NO_SECRET") {
		t.Fatalf("output check bypassed: %v %v", out, err)
	}
}

func typedA2ARequest(call int, direction cev1.Direction) *cev1.EvaluateRequest {
	r := outputRequest(call)
	r.Protocol = cev1.InteractionProtocol_INTERACTION_PROTOCOL_A2A
	r.Direction = direction
	r.SourceAgentId = "moderator"
	r.DestinationId = proto.String("schedule")
	delete(r.Extra, config.ResponsePhaseKey)
	return r
}

func typedA2AEngine(t *testing.T, mode string, wait time.Duration, store *oxp.Store) *Router {
	t.Helper()
	srv := httptest.NewServer(outputHandler(mode))
	t.Cleanup(srv.Close)
	return New(config.Set{Single: &config.Config{
		Rules: []config.Rule{
			{ID: "DELEGATE", Effect: "ALLOW", Sources: []string{"moderator"}, Destinations: []string{"schedule"}},
			{ID: "DELIVER", Effect: "ALLOW", Sources: []string{"schedule"}, Destinations: []string{"moderator"}},
		},
		ContentRules: []config.ContentRule{{ID: "NO_SECRET", Evidence: config.EvidenceA2AResponseOutput,
			Sources: []string{"schedule"}, Destinations: []string{"moderator"}, Pattern: "secret-value"}},
	}}, Options{MasID: func() (string, error) { return "mas", nil }, OXPURL: srv.URL, Wait: wait, Store: store})
}

func TestTypedA2ARoundTrip(t *testing.T) {
	var logs bytes.Buffer
	previous := slog.Default()
	slog.SetDefault(slog.New(slog.NewJSONHandler(&logs, nil)))
	defer slog.SetDefault(previous)
	var writes atomic.Int32
	store := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method == http.MethodGet {
			fmt.Fprint(w, `{"findings":[]}`)
			return
		}
		var finding map[string]any
		if err := json.NewDecoder(r.Body).Decode(&finding); err != nil || finding["source_agent_id"] != "moderator" || finding["destination_agent_id"] != "schedule" {
			t.Errorf("stored caller/callee: %v (%v)", finding, err)
		}
		writes.Add(1)
		fmt.Fprint(w, `{"success":true}`)
	}))
	defer store.Close()
	e := typedA2AEngine(t, "valid", time.Second, &oxp.Store{Base: store.URL, Client: store.Client()})
	request := typedA2ARequest(1, cev1.Direction_DIRECTION_REQUEST)
	out, err := e.Evaluate(context.Background(), request)
	if err != nil || out.GetOutcome() != cev1.Decision_DECISION_ALLOW || diagnostics(t, out).ChecksRun[0].CheckId != "DELEGATE" {
		t.Fatalf("request: %v %v", out, err)
	}
	var wg sync.WaitGroup
	for i := 1; i <= 2; i++ {
		wg.Go(func() {
			r := typedA2ARequest(i, cev1.Direction_DIRECTION_RESPONSE)
			before := proto.Clone(r)
			out, err := e.Evaluate(context.Background(), r)
			want := cev1.Decision_DECISION_ALLOW
			if i == 2 {
				want = cev1.Decision_DECISION_DENY
			}
			if err != nil || out.GetOutcome() != want || !proto.Equal(before, r) {
				t.Errorf("response %d: %v %v, request %v", i, out, err, r)
				return
			}
			d := diagnostics(t, out)
			if d.GetContextSufficiency() != cev1.ContextSufficiency_CONTEXT_SUFFICIENCY_COMPLETE || d.ChecksRun[0].CheckId != "DELIVER" || d.ChecksRun[1].CheckId != "SDK_AGENT_OUTPUT" {
				t.Errorf("response %d checks: %v", i, d)
			}
		})
	}
	wg.Wait()
	dec := json.NewDecoder(&logs)
	audits := 0
	for dec.More() {
		var row map[string]any
		if err := dec.Decode(&row); err != nil {
			t.Fatal(err)
		}
		if row["event"] == "evaluation.complete" {
			audits++
			if row["source_agent_id"] != "moderator" || row["destination_id"] != "schedule" {
				t.Fatalf("audited caller/callee: %v", row)
			}
		}
	}
	if audits != 3 {
		t.Fatalf("expected three audit decisions, got %d", audits)
	}
	if writes.Load() != 3 {
		t.Fatalf("expected three findings, got %d", writes.Load())
	}
}

func TestTypedA2AResponseBoundaries(t *testing.T) {
	e := typedA2AEngine(t, "missing", 60*time.Millisecond, nil)
	r := typedA2ARequest(1, cev1.Direction_DIRECTION_RESPONSE)
	out, err := e.Evaluate(context.Background(), r)
	if err != nil || out.GetOutcome() != cev1.Decision_DECISION_DENY || diagnostics(t, out).GetMissingContextCause() != cev1.MissingContextCause_MISSING_CONTEXT_CAUSE_RACE {
		t.Fatalf("missing output: %v %v", out, err)
	}
	e = typedA2AEngine(t, "valid", time.Second, nil)
	r.Direction = cev1.Direction_DIRECTION_REQUEST
	r.Extra[config.ResponsePhaseKey] = config.ResponsePhase
	out, err = e.Evaluate(context.Background(), r)
	if err != nil || out.GetOutcome() != cev1.Decision_DECISION_DENY {
		t.Fatalf("contradictory phase: %v %v", out, err)
	}
	r.Direction = cev1.Direction_DIRECTION_UNSPECIFIED
	r.SourceAgentId, r.DestinationId = "schedule", proto.String("moderator")
	out, err = e.Evaluate(context.Background(), r)
	if err != nil || out.GetOutcome() != cev1.Decision_DECISION_ALLOW || diagnostics(t, out).GetContextSufficiency() != cev1.ContextSufficiency_CONTEXT_SUFFICIENCY_COMPLETE {
		t.Fatalf("legacy return pair: %v %v", out, err)
	}
}

func TestResponseDirectionRequiresA2A(t *testing.T) {
	e := typedA2AEngine(t, "valid", time.Second, nil)
	for _, protocol := range []cev1.InteractionProtocol{
		cev1.InteractionProtocol_INTERACTION_PROTOCOL_UNSPECIFIED,
		cev1.InteractionProtocol_INTERACTION_PROTOCOL_MCP,
		cev1.InteractionProtocol_INTERACTION_PROTOCOL_LLM,
	} {
		t.Run(protocol.String(), func(t *testing.T) {
			r := typedA2ARequest(1, cev1.Direction_DIRECTION_RESPONSE)
			r.Protocol = protocol
			out, err := e.Evaluate(context.Background(), r)
			if err != nil || out.GetOutcome() != cev1.Decision_DECISION_DENY || diagnostics(t, out).GetMissingContextCause() != cev1.MissingContextCause_MISSING_CONTEXT_CAUSE_GAP {
				t.Fatalf("unsupported response protocol: %v %v", out, err)
			}
		})
	}
}
