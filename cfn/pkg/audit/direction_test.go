// Copyright 2026 Cisco Systems, Inc. and its affiliates
//
// SPDX-License-Identifier: Apache-2.0

package audit

import (
	"bytes"
	"encoding/json"
	"testing"

	api "github.com/ioc-project/cognition-fabric/api/enforcement/v1"
	"google.golang.org/protobuf/encoding/protowire"
	"google.golang.org/protobuf/proto"
)

func TestProxyDirectionEvidence(t *testing.T) {
	for _, direction := range []*api.Direction{nil, api.Direction_DIRECTION_UNSPECIFIED.Enum(), api.Direction_DIRECTION_REQUEST.Enum(), api.Direction_DIRECTION_RESPONSE.Enum(), api.Direction(99).Enum(), api.Direction(-1).Enum()} {
		name := "omitted"
		if direction != nil {
			name = direction.String()
		}
		t.Run(name, func(t *testing.T) {
			record := proxyFixture(t, "mediation")
			record.Direction = direction
			before := proto.Clone(record)
			event, err := NewProxyAuditEvent(record)
			if err != nil {
				t.Fatal(err)
			}
			decoded, err := DecodeProxyInformation(event.AuditInformation)
			if err != nil || !proto.Equal(before, decoded) || !proto.Equal(before, record) {
				t.Fatalf("producer direction changed during validation/storage: %v %v", decoded, err)
			}
			var fields map[string]json.RawMessage
			if err := json.Unmarshal(event.AuditInformation, &fields); err != nil {
				t.Fatal(err)
			}
			if _, present := fields["direction"]; present != (direction != nil) {
				t.Fatal("legacy omission or explicit direction presence changed")
			}
			equal, err := EqualProxyInformation(event.AuditInformation, event.AuditInformation)
			if err != nil || !equal {
				t.Fatalf("identical retry mismatch: %v", err)
			}
			changed := proto.Clone(record).(*api.AuditRecord)
			changed.Direction = api.Direction(100).Enum()
			other, err := EncodeProxyInformation(changed)
			if err != nil {
				t.Fatal(err)
			}
			if equal, err := EqualProxyInformation(event.AuditInformation, other); err != nil || equal {
				t.Fatalf("changed direction must conflict for the same producer ID: %v", err)
			}
		})
	}
}

func TestProxyDirectionRetryAcrossSchemaUpgrade(t *testing.T) {
	for _, direction := range []api.Direction{0, 1, 2, 99, -1} {
		t.Run(direction.String(), func(t *testing.T) {
			current := proxyFixture(t, "mediation")
			current.Direction = direction.Enum()
			future := protowire.AppendString(protowire.AppendTag(nil, 999, protowire.BytesType), "future metadata")
			current.ProtoReflect().SetUnknown(future)
			older := proto.Clone(current).(*api.AuditRecord)
			older.Direction = nil
			// Simulate JSONB written when tag 30 was unknown to the receiver.
			older.ProtoReflect().SetUnknown(append(protowire.AppendVarint(protowire.AppendTag(nil, 30, protowire.VarintType), uint64(direction)), future...))
			stored, err := EncodeProxyInformation(older)
			if err != nil {
				t.Fatal(err)
			}
			storedBefore := bytes.Clone(stored)
			decoded, err := DecodeProxyInformation(stored)
			if err != nil || !proto.Equal(current, decoded) || !bytes.Equal(stored, storedBefore) {
				t.Fatalf("promoting direction must preserve future fields and historical JSON: %v", err)
			}
			retry, err := EncodeProxyInformation(current)
			if err != nil {
				t.Fatal(err)
			}
			if equal, err := EqualProxyInformation(stored, retry); err != nil || !equal {
				t.Fatalf("identical retry after direction becomes known must match: %v", err)
			}
			current.Direction = api.Direction(100).Enum()
			changed, err := EncodeProxyInformation(current)
			if err != nil {
				t.Fatal(err)
			}
			if equal, err := EqualProxyInformation(stored, changed); err != nil || equal {
				t.Fatalf("changed direction after upgrade must still conflict: %v", err)
			}
		})
	}
}
