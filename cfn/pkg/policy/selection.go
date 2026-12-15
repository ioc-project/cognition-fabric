// Copyright 2026 Cisco Systems, Inc. and its affiliates
//
// SPDX-License-Identifier: Apache-2.0

// Package policy validates a Management snapshot and selects assignment scopes.
// Content evaluation belongs to the CE; CF validates and transports decisions.
package policy

import (
	"bytes"
	"encoding/json"
	"errors"
	"math"
	"sort"
	"strings"
	"time"
	"unicode"
	"unicode/utf8"

	"github.com/google/uuid"
	cev1 "github.com/ioc-project/cognition-fabric/api/ce/v1"
	"google.golang.org/protobuf/encoding/protojson"
	"google.golang.org/protobuf/proto"
	"google.golang.org/protobuf/types/known/structpb"
)

const (
	MaxAssignments  = 128
	MaxContextBytes = 16 * 1024 * 1024
	// The gRPC default receiver limit is 4 MiB. Check the entire request as well.
	MaxRequestBytes = 4 * 1024 * 1024
	maxPolicyBytes  = 16384
)

var ErrContext = errors.New("missing, incompatible or invalid management policy context")

type selector struct {
	Type      string `json:"type"`
	CFAgentID string `json:"cf_agent_id"`
	GroupID   string `json:"group_id"`
	MCPID     string `json:"mcp_server_id"`
}
type assignment struct {
	ID          string   `json:"id"`
	MASID       string   `json:"mas_id"`
	PolicyID    string   `json:"policy_id"`
	Effect      string   `json:"effect"`
	Protocol    string   `json:"protocol"`
	Coverage    string   `json:"coverage"`
	Enabled     *bool    `json:"enabled"`
	Parent      *string  `json:"exception_to_assignment_id"`
	Source      selector `json:"source"`
	Destination selector `json:"destination"`
}

func (a assignment) parentID() string {
	if a.Parent == nil {
		return ""
	}
	return *a.Parent
}

// Selectors have a closed tagged shape, unlike opaque policy extensions.
func (s *selector) UnmarshalJSON(raw []byte) error {
	type wire selector
	var value wire
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	if decoder.Decode(&value) != nil {
		return ErrContext
	}
	var fields map[string]json.RawMessage
	if json.Unmarshal(raw, &fields) != nil {
		return ErrContext
	}
	required := ""
	switch value.Type {
	case "any":
	case "agent":
		required = "cf_agent_id"
	case "group":
		required = "group_id"
	case "mcp_server":
		required = "mcp_server_id"
	default:
		return ErrContext
	}
	size := 1
	if required != "" {
		size = 2
		if _, ok := fields[required]; !ok {
			return ErrContext
		}
	}
	if len(fields) != size {
		return ErrContext
	}
	*s = selector(value)
	return nil
}

// SelectorSnapshot preserves a declared endpoint selector without copying a
// group's membership list. GroupName remains useful after the group is deleted.
type SelectorSnapshot struct {
	Type        string `json:"type"`
	CFAgentID   string `json:"cf_agent_id,omitempty"`
	GroupID     string `json:"group_id,omitempty"`
	GroupName   string `json:"group_name,omitempty"`
	MCPServerID string `json:"mcp_server_id,omitempty"`
}

// AssignmentScope preserves selection configuration and the effective decision.
// Returned values own no mutable maps/slices and contain no policy definition.
type AssignmentScope struct {
	PolicyID    string
	Effect      string
	ParentID    string
	Protocol    string
	Coverage    string
	Source      SelectorSnapshot
	Destination SelectorSnapshot
}

type group struct {
	Name    string   `json:"name"`
	ID      string   `json:"id"`
	MASID   string   `json:"mas_id"`
	Members []string `json:"members"`
}
type contextDocument struct {
	Version     string            `json:"schema_version"`
	MASID       string            `json:"mas_id"`
	Policies    []json.RawMessage `json:"policies"`
	Groups      []group           `json:"groups"`
	Assignments []assignment      `json:"assignments"`
}
type ids map[string]bool

// Snapshot owns validated data for exactly one request. It is never cached.
type Snapshot struct {
	policies     map[string]*structpb.Struct
	assignments  []assignment
	sources      map[string]ids
	destinations map[string]ids
	scopes       map[string]AssignmentScope
}

// AssignmentScope returns the assignment's filtering configuration from this
// request's validated snapshot. Auditing must not reread current Management data.
func (s *Snapshot) AssignmentScope(id string) (AssignmentScope, bool) {
	scope, ok := s.scopes[id]
	return scope, ok
}

// Decode validates ALL context before selection, even for LLM/unknown protocols.
// Struct's JSON decoder rejects duplicate keys, invalid UTF-8 and lone surrogates
// instead of silently replacing strings as encoding/json would do.
func Decode(masID string, raw, agentsJSON, serversJSON json.RawMessage) (*Snapshot, error) {
	if len(raw) == 0 || len(raw) > MaxContextBytes {
		return nil, ErrContext
	}
	tree := new(structpb.Struct)
	if err := protojson.Unmarshal(raw, tree); err != nil {
		return nil, ErrContext
	}
	var doc contextDocument
	if json.Unmarshal(raw, &doc) != nil || doc.Version != "1" || doc.MASID != masID || doc.Policies == nil || doc.Groups == nil || doc.Assignments == nil || len(doc.Assignments) > MaxAssignments || len(doc.Policies) > MaxAssignments || len(doc.Groups) > 128 {
		return nil, ErrContext
	}
	agentRuntimeByCFID, agentRuntimeIDs, err := inventoryAgents(agentsJSON, masID)
	if err != nil {
		return nil, err
	}
	servers, err := inventory(serversJSON, "id")
	if err != nil {
		return nil, err
	}
	groups := map[string]ids{}
	groupNames := map[string]string{}
	for _, g := range doc.Groups {
		if g.Name == "" || utf8.RuneCountInString(g.Name) > 255 || strings.ContainsRune(g.Name, 0) || !validID(g.ID) || g.MASID != masID || groups[g.ID] != nil || g.Members == nil || len(g.Members) > 1024 {
			return nil, ErrContext
		}
		members := ids{}
		for _, id := range g.Members {
			if !agentRuntimeIDs[id] || members[id] {
				return nil, ErrContext
			}
			members[id] = true
		}
		groups[g.ID] = members
		groupNames[g.ID] = g.Name
	}
	snapshot := &Snapshot{policies: map[string]*structpb.Struct{}, assignments: doc.Assignments, sources: map[string]ids{}, destinations: map[string]ids{}, scopes: map[string]AssignmentScope{}}
	for _, rawPolicy := range doc.Policies {
		definition := new(structpb.Struct)
		if protojson.Unmarshal(rawPolicy, definition) != nil || !validPolicy(rawPolicy, definition) {
			return nil, ErrContext
		}
		id := definition.GetFields()["id"].GetStringValue()
		if snapshot.policies[id] != nil {
			return nil, ErrContext
		}
		snapshot.policies[id] = definition
	}
	snapshotSelector := func(sel selector) SelectorSnapshot {
		return SelectorSnapshot{Type: sel.Type, CFAgentID: sel.CFAgentID, GroupID: sel.GroupID, GroupName: groupNames[sel.GroupID], MCPServerID: sel.MCPID}
	}
	rows := map[string]assignment{}
	for _, row := range doc.Assignments {
		if (row.Effect != "allow" && row.Effect != "deny") || !validID(row.ID) || row.MASID != masID || row.Enabled == nil || (row.Parent != nil && !validID(*row.Parent)) || (row.Protocol != "a2a" && row.Protocol != "mcp") || !validCoverage(row.Coverage) || snapshot.policies[row.PolicyID] == nil {
			return nil, ErrContext
		}
		if _, ok := rows[row.ID]; ok {
			return nil, ErrContext
		}
		rows[row.ID] = row
		src, err := expand(row.Source, agentRuntimeIDs, agentRuntimeByCFID, groups, false)
		if err != nil {
			return nil, err
		}
		dstInventory := agentRuntimeIDs
		isMCP := row.Protocol == "mcp"
		if isMCP {
			dstInventory = servers
		}
		dst, err := expand(row.Destination, dstInventory, agentRuntimeByCFID, groups, isMCP)
		if err != nil {
			return nil, err
		}
		snapshot.sources[row.ID] = src
		snapshot.destinations[row.ID] = dst
		snapshot.scopes[row.ID] = AssignmentScope{PolicyID: row.PolicyID, Effect: row.Effect, ParentID: row.parentID(), Protocol: row.Protocol, Coverage: row.Coverage, Source: snapshotSelector(row.Source), Destination: snapshotSelector(row.Destination)}
	}
	for _, row := range doc.Assignments {
		if row.parentID() == "" {
			continue
		}
		parent, ok := rows[row.parentID()]
		if !ok || row.Effect == parent.Effect || (parent.Source.Type != "any" && row.Source.Type == "any") || (parent.Destination.Type != "any" && row.Destination.Type == "any") || row.ID == parent.ID || parent.parentID() != "" || parent.Protocol != row.Protocol || (parent.Coverage != "any" && row.Coverage != parent.Coverage) || !subset(snapshot.sources[row.ID], snapshot.sources[parent.ID]) || !subset(snapshot.destinations[row.ID], snapshot.destinations[parent.ID]) {
			return nil, ErrContext
		}
	}
	sort.Slice(snapshot.assignments, func(i, j int) bool { return snapshot.assignments[i].ID < snapshot.assignments[j].ID })
	return snapshot, nil
}

func validID(value string) bool {
	id, err := uuid.Parse(value)
	return err == nil && id.String() == value
}

type inventoryObject map[string]json.RawMessage

func (row *inventoryObject) UnmarshalJSON(raw []byte) error {
	decoder := json.NewDecoder(bytes.NewReader(raw))
	if token, err := decoder.Token(); err != nil || token != json.Delim('{') {
		return ErrContext
	}
	fields := inventoryObject{}
	for decoder.More() {
		token, err := decoder.Token()
		if err != nil {
			return ErrContext
		}
		key, ok := token.(string)
		if !ok || fields[key] != nil {
			return ErrContext
		}
		var value json.RawMessage
		if decoder.Decode(&value) != nil {
			return ErrContext
		}
		fields[key] = value
	}
	if token, err := decoder.Token(); err != nil || token != json.Delim('}') {
		return ErrContext
	}
	*row = fields
	return nil
}

func inventoryRows(raw json.RawMessage) ([]inventoryObject, error) {
	// Project identities without converting unrelated rich metadata/config to
	// Struct: that pre-existing contract permits JSON numbers beyond float64.
	var rows []inventoryObject
	if json.Unmarshal(raw, &rows) != nil || rows == nil {
		return nil, ErrContext
	}
	return rows, nil
}

func inventoryIdentity(raw json.RawMessage) (string, error) {
	value := new(structpb.Value)
	if protojson.Unmarshal(raw, value) != nil {
		return "", ErrContext
	}
	if _, ok := value.Kind.(*structpb.Value_StringValue); !ok {
		return "", ErrContext
	}
	id := value.GetStringValue()
	if id == "" || strings.ContainsRune(id, 0) {
		return "", ErrContext
	}
	return id, nil
}

// Every agent must establish both identities before any selector can be used.
// CF UUIDs and runtime IDs are separate namespaces, even when their text overlaps.
func inventoryAgents(raw json.RawMessage, masID string) (map[string]string, ids, error) {
	rows, err := inventoryRows(raw)
	if err != nil {
		return nil, nil, err
	}
	runtimeByCFID := map[string]string{}
	runtimeIDs := ids{}
	for _, row := range rows {
		cfID, err := inventoryIdentity(row["cf_agent_id"])
		if err != nil || !validID(cfID) || runtimeByCFID[cfID] != "" {
			return nil, nil, ErrContext
		}
		runtimeID, err := inventoryIdentity(row["agent_id"])
		if err != nil || runtimeIDs[runtimeID] {
			return nil, nil, ErrContext
		}
		if rawMASID, present := row["mas_id"]; present {
			owner, err := inventoryIdentity(rawMASID)
			if err != nil || owner != masID {
				return nil, nil, ErrContext
			}
		}
		runtimeByCFID[cfID] = runtimeID
		runtimeIDs[runtimeID] = true
	}
	return runtimeByCFID, runtimeIDs, nil
}

func inventory(raw json.RawMessage, key string) (ids, error) {
	rows, err := inventoryRows(raw)
	if err != nil {
		return nil, err
	}
	result := ids{}
	for _, row := range rows {
		id, err := inventoryIdentity(row[key])
		if err != nil || result[id] {
			return nil, ErrContext
		}
		result[id] = true
	}
	return result, nil
}
func expand(s selector, inventory ids, agentRuntimeByCFID map[string]string, groups map[string]ids, mcp bool) (ids, error) {
	switch s.Type {
	case "any":
		if s.CFAgentID != "" || s.GroupID != "" || s.MCPID != "" {
			return nil, ErrContext
		}
		return inventory, nil
	case "agent":
		runtimeID := agentRuntimeByCFID[s.CFAgentID]
		if mcp || s.GroupID != "" || s.MCPID != "" || !validID(s.CFAgentID) || runtimeID == "" || !inventory[runtimeID] {
			return nil, ErrContext
		}
		return ids{runtimeID: true}, nil
	case "group":
		if mcp || s.CFAgentID != "" || s.MCPID != "" || groups[s.GroupID] == nil {
			return nil, ErrContext
		}
		return groups[s.GroupID], nil
	case "mcp_server":
		if !mcp || s.CFAgentID != "" || s.GroupID != "" || !inventory[s.MCPID] {
			return nil, ErrContext
		}
		return ids{s.MCPID: true}, nil
	default:
		return nil, ErrContext
	}
}
func subset(child, parent ids) bool {
	for id := range child {
		if !parent[id] {
			return false
		}
	}
	return true
}
func validCoverage(value string) bool {
	return value == "any" || value == "request" || value == "response"
}
func covers(value string, direction cev1.Direction) bool {
	return value == "any" || value == "request" && direction == cev1.Direction_DIRECTION_REQUEST || value == "response" && direction == cev1.Direction_DIRECTION_RESPONSE
}

func validPolicy(raw json.RawMessage, definition *structpb.Struct) bool {
	var compact bytes.Buffer
	if json.Compact(&compact, raw) != nil || compact.Len() > maxPolicyBytes {
		return false
	}
	fields := definition.GetFields()
	for _, key := range []string{"id", "schema_version", "name", "description", "created_at", "updated_at", "created_by", "updated_by"} {
		value, ok := fields[key]
		if !ok {
			return false
		}
		if _, ok := value.Kind.(*structpb.Value_StringValue); !ok {
			return false
		}
	}
	if !validID(fields["id"].GetStringValue()) || fields["schema_version"].GetStringValue() != "1" || fields["name"].GetStringValue() == "" {
		return false
	}
	if _, obsolete := fields["effect"]; obsolete {
		return false
	}
	description := fields["description"].GetStringValue()
	if utf8.RuneCountInString(fields["name"].GetStringValue()) > 255 || utf8.RuneCountInString(description) > 8192 || strings.TrimFunc(description, func(r rune) bool {
		// Match Python str.isspace, including the ASCII information separators.
		return unicode.IsSpace(r) || (r >= 0x1c && r <= 0x1f)
	}) == "" {
		return false
	}
	for _, key := range []string{"created_at", "updated_at"} {
		if _, err := time.Parse(time.RFC3339Nano, fields[key].GetStringValue()); err != nil {
			return false
		}
	}
	if _, ok := fields["readonly"].GetKind().(*structpb.Value_BoolValue); !ok {
		return false
	}
	if _, ok := fields["extensions"].GetKind().(*structpb.Value_StructValue); !ok {
		return false
	}
	nodes := 0
	return validJSON(structpb.NewStructValue(definition), 0, &nodes)
}
func validJSON(v *structpb.Value, depth int, nodes *int) bool {
	*nodes++
	if depth > 16 || *nodes > 2048 {
		return false
	}
	switch x := v.Kind.(type) {
	case *structpb.Value_NumberValue:
		return !math.IsNaN(x.NumberValue) && !math.IsInf(x.NumberValue, 0) && (math.Trunc(x.NumberValue) != x.NumberValue || math.Abs(x.NumberValue) <= 9007199254740991)
	case *structpb.Value_StringValue:
		return !strings.ContainsRune(x.StringValue, 0)
	case *structpb.Value_StructValue:
		for k, c := range x.StructValue.Fields {
			if strings.ContainsRune(k, 0) || !validJSON(c, depth+1, nodes) {
				return false
			}
		}
	case *structpb.Value_ListValue:
		for _, c := range x.ListValue.Values {
			if !validJSON(c, depth+1, nodes) {
				return false
			}
		}
	}
	return true
}

// Select returns a presence-bearing envelope, preserving distinct assignments
// even when they reference the same policy. Request/response never swap IDs.
func (s *Snapshot) Select(protocol cev1.InteractionProtocol, direction cev1.Direction, source, destination string) *cev1.PolicySelection {
	selection := &cev1.PolicySelection{SchemaVersion: "1", Status: "none", Policies: []*cev1.PolicyApplication{}}
	protocolName := ""
	switch protocol {
	case cev1.InteractionProtocol_INTERACTION_PROTOCOL_A2A:
		protocolName = "a2a"
	case cev1.InteractionProtocol_INTERACTION_PROTOCOL_MCP:
		protocolName = "mcp"
	case cev1.InteractionProtocol_INTERACTION_PROTOCOL_LLM:
		return selection
	default:
		selection.Status = "protocol_unresolved"
		return selection
	}
	matches := func(row assignment) bool {
		return *row.Enabled && row.Protocol == protocolName && covers(row.Coverage, direction) && s.sources[row.ID][source] && s.destinations[row.ID][destination]
	}
	application := func(row assignment) *cev1.PolicyApplication {
		return &cev1.PolicyApplication{AssignmentId: row.ID, Effect: row.Effect, Coverage: row.Coverage, Policy: proto.Clone(s.policies[row.PolicyID]).(*structpb.Struct)}
	}
	children := map[string][]assignment{}
	for _, row := range s.assignments {
		if row.parentID() != "" && matches(row) {
			children[row.parentID()] = append(children[row.parentID()], row)
		}
	}
	for _, row := range s.assignments {
		if row.parentID() != "" || !matches(row) {
			continue
		}
		root := application(row)
		for _, child := range children[row.ID] {
			root.Exceptions = append(root.Exceptions, application(child))
		}
		selection.Policies = append(selection.Policies, root)
	}
	if len(selection.Policies) > 0 {
		selection.Status = "matched"
	}
	return selection
}
