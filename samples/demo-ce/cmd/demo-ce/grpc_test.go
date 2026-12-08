// Copyright 2026 Cisco Systems, Inc. and its affiliates
//
// SPDX-License-Identifier: Apache-2.0

package main

import (
	"context"
	"fmt"
	"net"
	"strings"
	"testing"
	"time"

	cev1 "github.com/ioc-project/cognition-fabric/api/ce/v1"
	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials/insecure"
	"google.golang.org/protobuf/proto"
	"google.golang.org/protobuf/types/known/structpb"
)

type recordingCE struct {
	cev1.UnimplementedCognitionEngineServer
	received chan *cev1.EvaluateRequest
}

func (c *recordingCE) Evaluate(_ context.Context, request *cev1.EvaluateRequest) (*cev1.EvaluateResponse, error) {
	c.received <- request
	return &cev1.EvaluateResponse{Outcome: cev1.Decision_DECISION_ALLOW}, nil
}

func TestProductionGRPCServerAcceptsLargePolicySelection(t *testing.T) {
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer listener.Close()
	server := newGRPCServer()
	defer server.Stop()
	recorder := &recordingCE{received: make(chan *cev1.EvaluateRequest, 1)}
	cev1.RegisterCognitionEngineServer(server, recorder)
	go func() { _ = server.Serve(listener) }()
	conn, err := grpc.NewClient(listener.Addr().String(), grpc.WithTransportCredentials(insecure.NewCredentials()))
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close()
	selection := &cev1.PolicySelection{SchemaVersion: "1", Status: "matched"}
	for n := 0; n < 8; n++ {
		definition, err := structpb.NewStruct(map[string]any{
			"id": "11111111-1111-4111-8111-111111111111", "schema_version": "1", "name": "PII", "description": "Protect data", "effect": "deny", "readonly": false,
			"created_at": "2026-12-08T00:00:00Z", "updated_at": "2026-12-08T00:00:00Z", "created_by": "admin", "updated_by": "admin",
			"extensions": map[string]any{"opaque": strings.Repeat("x", 12<<10)},
		})
		if err != nil {
			t.Fatal(err)
		}
		selection.Policies = append(selection.Policies, &cev1.PolicyApplication{AssignmentId: fmt.Sprintf("22222222-2222-4222-8222-%012d", n), Coverage: "any", Policy: definition})
	}
	request := &cev1.EvaluateRequest{MasId: "mas", SourceAgentId: "a", DestinationId: proto.String("b"), PolicySelection: selection}
	if size := proto.Size(request); size <= 65536 || size > maxGRPCReceiveBytes {
		t.Fatalf("fixture does not test the former 64KiB receiver limit: %d", size)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	response, err := cev1.NewCognitionEngineClient(conn).Evaluate(ctx, request)
	if err != nil || response.GetOutcome() != cev1.Decision_DECISION_ALLOW {
		t.Fatalf("large selection was rejected: %v %v", response, err)
	}
	select {
	case received := <-recorder.received:
		if !proto.Equal(request, received) {
			t.Fatal("request changed in transport")
		}
	case <-ctx.Done():
		t.Fatal("request was not received")
	}
}
