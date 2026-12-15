// Copyright 2026 Cisco Systems, Inc. and its affiliates
//
// SPDX-License-Identifier: Apache-2.0

package audit

import (
	"encoding/json"
	"fmt"
	"math"
	"reflect"
	"slices"
	"strings"
	"testing"

	cev1 "github.com/ioc-project/cognition-fabric/api/ce/v1"
	"github.com/ioc-project/cognition-fabric/cfn/pkg/policy"
	"google.golang.org/protobuf/types/known/structpb"
)

func specific(t *testing.T, values map[string]any) *structpb.Struct {
	t.Helper()
	s, err := structpb.NewStruct(values)
	if err != nil {
		t.Fatal(err)
	}
	return s
}

func TestCaptureSpecificDetailsValidation(t *testing.T) {
	for _, tc := range []struct {
		name    string
		values  map[string]any
		invalid bool
	}{
		{"nested", map[string]any{"items": []any{1.5, true, nil, map[string]any{"key": "value"}}}, false},
		{"empty", map[string]any{}, false},
		{"NaN", map[string]any{"number": math.NaN()}, true},
		{"positive infinity", map[string]any{"number": math.Inf(1)}, true},
		{"nested negative infinity", map[string]any{"list": []any{math.Inf(-1)}}, true},
		{"NUL value", map[string]any{"value": "before\x00after"}, true},
		{"NUL key", map[string]any{"before\x00after": "value"}, true},
		{"nested NUL", map[string]any{"list": []any{map[string]any{"value": "\x00"}}}, true},
		{"literal escape", map[string]any{`\u0000`: `\u0000`}, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			r := &cev1.EvaluateResponse{Outcome: cev1.Decision_DECISION_DENY, Reason: "core reason", Details: specific(t, tc.values)}
			d := DispositionInformation{}
			err := d.CaptureResponse(r)
			if (err != nil) != tc.invalid {
				t.Fatalf("validation error = %v", err)
			}
			if tc.invalid && (d.CEResponse != nil || !slices.Contains(d.TruncatedFields, "ce_response.details")) {
				t.Fatal("invalid details were not omitted and marked")
			}
			if !tc.invalid && (d.CEResponse == nil || len(d.CEResponse.Details) == 0) {
				t.Fatal("valid details were lost")
			}
			if !tc.invalid {
				var captured map[string]any
				if err := json.Unmarshal(d.CEResponse.Details, &captured); err != nil || !reflect.DeepEqual(captured, tc.values) {
					t.Fatalf("details changed: %s %v", d.CEResponse.Details, err)
				}
			}
			encoded, err := d.Encode()
			if err != nil || !json.Valid(encoded) || d.Reason != "core reason" || d.Outcome != "DECISION_DENY" {
				t.Fatalf("core event lost: %s %v", encoded, err)
			}
		})
	}
}

func TestCaptureDetailsSnapshotAndPresence(t *testing.T) {
	r := &cev1.EvaluateResponse{Details: specific(t, map[string]any{"value": "original"}), DenialReason: cev1.DenialReason_DENIAL_REASON_UNSPECIFIED.Enum(), MissingContextCause: cev1.MissingContextCause_MISSING_CONTEXT_CAUSE_UNSPECIFIED.Enum(), ContextSufficiency: cev1.ContextSufficiency_CONTEXT_SUFFICIENCY_UNSPECIFIED.Enum()}
	d := DispositionInformation{}
	if err := d.CaptureResponse(r); err != nil {
		t.Fatal(err)
	}
	r.Details.Fields["value"] = structpb.NewStringValue("mutated")
	if d.CEResponse.DenialReason != "DENIAL_REASON_UNSPECIFIED" || d.CEResponse.MissingContextCause != "MISSING_CONTEXT_CAUSE_UNSPECIFIED" || d.CEResponse.ContextSufficiency != "CONTEXT_SUFFICIENCY_UNSPECIFIED" || !strings.Contains(string(d.CEResponse.Details), "original") {
		t.Fatal("presence or snapshot lost")
	}
	if err := d.CaptureResponse(&cev1.EvaluateResponse{}); err != nil {
		t.Fatal(err)
	}
	if d.CEResponse != nil {
		t.Fatal("invented diagnostic defaults for an omitted legacy value")
	}
}

func TestCaptureResponseEnvelopeJSONName(t *testing.T) {
	for name, response := range map[string]*cev1.EvaluateResponse{
		"legacy CE": {
			Outcome: cev1.Decision_DECISION_DENY, Reason: "legacy denial", TraceId: "echoed-trace",
			DenialReason: cev1.DenialReason_DENIAL_REASON_DEVIATES_FROM_INTENT.Enum(),
			ChecksRun:    []*cev1.CheckResult{{CheckId: "legacy-check", Passed: false}},
		},
		"CE-owned data": {
			Outcome: cev1.Decision_DECISION_ALLOW, Reason: "allowed", TraceId: "echoed-trace",
			Details: specific(t, map[string]any{"arbitrary": []any{true, nil, "CE value"}}),
		},
	} {
		t.Run(name, func(t *testing.T) {
			info := DispositionInformation{}
			if err := info.CaptureResponse(response); err != nil {
				t.Fatal(err)
			}
			data, err := info.Encode()
			if err != nil {
				t.Fatal(err)
			}
			var payload map[string]json.RawMessage
			if err := json.Unmarshal(data, &payload); err != nil {
				t.Fatal(err)
			}
			if _, ok := payload["ce_details"]; ok {
				t.Fatalf("new record emitted the historical key: %s", data)
			}
			var captured CEResponse
			if err := json.Unmarshal(payload["ce_response"], &captured); err != nil {
				t.Fatalf("new response envelope missing: %s: %v", data, err)
			}
			if captured.TraceID != response.TraceId || (len(captured.Details) > 0) != (response.Details != nil) {
				t.Fatalf("response data changed: %s", data)
			}
			if name == "legacy CE" && (captured.DenialReason != "DENIAL_REASON_DEVIATES_FROM_INTENT" || len(captured.ChecksRun) != 1) {
				t.Fatalf("legacy CE fields lost during audit rename: %s", data)
			}
		})
	}
}

func TestCombinedDetailsBudget(t *testing.T) {
	for _, offset := range []int{-1, 0, 1} {
		t.Run(string(rune('b'+offset)), func(t *testing.T) {
			// Build the exact encoded envelope length, not the unescaped input length.
			raw, _ := json.Marshal(map[string]any{"value": ""})
			base, _ := json.Marshal(CEResponse{Timestamp: "keep", TraceID: "trace", Details: raw})
			payload := strings.Repeat("x", MaxCEResponseBytes-len(base)+offset)
			r := &cev1.EvaluateResponse{Timestamp: "keep", TraceId: "trace", Details: specific(t, map[string]any{"value": payload})}
			d := DispositionInformation{}
			err := d.CaptureResponse(r)
			if (err != nil) != (offset > 0) {
				t.Fatalf("unexpected budget result: %v", err)
			}
			if d.CEResponse.Timestamp != "keep" || d.CEResponse.TraceID != "trace" {
				t.Fatal("legacy metadata dropped before new details")
			}
			encoded, _ := json.Marshal(d.CEResponse)
			if len(encoded) > MaxCEResponseBytes {
				t.Fatal("budget exceeded")
			}
			if (len(d.CEResponse.Details) == 0) != (offset > 0) {
				t.Fatal("incorrect details omission")
			}
		})
	}
	for _, checks := range [][]*cev1.CheckResult{nil, {}, {{CheckId: "keep", Passed: true}}} {
		d := DispositionInformation{}
		err := d.CaptureResponse(&cev1.EvaluateResponse{Timestamp: "keep", ChecksRun: checks, Details: specific(t, map[string]any{"value": strings.Repeat("\x01", MaxCEResponseBytes)})})
		if err == nil || d.CEResponse.Timestamp != "keep" || len(d.CEResponse.ChecksRun) != len(checks) {
			t.Fatal("empty/checks trimming or escaping regression")
		}
	}
}

func TestBudgetEncodingFailureAndTerminalFallback(t *testing.T) {
	d := DispositionInformation{}
	got, err := d.boundCEResponse(&CEResponse{Timestamp: "keep", Details: json.RawMessage(`{`)})
	if err == nil || got == nil || got.Timestamp != "keep" || len(got.Details) != 0 {
		t.Fatal("encoding error accepted as zero bytes")
	}
	got, err = d.boundCEResponse(&CEResponse{DenialReason: strings.Repeat("x", MaxCEResponseBytes+1)})
	if err == nil || got != nil || !slices.Contains(d.TruncatedFields, "ce_response") {
		t.Fatal("terminal fallback did not omit optional envelope")
	}
}

func TestPolicySelectionAuditPreservesDeclaredCFAgentUUIDs(t *testing.T) {
	const policyID = "11111111-1111-4111-8111-111111111111"
	const assignmentID = "22222222-2222-4222-8222-222222222222"
	const sourceID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
	const destinationID = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
	definition, err := structpb.NewStruct(map[string]any{"id": policyID})
	if err != nil {
		t.Fatal(err)
	}
	scope := policy.AssignmentScope{Effect: "deny",
		PolicyID: policyID, Protocol: "a2a", Coverage: "response",
		Source:      policy.SelectorSnapshot{Type: "agent", CFAgentID: sourceID},
		Destination: policy.SelectorSnapshot{Type: "agent", CFAgentID: destinationID},
	}
	selection := &cev1.PolicySelection{SchemaVersion: "1", Status: "matched", Policies: []*cev1.PolicyApplication{{Effect: "deny", AssignmentId: assignmentID, Coverage: "response", Policy: definition}}}
	info := &DispositionInformation{SourceAgentID: "runtime-a", DestinationID: "runtime-b", DestinationAgentID: "runtime-b"}
	if err := info.CapturePolicySelection(selection, func(string) (policy.AssignmentScope, bool) { return scope, true }); err != nil {
		t.Fatal(err)
	}
	scope.Source.CFAgentID = destinationID
	encoded, err := json.Marshal(info)
	if err != nil {
		t.Fatal(err)
	}
	for _, expected := range []string{
		`"source":{"type":"agent","cf_agent_id":"` + sourceID + `"}`,
		`"destination":{"type":"agent","cf_agent_id":"` + destinationID + `"}`,
		`"source_agent_id":"runtime-a"`, `"destination_id":"runtime-b"`, `"destination_agent_id":"runtime-b"`,
	} {
		if !strings.Contains(string(encoded), expected) {
			t.Fatalf("missing declared selector or runtime metadata %s: %s", expected, encoded)
		}
	}
	if strings.Contains(string(encoded), `"agent_id"`) {
		t.Fatalf("direct selector was serialized under the runtime identity key: %s", encoded)
	}
	if info.PolicySelection.Policies[0].Effect != "deny" {
		t.Fatal("audit did not capture the effective assignment decision")
	}
	selection.Policies[0].Effect = "allow"
	if err := info.CapturePolicySelection(selection, func(string) (policy.AssignmentScope, bool) { return scope, true }); err == nil {
		t.Fatal("accepted an envelope/snapshot decision mismatch")
	}
	if info.PolicySelection.Policies[0].Effect != "deny" {
		t.Fatal("failed capture changed a previously captured decision")
	}
}

// A delivered envelope and its audit must not retain shared mutable data or
// silently omit identifiers when the independent selection budget is exceeded.
func TestPolicySelectionAuditSnapshotAndBounds(t *testing.T) {
	const id = "11111111-1111-4111-8111-111111111111"
	makeApplication := func(n int) *cev1.PolicyApplication {
		definition, _ := structpb.NewStruct(map[string]any{"id": id, "extensions": map[string]any{"secret": "not for audit"}})
		return &cev1.PolicyApplication{Effect: "deny", AssignmentId: fmt.Sprintf("22222222-2222-4222-8222-%012d", n), Coverage: "any", Policy: definition}
	}
	scope := policy.AssignmentScope{Effect: "deny", PolicyID: id, Protocol: "a2a", Coverage: "any", Source: policy.SelectorSnapshot{Type: "group", GroupID: id, GroupName: strings.Repeat("<", 255)}, Destination: policy.SelectorSnapshot{Type: "group", GroupID: id, GroupName: strings.Repeat("<", 255)}}
	lookup := func(string) (policy.AssignmentScope, bool) { return scope, true }
	selection := &cev1.PolicySelection{SchemaVersion: "1", Status: "matched", Policies: []*cev1.PolicyApplication{makeApplication(0)}}
	originalID := selection.Policies[0].AssignmentId
	info := new(DispositionInformation)
	if err := info.CapturePolicySelection(selection, lookup); err != nil {
		t.Fatal(err)
	}
	selection.Policies[0].AssignmentId = "changed"
	scope.Source.GroupName = "renamed after selection"
	encoded, err := json.Marshal(info.PolicySelection)
	if err != nil {
		t.Fatal(err)
	}
	if strings.Contains(string(encoded), "changed") || strings.Contains(string(encoded), "secret") || info.PolicySelection.Policies[0].AssignmentID != originalID || info.PolicySelection.Policies[0].Source.GroupName != strings.Repeat("<", 255) {
		t.Fatal("audit snapshot retained mutable input")
	}
	scope.Source.GroupName = strings.Repeat("<", 255)
	selection.Policies = nil
	for n := 0; n < 128; n++ {
		selection.Policies = append(selection.Policies, makeApplication(n))
	}
	if err := info.CapturePolicySelection(selection, lookup); err != nil {
		t.Fatal(err)
	}
	encoded, err = json.Marshal(info.PolicySelection)
	if err != nil {
		t.Fatal(err)
	}
	if len(info.PolicySelection.Policies) != 128 || len(encoded) > MaxPolicySelectionBytes {
		t.Fatal("truncated valid maximum-label selection")
	}
	selection.Policies = append(selection.Policies, makeApplication(128))
	if err := new(DispositionInformation).CapturePolicySelection(selection, lookup); err == nil {
		t.Fatal("oversized selection accepted")
	}
	if err := new(DispositionInformation).CapturePolicySelection(nil, lookup); err == nil {
		t.Fatal("absent selection accepted")
	}
	selection = &cev1.PolicySelection{SchemaVersion: "1", Status: "none"}
	if err := info.CapturePolicySelection(selection, nil); err != nil {
		t.Fatal(err)
	}
	if info.PolicySelection.Policies == nil {
		t.Fatal("empty audit must encode an array")
	}
	selection = &cev1.PolicySelection{SchemaVersion: "1", Status: "matched", Policies: []*cev1.PolicyApplication{makeApplication(0)}}
	for _, tc := range []struct {
		name   string
		lookup func(string) (policy.AssignmentScope, bool)
	}{
		{"missing lookup", nil},
		{"missing assignment", func(string) (policy.AssignmentScope, bool) { return policy.AssignmentScope{Effect: "deny"}, false }},
		{"different policy", func(string) (policy.AssignmentScope, bool) { s := scope; s.PolicyID = "other"; return s, true }},
		{"different coverage", func(string) (policy.AssignmentScope, bool) { s := scope; s.Coverage = "response"; return s, true }},
		{"wrong parent", func(string) (policy.AssignmentScope, bool) { s := scope; s.ParentID = id; return s, true }},
		{"over byte budget", func(string) (policy.AssignmentScope, bool) {
			s := scope
			s.Source.GroupName = strings.Repeat("x", MaxPolicySelectionBytes)
			return s, true
		}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if err := new(DispositionInformation).CapturePolicySelection(selection, tc.lookup); err == nil {
				t.Fatal("invalid snapshot accepted")
			}
		})
	}
}
