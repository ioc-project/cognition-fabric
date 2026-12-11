// Copyright 2026 Cisco Systems, Inc. and its affiliates
//
// SPDX-License-Identifier: Apache-2.0

//go:build integration

package integration_test

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"time"

	enforcementv1 "github.com/ioc-project/cognition-fabric/api/enforcement/v1"
	. "github.com/onsi/ginkgo/v2"
	. "github.com/onsi/gomega"
)

var _ = Describe("Management policy contract", Serial, func() {
	It("delivers shared REST definitions and matching exceptions through the CFN process", func() {
		_ = registerAndWaitCASA()
		data, err := os.ReadFile(filepath.Join(moduleRoot(), "../api/mgmt/testdata/policy-context-v1.json"))
		Expect(err).NotTo(HaveOccurred())
		// Only the test suite's MAS/workspace identities differ from the fixture.
		wire := strings.ReplaceAll(string(data), "00000001-1111-4111-8111-111111111111", ids.workspaceID)
		wire = strings.ReplaceAll(wire, "00000002-1111-4111-8111-111111111111", ids.masID)
		var fixture map[string]any
		Expect(json.Unmarshal([]byte(wire), &fixture)).To(Succeed())
		mgmt.SetPolicyFixture(fixture)
		definitions := fixture["policy_context"].(map[string]any)["policies"].([]any)
		ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
		defer cancel()
		conn, err := dialEnforcement(ctx)
		Expect(err).NotTo(HaveOccurred())
		defer conn.Close()
		client := enforcementv1.NewEnforcementClient(conn)
		for _, tc := range []struct {
			protocol            enforcementv1.InteractionProtocol
			direction           enforcementv1.Direction
			source, destination string
			roots, exceptions   int
		}{
			{2, 1, "initiator", "receiver", 1, 0},
			{2, 2, "initiator", "receiver", 1, 1},
			{2, 0, "initiator", "receiver", 1, 0},
			{3, 1, "initiator", "00000005-1111-4111-8111-111111111111", 1, 0},
			{3, 2, "initiator", "00000005-1111-4111-8111-111111111111", 1, 0},
			{2, 1, "receiver", "receiver", 0, 0},
		} {
			ce.Reset()
			_, err := client.GetDisposition(ctx, &enforcementv1.GetDispositionRequest{Payload: &enforcementv1.GetDispositionPayload{
				MasId: ids.masID, SourceAgentId: tc.source, DestinationAgentId: tc.destination,
				Protocol: tc.protocol, Direction: tc.direction.Enum(), TraceId: "contract-trace", SpanId: "contract-span",
			}})
			Expect(err).NotTo(HaveOccurred())
			received := ce.LastEvaluate()
			Expect(received).NotTo(BeNil())
			Expect(int32(received.Protocol)).To(Equal(int32(tc.protocol)))
			Expect(int32(received.Direction)).To(Equal(int32(tc.direction)))
			selection := received.GetPolicySelection()
			Expect(selection.GetPolicies()).To(HaveLen(tc.roots))
			if tc.roots == 0 {
				Expect(selection.GetStatus()).To(Equal("none"))
				continue
			}
			Expect(selection.GetStatus()).To(Equal("matched"))
			root := selection.Policies[0]
			Expect(root.Effect).To(Equal("deny"))
			rootID := "00000009-1111-4111-8111-111111111111"
			if tc.protocol == enforcementv1.InteractionProtocol_INTERACTION_PROTOCOL_MCP {
				rootID = "0000000b-1111-4111-8111-111111111111"
			}
			Expect(root.AssignmentId).To(Equal(rootID))
			Expect(root.Coverage).To(Equal("any"))
			Expect(root.Policy.AsMap()).To(Equal(definitions[0]))
			Expect(root.Exceptions).To(HaveLen(tc.exceptions))
			if tc.exceptions > 0 {
				Expect(root.Exceptions[0].Effect).To(Equal("allow"))
				Expect(root.Exceptions[0].AssignmentId).To(Equal("0000000a-1111-4111-8111-111111111111"))
				Expect(root.Exceptions[0].Coverage).To(Equal("response"))
				Expect(root.Exceptions[0].Policy.AsMap()).To(Equal(definitions[1]))
			}
		}
	})
})
