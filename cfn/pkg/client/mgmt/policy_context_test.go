// Copyright 2026 Cisco Systems, Inc. and its affiliates
//
// SPDX-License-Identifier: Apache-2.0

package mgmt

import (
	"context"
	"fmt"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

func TestPolicyContextOptInPreservesDefaultRead(t *testing.T) {
	queries := make(chan string, 2)
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		queries <- r.URL.RawQuery
		contextJSON := ""
		if r.URL.Query().Get("include_policy_context") == "true" {
			contextJSON = `,"policy_context":{"schema_version":"1","mas_id":"mas","policies":[],"groups":[],"assignments":[]}`
		}
		fmt.Fprintf(w, `{"id":"mas","workspace_id":"ws","agents":[],"mcp_servers":[]%s}`, contextJSON)
	}))
	defer server.Close()
	client := New(server.URL, time.Second)
	basic, err := client.GetMAS(context.Background(), "ws", "mas")
	if err != nil {
		t.Fatal(err)
	}
	withPolicies, err := client.GetMASWithPolicyContext(context.Background(), "ws", "mas")
	if err != nil {
		t.Fatal(err)
	}
	if len(basic.PolicyContext) != 0 || len(withPolicies.PolicyContext) == 0 || <-queries != "" || <-queries != "include_policy_context=true" {
		t.Fatal("default representation/query changed or missing context opt-in")
	}
}

func TestPolicyContextResponseBoundsAndRedactedErrors(t *testing.T) {
	for _, tc := range []struct {
		name   string
		status int
		body   string
	}{
		{"error content", 500, `private-policy-body`},
		{"oversized success", 200, strings.Repeat("x", 32*1024*1024+1)},
		{"malformed success", 200, `{"policy_context":`},
	} {
		t.Run(tc.name, func(t *testing.T) {
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				w.WriteHeader(tc.status)
				_, _ = w.Write([]byte(tc.body))
			}))
			defer server.Close()
			_, err := New(server.URL, time.Second*5).GetMASWithPolicyContext(context.Background(), "ws", "mas")
			if err == nil || strings.Contains(err.Error(), "private-policy-body") {
				t.Fatalf("invalid context response or leaked content: %v", err)
			}
		})
	}
}
