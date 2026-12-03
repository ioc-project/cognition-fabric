// Copyright 2026 Cisco Systems, Inc. and its affiliates
//
// SPDX-License-Identifier: Apache-2.0

package audit

import (
	"testing"

	"google.golang.org/protobuf/proto"
)

func TestProxyAuditWithDestinationIDOnly(t *testing.T) {
	record := proxyFixture(t, "mediation")
	record.DestinationId = proto.String(record.GetDestinationAgentId())
	record.DestinationAgentId = ""
	before := proto.Clone(record)
	event, err := NewProxyAuditEvent(record)
	if err != nil {
		t.Fatal(err)
	}
	decoded, err := DecodeProxyInformation(event.AuditInformation)
	if err != nil || !proto.Equal(before, decoded) || !proto.Equal(before, record) {
		t.Fatalf("producer record changed during validation/storage: %v %v", decoded, err)
	}
}
