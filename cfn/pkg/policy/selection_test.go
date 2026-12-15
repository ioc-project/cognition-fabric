// Copyright 2026 Cisco Systems, Inc. and its affiliates
//
// SPDX-License-Identifier: Apache-2.0

package policy

import (
	"encoding/json"
	"fmt"
	"reflect"
	"strings"
	"testing"

	cev1 "github.com/ioc-project/cognition-fabric/api/ce/v1"
	"google.golang.org/protobuf/encoding/protojson"
	"google.golang.org/protobuf/proto"
)

const policyID = "11111111-1111-4111-8111-111111111111"
const groupID = "22222222-2222-4222-8222-222222222222"
const serverID = "33333333-3333-4333-8333-333333333333"
const cfAgentAID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
const cfAgentBID = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
const cfAgentCID = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"

var agentInventory = json.RawMessage(`[{"agent_id":"a","cf_agent_id":"` + cfAgentAID + `"},{"agent_id":"b","cf_agent_id":"` + cfAgentBID + `"},{"agent_id":"c","cf_agent_id":"` + cfAgentCID + `"}]`)
var serverInventory = json.RawMessage(`[{"id":"` + serverID + `"}]`)

func definition() map[string]any {
	return map[string]any{
		"schema_version": "1", "id": policyID, "name": "Payment data", "description": "Payment credentials.", "readonly": false,
		"created_at": "2026-12-08T00:00:00Z", "updated_at": "2026-12-08T00:00:00Z", "created_by": "admin", "updated_by": "admin",
		"extensions": map[string]any{"numbers": []any{1, 1.5, 9007199254740991}, "ordered": []any{"café", true, nil, map[string]any{"x": "☃"}}},
	}
}
func rule(n int, coverage string) map[string]any {
	return map[string]any{
		"id": fmt.Sprintf("44444444-4444-4444-8444-%012d", n), "mas_id": "mas", "policy_id": policyID, "effect": "deny", "protocol": "a2a", "coverage": coverage, "enabled": true,
		"source": map[string]any{"type": "any"}, "destination": map[string]any{"type": "any"},
	}
}
func document(rules ...map[string]any) map[string]any {
	return map[string]any{
		"schema_version": "1", "mas_id": "mas", "policies": []any{definition()}, "groups": []any{}, "assignments": rules,
	}
}
func raw(t *testing.T, value any) json.RawMessage {
	t.Helper()
	b, err := json.Marshal(value)
	if err != nil {
		t.Fatal(err)
	}
	return b
}
func decode(t *testing.T, doc any) *Snapshot {
	t.Helper()
	s, err := Decode("mas", raw(t, doc), agentInventory, serverInventory)
	if err != nil {
		t.Fatal(err)
	}
	return s
}

func TestAssignmentDecisionsAndNeutralDefinitions(t *testing.T) {
	root, child := rule(1, "any"), rule(2, "response")
	child["exception_to_assignment_id"], child["effect"] = root["id"], "allow"
	doc := document(child, root) // Parent order is deliberately reversed.
	selected := decode(t, doc).Select(2, 2, "a", "b").Policies[0]
	if selected.Effect != "deny" || selected.Exceptions[0].Effect != "allow" {
		t.Fatal(selected)
	}
	if _, ok := selected.Policy.Fields["effect"]; ok {
		t.Fatal("effect remains on policy")
	}
	for _, value := range []any{nil, "", "block", "deny"} {
		child["effect"] = value
		if _, err := Decode("mas", raw(t, doc), agentInventory, serverInventory); err == nil {
			t.Fatalf("accepted child effect %v", value)
		}
	}
	delete(child, "effect")
	if _, err := Decode("mas", raw(t, doc), agentInventory, serverInventory); err == nil {
		t.Fatal("accepted missing child effect")
	}
	child["effect"] = "allow"
	for _, value := range []any{nil, "allow", "deny"} {
		definition := doc["policies"].([]any)[0].(map[string]any)
		definition["effect"] = value
		if _, err := Decode("mas", raw(t, doc), agentInventory, serverInventory); err == nil {
			t.Fatal("accepted obsolete policy effect")
		}
		delete(definition, "effect")
	}
	for _, value := range []any{nil, "", "block"} {
		root["effect"] = value
		if _, err := Decode("mas", raw(t, doc), agentInventory, serverInventory); err == nil {
			t.Fatal("accepted invalid root effect")
		}
	}
	delete(root, "effect")
	if _, err := Decode("mas", raw(t, doc), agentInventory, serverInventory); err == nil {
		t.Fatal("accepted missing root effect")
	}
}

func TestDescriptionNonblankAndExactPreservation(t *testing.T) {
	for _, value := range []string{"", " \t\r\n", "\u0085\u00a0\u2003\u3000", "\u001c\u001f", strings.Repeat("x", 8193)} {
		doc := document(rule(1, "any"))
		doc["policies"].([]any)[0].(map[string]any)["description"] = value
		if _, err := Decode("mas", raw(t, doc), agentInventory, serverInventory); err == nil {
			t.Fatalf("accepted blank/long description %q", value)
		}
	}
	for _, value := range []string{" \n Payment credentials.\t\u00a0", "\ufeff"} {
		doc := document(rule(1, "any"))
		doc["policies"].([]any)[0].(map[string]any)["description"] = value
		if got := decode(t, doc).Select(2, 1, "a", "b").Policies[0].Policy.Fields["description"].GetStringValue(); got != value {
			t.Fatal("description normalized")
		}
	}
}

func TestContainmentUsesSetsAndPreservesWildcardTags(t *testing.T) {
	for _, members := range [][]string{{"a"}, {}} {
		root, child := rule(1, "any"), rule(2, "any")
		root["source"] = map[string]any{"type": "agent", "cf_agent_id": cfAgentAID}
		child["source"] = map[string]any{"type": "group", "group_id": groupID}
		child["exception_to_assignment_id"], child["effect"] = root["id"], "allow"
		doc := document(root, child)
		doc["groups"] = []any{map[string]any{"name": "Subset", "id": groupID, "mas_id": "mas", "members": members}}
		selected := decode(t, doc).Select(2, 1, "a", "b").Policies[0]
		if len(selected.Exceptions) != len(members) {
			t.Fatal("empty/singleton group subset failed")
		}
		root["source"] = map[string]any{"type": "group", "group_id": groupID}
		child["source"] = map[string]any{"type": "any"}
		inventory := raw(t, []map[string]any{{"agent_id": "a", "cf_agent_id": cfAgentAID}})
		if len(members) == 0 {
			inventory = json.RawMessage(`[]`)
		}
		if _, err := Decode("mas", raw(t, doc), inventory, serverInventory); err == nil {
			t.Fatal("non-any parent accepted wildcard child")
		}
	}
}

func TestCoverageMatrixAndEndpointBounds(t *testing.T) {
	for _, coverage := range []string{"any", "request", "response"} {
		for _, direction := range []cev1.Direction{0, 1, 2, 99} {
			t.Run(fmt.Sprintf("%s/%d", coverage, direction), func(t *testing.T) {
				s := decode(t, document(rule(1, coverage)))
				want := coverage == "any" || coverage == "request" && direction == 1 || coverage == "response" && direction == 2
				got := s.Select(2, direction, "a", "b")
				if (got.Status == "matched") != want {
					t.Fatalf("selection=%v want match=%v", got, want)
				}
				for _, endpoints := range [][2]string{{"absent", "b"}, {"a", "absent"}, {cfAgentAID, "b"}, {serverID, "b"}, {"a", serverID}, {"", "b"}} {
					if got := s.Select(2, direction, endpoints[0], endpoints[1]); got.Status != "none" {
						t.Fatalf("unregistered/type-mismatched endpoints matched: %v", got)
					}
				}
			})
		}
	}
}

func TestGroupCrossProductAndMCP(t *testing.T) {
	r := rule(1, "any")
	r["source"] = map[string]any{"type": "group", "group_id": groupID}
	r["destination"] = map[string]any{"type": "group", "group_id": groupID}
	doc := document(r)
	doc["groups"] = []any{map[string]any{"name": "Travel team", "id": groupID, "mas_id": "mas", "members": []string{"a", "b"}}}
	s := decode(t, doc)
	for _, source := range []string{"a", "b", "c"} {
		for _, destination := range []string{"a", "b", "c"} {
			got := s.Select(2, 1, source, destination)
			want := source != "c" && destination != "c"
			if (got.Status == "matched") != want {
				t.Fatalf("%s->%s: %v", source, destination, got)
			}
		}
	}
	doc["groups"] = []any{map[string]any{"name": "Travel team", "id": groupID, "mas_id": "mas", "members": []string{}}}
	if got := decode(t, doc).Select(2, 1, "a", "b"); got.Status != "none" {
		t.Fatal(got)
	}
	for _, selector := range []map[string]any{{"type": "any"}, {"type": "mcp_server", "mcp_server_id": serverID}} {
		mcp := rule(1, "any")
		mcp["protocol"] = "mcp"
		mcp["destination"] = selector
		s := decode(t, document(mcp))
		if got := s.Select(3, 2, "a", serverID); got.Status != "matched" {
			t.Fatal(got)
		}
		if got := s.Select(2, 2, "a", serverID); got.Status != "none" {
			t.Fatal(got)
		}
		if got := s.Select(3, 2, "a", "b"); got.Status != "none" {
			t.Fatal(got)
		}
	}
}

func TestDirectAndGroupSelectorsMatchRuntimeEndpoints(t *testing.T) {
	for _, sourceType := range []string{"agent", "group"} {
		for _, destinationType := range []string{"agent", "group"} {
			t.Run(sourceType+"/"+destinationType, func(t *testing.T) {
				row := rule(1, "any")
				row["source"] = map[string]any{"type": "agent", "cf_agent_id": cfAgentAID}
				row["destination"] = map[string]any{"type": "agent", "cf_agent_id": cfAgentBID}
				if sourceType == "group" {
					row["source"] = map[string]any{"type": "group", "group_id": groupID}
				}
				if destinationType == "group" {
					row["destination"] = map[string]any{"type": "group", "group_id": groupID}
				}
				doc := document(row)
				doc["groups"] = []any{map[string]any{"name": "Pair", "id": groupID, "mas_id": "mas", "members": []string{"a", "b"}}}
				snapshot := decode(t, doc)
				for _, source := range []string{"a", "b", "c", cfAgentAID, cfAgentBID} {
					for _, destination := range []string{"a", "b", "c", cfAgentAID, cfAgentBID} {
						wantSource := source == "a" || sourceType == "group" && source == "b"
						wantDestination := destination == "b" || destinationType == "group" && destination == "a"
						if got := snapshot.Select(2, 1, source, destination); (got.Status == "matched") != (wantSource && wantDestination) {
							t.Fatalf("%s -> %s: %v", source, destination, got)
						}
					}
				}
			})
		}
	}
	mcp := rule(1, "any")
	mcp["protocol"] = "mcp"
	mcp["source"] = map[string]any{"type": "agent", "cf_agent_id": cfAgentAID}
	mcp["destination"] = map[string]any{"type": "mcp_server", "mcp_server_id": serverID}
	snapshot := decode(t, document(mcp))
	for _, source := range []string{"a", "b", cfAgentAID} {
		if got := snapshot.Select(3, 2, source, serverID); (got.Status == "matched") != (source == "a") {
			t.Fatal(source, got)
		}
	}
}

func TestAgentUUIDAndRuntimeNamespacesRemainSeparate(t *testing.T) {
	// The first agent's runtime ID is the second agent's CF UUID. A direct
	// selector must resolve its declared CF identity exactly once.
	agents := json.RawMessage(`[{"cf_agent_id":"` + cfAgentAID + `","agent_id":"` + cfAgentBID + `"},{"cf_agent_id":"` + cfAgentBID + `","agent_id":"b"}]`)
	row := rule(1, "any")
	row["source"] = map[string]any{"type": "agent", "cf_agent_id": cfAgentAID}
	row["destination"] = map[string]any{"type": "agent", "cf_agent_id": cfAgentBID}
	snapshot, err := Decode("mas", raw(t, document(row)), agents, serverInventory)
	if err != nil {
		t.Fatal(err)
	}
	for _, endpoints := range [][2]string{{cfAgentBID, "b"}, {cfAgentAID, "b"}, {"b", cfAgentBID}, {cfAgentBID, cfAgentBID}, {strings.ToUpper(cfAgentBID), "b"}} {
		want := endpoints == [2]string{cfAgentBID, "b"}
		if got := snapshot.Select(2, 2, endpoints[0], endpoints[1]); (got.Status == "matched") != want {
			t.Fatalf("%v: %v", endpoints, got)
		}
	}
	// A runtime ID that happens to be a UUID cannot establish a CF identity.
	row["source"] = map[string]any{"type": "agent", "cf_agent_id": cfAgentCID}
	unknownCF := json.RawMessage(`[{"cf_agent_id":"` + cfAgentAID + `","agent_id":"` + cfAgentCID + `"},{"cf_agent_id":"` + cfAgentBID + `","agent_id":"b"}]`)
	if _, err := Decode("mas", raw(t, document(row)), unknownCF, serverInventory); err == nil {
		t.Fatal("runtime UUID was accepted as an unknown CF identity")
	}
}

func TestGroupAndDirectExceptionContainmentUsesRuntimeIdentities(t *testing.T) {
	for _, groupIsParent := range []bool{false, true} {
		parent, child := rule(1, "any"), rule(2, "response")
		parent["source"] = map[string]any{"type": "agent", "cf_agent_id": cfAgentAID}
		child["source"] = map[string]any{"type": "group", "group_id": groupID}
		if groupIsParent {
			parent["source"], child["source"] = child["source"], parent["source"]
		}
		child["exception_to_assignment_id"] = parent["id"]
		child["effect"] = "allow"
		doc := document(parent, child)
		group := map[string]any{"name": "Singleton", "id": groupID, "mas_id": "mas", "members": []string{"a"}}
		doc["groups"] = []any{group}
		if got := decode(t, doc).Select(2, 2, "a", "b"); len(got.Policies) != 1 || len(got.Policies[0].Exceptions) != 1 {
			t.Fatal(got)
		}
		if !groupIsParent {
			group["members"] = []string{"a", "b"}
			if _, err := Decode("mas", raw(t, doc), agentInventory, serverInventory); err == nil {
				t.Fatal("group exception widened a direct CF UUID selector")
			}
		}
	}
}

func TestExceptionsOrderAndNoPolicyDeduplication(t *testing.T) {
	parent := rule(2, "any")
	child := rule(3, "response")
	child["exception_to_assignment_id"] = parent["id"]
	child["effect"] = "allow"
	child["source"] = map[string]any{"type": "agent", "cf_agent_id": cfAgentAID}
	child["destination"] = map[string]any{"type": "agent", "cf_agent_id": cfAgentBID}
	other := rule(1, "any")
	s := decode(t, document(child, parent, other))
	for _, direction := range []cev1.Direction{0, 1, 2} {
		got := s.Select(2, direction, "a", "b")
		if len(got.Policies) != 2 || got.Policies[0].AssignmentId != other["id"] || got.Policies[1].AssignmentId != parent["id"] {
			t.Fatal(got)
		}
		want := 0
		if direction == 2 {
			want = 1
		}
		if len(got.Policies[1].Exceptions) != want {
			t.Fatal(got)
		}
	}
	// A response keeps A/B. An independent B/A request does not match the child.
	if got := s.Select(2, 2, "b", "a"); len(got.Policies[1].Exceptions) != 0 {
		t.Fatal(got)
	}
	parent["enabled"] = false
	got := decode(t, document(child, parent)).Select(2, 2, "a", "b")
	if got.Status != "none" {
		t.Fatal("promoted child of disabled parent", got)
	}
	parent["enabled"] = true
	child["enabled"] = false
	if got := decode(t, document(child, parent)).Select(2, 2, "a", "b"); len(got.Policies[0].Exceptions) != 0 {
		t.Fatal(got)
	}
}

func TestFullPolicyJSONAndSnapshotOwnership(t *testing.T) {
	doc := document(rule(1, "any"))
	s := decode(t, doc)
	got := s.Select(2, 1, "a", "b")
	encoded, err := protojson.Marshal(got.Policies[0].Policy)
	if err != nil {
		t.Fatal(err)
	}
	var expected, actual any
	if err := json.Unmarshal(raw(t, definition()), &expected); err != nil {
		t.Fatal(err)
	}
	if err := json.Unmarshal(encoded, &actual); err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(expected, actual) {
		t.Fatalf("REST JSON changed: %s", encoded)
	}
	// The sent request and the snapshot must not share mutable protobuf values.
	got.Policies[0].Policy.Fields["name"].Kind = nil
	if next := s.Select(2, 1, "a", "b"); next.Policies[0].Policy.Fields["name"].GetStringValue() != "Payment data" {
		t.Fatal(next)
	}
	nextDoc := document(rule(1, "any"))
	nextDoc["policies"].([]any)[0].(map[string]any)["name"] = "Updated"
	if next := decode(t, nextDoc).Select(2, 1, "a", "b"); next.Policies[0].Policy.Fields["name"].GetStringValue() != "Updated" {
		t.Fatal(next)
	}
	if current := s.Select(2, 1, "a", "b"); current.Policies[0].Policy.Fields["name"].GetStringValue() != "Payment data" {
		t.Fatal(current)
	}
}

func TestPresenceAndSelectionStatuses(t *testing.T) {
	s := decode(t, document(rule(1, "any")))
	for _, tc := range []struct {
		protocol cev1.InteractionProtocol
		status   string
	}{{0, "protocol_unresolved"}, {99, "protocol_unresolved"}, {1, "none"}, {2, "matched"}, {3, "none"}} {
		request := &cev1.EvaluateRequest{PolicySelection: s.Select(tc.protocol, 0, "a", "b")}
		wire, err := proto.Marshal(request)
		if err != nil {
			t.Fatal(err)
		}
		decoded := new(cev1.EvaluateRequest)
		if err := proto.Unmarshal(wire, decoded); err != nil {
			t.Fatal(err)
		}
		if decoded.PolicySelection == nil || decoded.PolicySelection.Status != tc.status {
			t.Fatal(decoded)
		}
	}
	if new(cev1.EvaluateRequest).PolicySelection != nil {
		t.Fatal("legacy absence is not empty selection")
	}
}

func TestInvalidContextIsNeverEmptySelection(t *testing.T) {
	cases := map[string]func(map[string]any){
		"version":                  func(d map[string]any) { d["schema_version"] = "2" },
		"cross MAS":                func(d map[string]any) { d["mas_id"] = "other" },
		"missing array":            func(d map[string]any) { delete(d, "groups") },
		"unknown policy":           func(d map[string]any) { d["policies"] = []any{} },
		"duplicate policy":         func(d map[string]any) { d["policies"] = []any{definition(), definition()} },
		"duplicate assignment":     func(d map[string]any) { d["assignments"] = []any{rule(1, "any"), rule(1, "any")} },
		"bad coverage":             func(d map[string]any) { d["assignments"].([]map[string]any)[0]["coverage"] = "both" },
		"missing readonly":         func(d map[string]any) { delete(d["policies"].([]any)[0].(map[string]any), "readonly") },
		"invalid policy JSON kind": func(d map[string]any) { d["policies"] = []any{[]any{"not an object"}} },
		"empty parent ID":          func(d map[string]any) { d["assignments"].([]map[string]any)[0]["exception_to_assignment_id"] = "" },
		"foreign group": func(d map[string]any) {
			d["groups"] = []any{map[string]any{"name": "Travel team", "id": groupID, "mas_id": "other", "members": []string{"a"}}}
		},
		"duplicate members": func(d map[string]any) {
			d["groups"] = []any{map[string]any{"name": "Travel team", "id": groupID, "mas_id": "mas", "members": []string{"a", "a"}}}
		},
		"unexpected selector key": func(d map[string]any) {
			d["assignments"].([]map[string]any)[0]["source"] = map[string]any{"type": "any", "agent_id": "a"}
		},
		"MCP group destination": func(d map[string]any) {
			row := d["assignments"].([]map[string]any)[0]
			row["protocol"] = "mcp"
			row["destination"] = map[string]any{"type": "group", "group_id": groupID}
		},
		"missing enabled":      func(d map[string]any) { delete(d["assignments"].([]map[string]any)[0], "enabled") },
		"cross assignment MAS": func(d map[string]any) { d["assignments"].([]map[string]any)[0]["mas_id"] = "other" },
		"unknown group": func(d map[string]any) {
			d["assignments"].([]map[string]any)[0]["source"] = map[string]any{"type": "group", "group_id": groupID}
		},
		"unknown direct agent": func(d map[string]any) {
			d["assignments"].([]map[string]any)[0]["source"] = map[string]any{"type": "agent", "cf_agent_id": serverID}
		},
		"CF UUID is not a group runtime member": func(d map[string]any) {
			d["groups"] = []any{map[string]any{"name": "Pair", "id": groupID, "mas_id": "mas", "members": []string{cfAgentAID}}}
		},
		"orphan": func(d map[string]any) {
			d["assignments"].([]map[string]any)[0]["exception_to_assignment_id"] = rule(2, "any")["id"]
		},
		"nested": func(d map[string]any) {
			a, b, c := rule(1, "any"), rule(2, "any"), rule(3, "any")
			b["exception_to_assignment_id"] = a["id"]
			b["effect"] = "allow"
			c["exception_to_assignment_id"] = b["id"]
			c["effect"] = "allow"
			d["assignments"] = []any{a, b, c}
		},
		"widened exception": func(d map[string]any) {
			a, b := rule(1, "request"), rule(2, "response")
			b["exception_to_assignment_id"] = a["id"]
			b["effect"] = "allow"
			d["assignments"] = []any{a, b}
		},
		"widened endpoints": func(d map[string]any) {
			a, b := rule(1, "any"), rule(2, "any")
			a["source"] = map[string]any{"type": "agent", "cf_agent_id": cfAgentAID}
			b["exception_to_assignment_id"] = a["id"]
			b["effect"] = "allow"
			d["assignments"] = []any{a, b}
		},
		"unsafe number": func(d map[string]any) {
			d["policies"].([]any)[0].(map[string]any)["extensions"] = map[string]any{"n": 9007199254740992}
		},
		"oversized definition": func(d map[string]any) {
			d["policies"].([]any)[0].(map[string]any)["description"] = strings.Repeat("x", maxPolicyBytes)
		},
		"too many assignments": func(d map[string]any) {
			rows := []any{}
			for n := 0; n <= MaxAssignments; n++ {
				rows = append(rows, rule(n, "any"))
			}
			d["assignments"] = rows
		},
		"unknown group member": func(d map[string]any) {
			d["groups"] = []any{map[string]any{"name": "Travel team", "id": groupID, "mas_id": "mas", "members": []string{"foreign"}}}
		},
	}
	for name, change := range cases {
		t.Run(name, func(t *testing.T) {
			d := document(rule(1, "any"))
			change(d)
			if _, err := Decode("mas", raw(t, d), agentInventory, serverInventory); err == nil {
				t.Fatal("invalid context accepted")
			}
		})
	}
	for _, payload := range []string{"null", `{}`, `{"schema_version":"1","schema_version":"1"}`, strings.Repeat(" ", MaxContextBytes+1), strings.Replace(string(raw(t, document(rule(1, "any")))), "Payment data", `\ud800`, 1)} {
		if _, err := Decode("mas", json.RawMessage(payload), agentInventory, serverInventory); err == nil {
			t.Fatal("invalid raw context accepted")
		}
	}
}

func TestAgentSelectorRequiresOnlyCanonicalCFUUID(t *testing.T) {
	selectors := map[string]map[string]any{
		"legacy runtime selector": {"type": "agent", "agent_id": "a"},
		"legacy UUID selector":    {"type": "agent", "agent_id": cfAgentAID},
		"mixed selector":          {"type": "agent", "cf_agent_id": cfAgentAID, "agent_id": "a"},
		"mixed null selector":     {"type": "agent", "cf_agent_id": cfAgentAID, "agent_id": nil},
		"missing CF UUID":         {"type": "agent"},
		"null CF UUID":            {"type": "agent", "cf_agent_id": nil},
		"numeric CF UUID":         {"type": "agent", "cf_agent_id": 42},
		"empty CF UUID":           {"type": "agent", "cf_agent_id": ""},
		"runtime ID":              {"type": "agent", "cf_agent_id": "a"},
		"uppercase UUID":          {"type": "agent", "cf_agent_id": strings.ToUpper(cfAgentAID)},
		"compact UUID":            {"type": "agent", "cf_agent_id": strings.ReplaceAll(cfAgentAID, "-", "")},
		"URN UUID":                {"type": "agent", "cf_agent_id": "urn:uuid:" + cfAgentAID},
		"foreign CF UUID":         {"type": "agent", "cf_agent_id": serverID},
		"any with CF UUID":        {"type": "any", "cf_agent_id": cfAgentAID},
	}
	for name, selector := range selectors {
		for _, endpoint := range []string{"source", "destination"} {
			t.Run(name+"/"+endpoint, func(t *testing.T) {
				row := rule(1, "any")
				row[endpoint] = selector
				if _, err := Decode("mas", raw(t, document(row)), agentInventory, serverInventory); err == nil {
					t.Fatal("invalid selector accepted", selector)
				}
			})
		}
	}
}

func TestCompleteAgentInventoryMustHaveUniqueCoherentIdentities(t *testing.T) {
	valid := `{"cf_agent_id":"` + cfAgentAID + `","agent_id":"a"}`
	cases := map[string]string{
		"absent":                    ``,
		"null":                      `null`,
		"object":                    `{}`,
		"null row":                  `[null]`,
		"missing CF UUID":           `[{"agent_id":"a"}]`,
		"missing runtime ID":        `[{"cf_agent_id":"` + cfAgentAID + `"}]`,
		"non UUID CF identity":      `[{"cf_agent_id":"a","agent_id":"a"}]`,
		"null CF identity":          `[{"cf_agent_id":null,"agent_id":"a"}]`,
		"numeric CF identity":       `[{"cf_agent_id":42,"agent_id":"a"}]`,
		"uppercase CF UUID":         `[{"cf_agent_id":"` + strings.ToUpper(cfAgentAID) + `","agent_id":"a"}]`,
		"compact CF UUID":           `[{"cf_agent_id":"` + strings.ReplaceAll(cfAgentAID, "-", "") + `","agent_id":"a"}]`,
		"URN CF UUID":               `[{"cf_agent_id":"urn:uuid:` + cfAgentAID + `","agent_id":"a"}]`,
		"duplicate CF UUID":         `[` + valid + `,{"cf_agent_id":"` + cfAgentAID + `","agent_id":"b"}]`,
		"duplicate runtime ID":      `[` + valid + `,{"cf_agent_id":"` + cfAgentBID + `","agent_id":"a"}]`,
		"duplicate CF identity key": `[{"cf_agent_id":"` + cfAgentAID + `","cf_agent_id":"` + cfAgentBID + `","agent_id":"a"}]`,
		"duplicate runtime key":     `[{"cf_agent_id":"` + cfAgentAID + `","agent_id":"a","agent_id":"b"}]`,
		"malformed unused row":      `[` + valid + `,{"cf_agent_id":"broken","agent_id":"unused"}]`,
		"foreign MAS row":           `[{"cf_agent_id":"` + cfAgentAID + `","agent_id":"a","mas_id":"other"}]`,
		"null MAS identity":         `[{"cf_agent_id":"` + cfAgentAID + `","agent_id":"a","mas_id":null}]`,
	}
	for name, inventory := range cases {
		t.Run(name, func(t *testing.T) {
			if _, err := Decode("mas", raw(t, document(rule(1, "any"))), json.RawMessage(inventory), serverInventory); err == nil {
				t.Fatal("invalid inventory accepted")
			}
		})
	}
	for _, runtimeID := range []string{`""`, `"\ud800"`, `"\u0000"`, `null`, `42`} {
		inventory := json.RawMessage(`[{"cf_agent_id":"` + cfAgentAID + `","agent_id":` + runtimeID + `}]`)
		if _, err := Decode("mas", raw(t, document(rule(1, "any"))), inventory, serverInventory); err == nil {
			t.Fatal("malformed runtime identity accepted", runtimeID)
		}
	}
	owned := json.RawMessage(`[{"cf_agent_id":"` + cfAgentAID + `","agent_id":"a","mas_id":"mas"}]`)
	if _, err := Decode("mas", raw(t, document(rule(1, "any"))), owned, serverInventory); err != nil {
		t.Fatal("explicit matching MAS inventory rejected", err)
	}
}

func TestEmptyContextIsAnAuthoritativeSelection(t *testing.T) {
	doc := document()
	doc["assignments"] = []any{}
	doc["policies"] = []any{}
	snapshot := decode(t, doc)
	for _, protocol := range []cev1.InteractionProtocol{1, 2, 3} {
		selection := snapshot.Select(protocol, 0, "a", "b")
		if selection.SchemaVersion != "1" || selection.Status != "none" || len(selection.Policies) != 0 {
			t.Fatal(selection)
		}
	}
}

func TestCrossTypeIDOverlapUsesExplicitProtocol(t *testing.T) {
	a2a, mcp := rule(1, "any"), rule(2, "any")
	mcp["protocol"] = "mcp"
	snapshot, err := Decode("mas", raw(t, document(a2a, mcp)), agentInventory, json.RawMessage(`[{"id":"b"}]`))
	if err != nil {
		t.Fatal(err)
	}
	for _, tc := range []struct {
		protocol   cev1.InteractionProtocol
		assignment string
	}{{2, a2a["id"].(string)}, {3, mcp["id"].(string)}} {
		got := snapshot.Select(tc.protocol, 0, "a", "b")
		if got.Status != "matched" || len(got.Policies) != 1 || got.Policies[0].AssignmentId != tc.assignment {
			t.Fatal(got)
		}
	}
	if got := snapshot.Select(0, 0, "a", "b"); got.Status != "protocol_unresolved" || len(got.Policies) != 0 {
		t.Fatal(got)
	}
}

func TestInventoryOpaqueJSONIsNotConvertedToStruct(t *testing.T) {
	// Native configuration has different numeric constraints than policy bodies.
	hugeInteger := strings.Repeat("9", 401)
	agents := json.RawMessage(`[{"agent_id":"a","cf_agent_id":"` + cfAgentAID + `","config":{"opaque":` + hugeInteger + `}},{"agent_id":"b","cf_agent_id":"` + cfAgentBID + `"}]`)
	servers := json.RawMessage(`[{"id":"` + serverID + `","config":{"opaque":` + hugeInteger + `}}]`)
	snapshot, err := Decode("mas", raw(t, document(rule(1, "any"))), agents, servers)
	if err != nil {
		t.Fatal(err)
	}
	if got := snapshot.Select(2, 1, "a", "b"); got.Status != "matched" {
		t.Fatal(got)
	}
	for _, id := range []string{`"\ud800"`, `"\u0000"`, `null`, `42`} {
		invalid := json.RawMessage(`[{"cf_agent_id":"` + cfAgentAID + `","agent_id":` + id + `}]`)
		if _, err := Decode("mas", raw(t, document(rule(1, "any"))), invalid, servers); err == nil {
			t.Fatal("malformed identity accepted", id)
		}
	}
}

func TestAssignmentScopePreservesDeclaredSelectorsAndGroupName(t *testing.T) {
	row := rule(1, "response")
	row["source"] = map[string]any{"type": "group", "group_id": groupID}
	row["destination"] = map[string]any{"type": "agent", "cf_agent_id": cfAgentBID}
	doc := document(row)
	group := map[string]any{"id": groupID, "mas_id": "mas", "name": "Original team", "members": []string{"a"}}
	doc["groups"] = []any{group}
	snapshot := decode(t, doc)
	scope, ok := snapshot.AssignmentScope(row["id"].(string))
	if !ok || scope.PolicyID != policyID || scope.Protocol != "a2a" || scope.Coverage != "response" || scope.Source != (SelectorSnapshot{Type: "group", GroupID: groupID, GroupName: "Original team"}) || scope.Destination != (SelectorSnapshot{Type: "agent", CFAgentID: cfAgentBID}) {
		t.Fatalf("unexpected scope: %+v", scope)
	}
	encoded := string(raw(t, scope.Destination))
	if encoded != `{"type":"agent","cf_agent_id":"`+cfAgentBID+`"}` {
		t.Fatal("declared selector identity changed in audit snapshot", encoded)
	}
	group["name"] = "Renamed team"
	next := decode(t, doc)
	updated, _ := next.AssignmentScope(row["id"].(string))
	old, _ := snapshot.AssignmentScope(row["id"].(string))
	if updated.Source.GroupName != "Renamed team" || old.Source.GroupName != "Original team" {
		t.Fatal("snapshot group names were not independent")
	}
	scope.Source.GroupName = "caller mutation"
	if oldAgain, _ := snapshot.AssignmentScope(row["id"].(string)); oldAgain.Source.GroupName != "Original team" {
		t.Fatal("returned scope aliases internal data")
	}
	if _, ok := snapshot.AssignmentScope("missing"); ok {
		t.Fatal("unknown assignment had a scope")
	}
	for _, bad := range []any{nil, 42, "", strings.Repeat("x", 256), "bad\x00name"} {
		group["name"] = bad
		if _, err := Decode("mas", raw(t, doc), agentInventory, serverInventory); err == nil {
			t.Fatal("invalid group name accepted", bad)
		}
	}
}
