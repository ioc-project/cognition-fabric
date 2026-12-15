// Copyright 2026 Cisco Systems, Inc. and its affiliates
//
// SPDX-License-Identifier: Apache-2.0

package policy

import (
	"encoding/json"
	"fmt"
	"os"
	"strings"
	"testing"

	cev1 "github.com/ioc-project/cognition-fabric/api/ce/v1"
	"google.golang.org/protobuf/proto"
)

type policyBenchmarkInput struct {
	ID                  string          `json:"id"`
	Agents              json.RawMessage `json:"agents"`
	Servers             json.RawMessage `json:"mcp_servers"`
	Context             json.RawMessage `json:"policy_context"`
	source, destination string
}

func benchmarkPolicyInput(b *testing.B, large, longMembers bool) policyBenchmarkInput {
	b.Helper()
	data, err := os.ReadFile("../../../api/mgmt/testdata/policy-context-v1.json")
	if err != nil {
		b.Fatal(err)
	}
	var input policyBenchmarkInput
	if err := json.Unmarshal(data, &input); err != nil {
		b.Fatal(err)
	}
	input.source, input.destination = "initiator", "receiver"
	if !large {
		return input
	}
	var context map[string]any
	if err := json.Unmarshal(input.Context, &context); err != nil {
		b.Fatal(err)
	}
	copyObject := func(value any) map[string]any {
		copy := map[string]any{}
		for key, value := range value.(map[string]any) {
			copy[key] = value
		}
		return copy
	}
	id := func(n int) string { return fmt.Sprintf("%08x-1111-4111-8111-111111111111", n) }
	memberCount, padding := 4, 512
	if longMembers {
		memberCount, padding = 416, 8192
	}
	members := make([]string, memberCount)
	agents := make([]map[string]any, memberCount)
	for i := range members {
		members[i] = fmt.Sprintf("agent-%03d-", i)
		if longMembers {
			members[i] += strings.Repeat("x", 245)
		}
		agents[i] = map[string]any{"agent_id": members[i], "cf_agent_id": id(4000 + i)}
	}
	input.source, input.destination = members[0], members[1]
	input.Agents, err = json.Marshal(agents)
	if err != nil {
		b.Fatal(err)
	}
	policies, groups, assignments := []any{}, []any{}, []any{}
	for i := 0; i < 128; i++ {
		definition := copyObject(context["policies"].([]any)[0])
		definition["id"], definition["extensions"] = id(1000+i), map[string]any{"content": strings.Repeat("x", padding)}
		policies = append(policies, definition)
		group := copyObject(context["groups"].([]any)[0])
		group["id"], group["members"] = id(2000+i), members
		group["name"] = fmt.Sprintf("Group %03d", i)
		groups = append(groups, group)
		assignment := copyObject(context["assignments"].([]any)[0])
		assignment["id"], assignment["policy_id"] = id(3000+i), id(1000+i)
		assignment["source"] = map[string]any{"type": "group", "group_id": id(2000 + 2*(i/2))}
		assignment["destination"] = map[string]any{"type": "group", "group_id": id(2001 + 2*(i/2))}
		assignment["exception_to_assignment_id"], assignment["coverage"] = nil, "any"
		if i%2 == 1 {
			assignment["exception_to_assignment_id"], assignment["coverage"] = id(3000+i-1), "response"
			assignment["effect"] = "allow"
		}
		assignments = append(assignments, assignment)
	}
	context["policies"], context["groups"], context["assignments"] = policies, groups, assignments
	input.Context, err = json.Marshal(context)
	if err != nil {
		b.Fatal(err)
	}
	if len(input.Context) > MaxContextBytes {
		b.Fatal("benchmark exceeds context limit")
	}
	// The synthetic configuration must also fit Management's write reservation.
	scope := copyObject(context)
	scope["policies"] = []any{}
	scopeJSON, err := json.Marshal(scope)
	if err != nil {
		b.Fatal(err)
	}
	if len(scopeJSON)+len(policies)*maxPolicyBytes+len(policies)-1 > MaxContextBytes {
		b.Fatal("benchmark exceeds reserved context capacity")
	}
	return input
}

func BenchmarkPolicyProcessing(b *testing.B) {
	for _, tc := range []struct {
		name               string
		large, longMembers bool
	}{
		{"shared_fixture", false, false}, {"128_assignments", true, false}, {"near_context_limit", true, true},
	} {
		b.Run(tc.name, func(b *testing.B) {
			input := benchmarkPolicyInput(b, tc.large, tc.longMembers)
			for _, prepare := range []bool{false, true} {
				name := "Decode"
				if prepare {
					name = "DecodeSelectMarshal"
				}
				b.Run(name, func(b *testing.B) {
					b.ReportAllocs()
					b.SetBytes(int64(len(input.Context)))
					for b.Loop() {
						snapshot, err := Decode(input.ID, input.Context, input.Agents, input.Servers)
						if err != nil {
							b.Fatal(err)
						}
						if prepare {
							selection := snapshot.Select(cev1.InteractionProtocol_INTERACTION_PROTOCOL_A2A, cev1.Direction_DIRECTION_RESPONSE, input.source, input.destination)
							wantRoots := 1
							if tc.large {
								wantRoots = 64
							}
							if selection.Status != "matched" || len(selection.Policies) != wantRoots {
								b.Fatal("benchmark did not select expected roots")
							}
							for _, root := range selection.Policies {
								if len(root.Exceptions) != 1 {
									b.Fatal("benchmark did not select expected exceptions")
								}
							}
							request := &cev1.EvaluateRequest{
								MasId: input.ID, SourceAgentId: input.source, DestinationAgentId: input.destination, PolicySelection: selection,
								Protocol: cev1.InteractionProtocol_INTERACTION_PROTOCOL_A2A, Direction: cev1.Direction_DIRECTION_RESPONSE,
							}
							encoded, err := proto.Marshal(request)
							if err != nil || len(encoded) > MaxRequestBytes {
								b.Fatalf("prepared request: %v, bytes=%d", err, len(encoded))
							}
						}
					}
					b.ReportMetric(float64(len(input.Context)), "context_B")
				})
			}
		})
	}
}
