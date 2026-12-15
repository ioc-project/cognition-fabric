// Copyright 2026 Cisco Systems, Inc. and its affiliates
//
// SPDX-License-Identifier: Apache-2.0

package policy

import (
	"encoding/json"
	"os"
	"reflect"
	"testing"

	cev1 "github.com/ioc-project/cognition-fabric/api/ce/v1"
	"google.golang.org/protobuf/encoding/protojson"
	"google.golang.org/protobuf/proto"
)

func TestManagementProducedPolicyContextContract(t *testing.T) {
	// The Management API test produces and verifies this same fixture through
	// its actual REST routes. Keep this independent of handwritten Go contexts.
	data, err := os.ReadFile("../../../api/mgmt/testdata/policy-context-v1.json")
	if err != nil {
		t.Fatal(err)
	}
	var mas struct {
		ID      string          `json:"id"`
		Agents  json.RawMessage `json:"agents"`
		Servers json.RawMessage `json:"mcp_servers"`
		Context json.RawMessage `json:"policy_context"`
	}
	if err := json.Unmarshal(data, &mas); err != nil {
		t.Fatal(err)
	}
	snapshot, err := Decode(mas.ID, mas.Context, mas.Agents, mas.Servers)
	if err != nil {
		t.Fatal(err)
	}
	var context struct {
		Policies    []map[string]any `json:"policies"`
		Assignments []assignment     `json:"assignments"`
	}
	if err := json.Unmarshal(mas.Context, &context); err != nil {
		t.Fatal(err)
	}
	definitions := map[string]map[string]any{}
	for _, value := range context.Policies {
		definitions[value["id"].(string)] = value
	}
	assignments := map[string]assignment{}
	for _, value := range context.Assignments {
		assignments[value.ID] = value
	}
	const parent = "00000009-1111-4111-8111-111111111111"
	const child = "0000000a-1111-4111-8111-111111111111"
	const mcp = "0000000b-1111-4111-8111-111111111111"
	const server = "00000005-1111-4111-8111-111111111111"
	for _, tc := range []struct {
		name                                 string
		protocol                             cev1.InteractionProtocol
		direction                            cev1.Direction
		source, destination, root, exception string
	}{
		{"a2a request", 2, 1, "initiator", "receiver", parent, ""},
		{"a2a response with exception", 2, 2, "initiator", "receiver", parent, child},
		{"unknown direction excludes narrow exception", 2, 0, "initiator", "receiver", parent, ""},
		{"group nonmember", 2, 1, "receiver", "receiver", "", ""},
		{"mcp request", 3, 1, "initiator", server, mcp, ""},
		{"mcp response", 3, 2, "initiator", server, mcp, ""},
		{"mcp wrong endpoint", 3, 1, "initiator", "receiver", "", ""},
		{"llm remains empty", 1, 1, "initiator", "receiver", "", ""},
	} {
		t.Run(tc.name, func(t *testing.T) {
			selection := snapshot.Select(tc.protocol, tc.direction, tc.source, tc.destination)
			if tc.root == "" {
				if selection.Status != "none" || len(selection.Policies) != 0 {
					t.Fatal(selection)
				}
				return
			}
			if selection.Status != "matched" || len(selection.Policies) != 1 {
				t.Fatal(selection)
			}
			check := func(got *cev1.PolicyApplication, id string) {
				t.Helper()
				want := assignments[id]
				if got.AssignmentId != id || got.Coverage != want.Coverage || got.Effect != want.Effect || !reflect.DeepEqual(got.Policy.AsMap(), definitions[want.PolicyID]) {
					t.Fatalf("REST definition/assignment changed in CE envelope: %v", got)
				}
			}
			root := selection.Policies[0]
			check(root, tc.root)
			if tc.exception == "" {
				if len(root.Exceptions) != 0 {
					t.Fatal(root.Exceptions)
				}
			} else {
				if len(root.Exceptions) != 1 {
					t.Fatal(root.Exceptions)
				}
				check(root.Exceptions[0], tc.exception)
			}
			encoded, err := protojson.Marshal(selection)
			if err != nil {
				t.Fatal(err)
			}
			received := new(cev1.PolicySelection)
			if err := protojson.Unmarshal(encoded, received); err != nil {
				t.Fatal(err)
			}
			if !proto.Equal(selection, received) {
				t.Fatal("CE envelope changed on protobuf JSON round-trip")
			}
		})
	}
}
