// Copyright 2026 Cisco Systems, Inc. and its affiliates
//
// SPDX-License-Identifier: Apache-2.0

package correlation

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"time"

	cev1 "github.com/ioc-project/cognition-fabric/api/ce/v1"
	"github.com/ioc-project/cognition-fabric/samples/demo-ce/internal/engine/evidence"
	"github.com/ioc-project/cognition-fabric/samples/demo-ce/internal/oxp"
	"github.com/ioc-project/cognition-fabric/samples/demo-ce/pkg/config"
)

func outputInvalid(reason string) error { return fmt.Errorf("%w: %s", oxp.ErrInvalidContext, reason) }

func (j *Judge) evaluateOutput(ctx context.Context, r *cev1.EvaluateRequest, out *cev1.EvaluateResponse, rules []evidence.Rule) *cev1.EvaluateResponse {
	if j.Client == nil || r.Extra[config.ResponsePhaseKey] != config.ResponsePhase || r.Extra["ioc.item.kind"] != "l9_message" || r.Extra["ioc.observe.session_id"] == "" || r.Extra[ExtraEventID] == "" || r.Extra["ioc.observe.message_id"] == "" {
		return evidence.MissingContext(out, cev1.MissingContextCause_MISSING_CONTEXT_CAUSE_GAP, "response requires SCOPE and exact SDK request references")
	}
	wait, cancel := context.WithTimeout(ctx, j.Wait)
	defer cancel()
	delay := j.RetryWait
	if delay <= 0 {
		delay = 200 * time.Millisecond
	}
	for wait.Err() == nil {
		text, eventID, err := j.responseOutput(wait, r)
		if err == nil && wait.Err() == nil {
			out.ContextSufficiency = cev1.ContextSufficiency_CONTEXT_SUFFICIENCY_COMPLETE.Enum()
			out.ChecksRun = append(out.ChecksRun, &cev1.CheckResult{CheckId: "SDK_AGENT_OUTPUT", Passed: true, Reason: "server topology.node.completed " + eventID + " bound to SDK request by message, trace, session and parent spans"})
			return j.decide(wait, out, rules, []evidence.Text{{Role: evidence.RoleToolInput, Text: text}}, "SDK agent.output of the causally selected server execution")
		}
		if errors.Is(err, oxp.ErrInvalidContext) {
			return evidence.MissingContext(out, cev1.MissingContextCause_MISSING_CONTEXT_CAUSE_GAP, err.Error())
		}
		timer := time.NewTimer(delay)
		select {
		case <-wait.Done():
			timer.Stop()
		case <-timer.C:
		}
	}
	return evidence.MissingContext(out, cev1.MissingContextCause_MISSING_CONTEXT_CAUSE_RACE, "SDK server output was not available before the response decision deadline")
}

// This deliberately supports the observed non-streaming A2A server shape only:
// SDK send span -> on_message_send handler -> one direct agent execution.
// No latest-event, timestamp, text matching, ancestor-input or inbox fallback.
func (j *Judge) responseOutput(ctx context.Context, r *cev1.EvaluateRequest) (string, string, error) {
	session, message := r.Extra["ioc.observe.session_id"], r.Extra["ioc.observe.message_id"]
	bound := func(e oxp.RealtimeEvent, span string) bool {
		return e.TraceID == r.TraceId && e.SpanID == span && e.SessionID == session
	}
	data := func(e oxp.RealtimeEvent) (map[string]any, error) {
		var v struct {
			Data map[string]any `json:"data"`
		}
		if json.Unmarshal(e.Raw, &v) != nil || v.Data == nil {
			return nil, outputInvalid("malformed SDK event")
		}
		return v.Data, nil
	}
	sent, err := j.Client.Event(ctx, r.Extra[ExtraEventID])
	if err != nil {
		return "", "", err
	}
	sd, err := data(sent)
	if err != nil {
		return "", "", err
	}
	if sent.Type != "a2a.message.sent" || !bound(sent, r.SpanId) || sd["message_id"] != message {
		return "", "", outputInvalid("SDK request event identity mismatch")
	}
	received, err := j.Client.SpanEvents(ctx, r.SpanId, "a2a.message.received")
	if err != nil {
		return "", "", err
	}
	if len(received) == 0 {
		return "", "", oxp.ErrEventPending
	}
	if len(received) != 1 {
		return "", "", outputInvalid("ambiguous server receive events")
	}
	rx := received[0]
	rd, err := data(rx)
	if err != nil {
		return "", "", err
	}
	agentName, _ := rd["target_agent"].(string)
	if rx.Type != "a2a.message.received" || !bound(rx, r.SpanId) || rx.ParentID != sent.ID || rd["message_id"] != message || agentName == "" {
		return "", "", outputInvalid("server receive does not match SDK request")
	}
	spans, err := j.Client.SessionSpans(ctx, session)
	if err != nil {
		return "", "", err
	}
	var handlers, agents []oxp.Span
	for _, s := range spans {
		if s.ParentID == r.SpanId && s.Type == "on_message_send" && strings.HasPrefix(s.Name, "a2a.server.") && strings.HasSuffix(s.Name, ".on_message_send") {
			handlers = append(handlers, s)
		}
	}
	if len(handlers) == 0 {
		return "", "", oxp.ErrContextPending
	}
	if len(handlers) != 1 {
		return "", "", outputInvalid("ambiguous A2A server handlers")
	}
	for _, s := range spans {
		if s.ParentID == handlers[0].ID && s.Type == "agent" {
			agents = append(agents, s)
		}
	}
	if len(agents) == 0 {
		return "", "", oxp.ErrContextPending
	}
	if len(agents) != 1 {
		return "", "", outputInvalid("ambiguous server agent executions")
	}
	agent := agents[0]
	name, ok := attribute(agent, "ioa_observe.entity.name")
	if !ok || name != agentName {
		return "", "", outputInvalid("server agent name mismatch")
	}
	events, err := j.Client.SpanEvents(ctx, agent.ID, "topology.node.completed")
	if err != nil {
		return "", "", err
	}
	if len(events) == 0 {
		return "", "", oxp.ErrEventPending
	}
	if len(events) != 1 {
		return "", "", outputInvalid("ambiguous server completion events")
	}
	complete := events[0]
	cd, err := data(complete)
	if err != nil {
		return "", "", err
	}
	ca, ok := cd["agent"].(map[string]any)
	if complete.Type != "topology.node.completed" || !bound(complete, agent.ID) || !ok || ca["name"] != agentName {
		return "", "", outputInvalid("server completion identity mismatch")
	}
	// SDK output is JSON serialized text, exposed by SCOPE as data.output.
	output, ok := cd["output"].(string)
	if !ok {
		return "", "", outputInvalid("server completion has no text output")
	}
	// Remove only the SDK's string wrapper. Returned text can itself be valid
	// JSON (including "null" or quoted text), and must reach the rules unchanged.
	var decoded *string
	if json.Unmarshal([]byte(output), &decoded) == nil && decoded != nil {
		output = *decoded
	}
	return output, complete.ID, nil
}
