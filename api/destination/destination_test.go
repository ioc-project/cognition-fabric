// Copyright 2026 Cisco Systems, Inc. and its affiliates
//
// SPDX-License-Identifier: Apache-2.0

package destination_test

import (
	"testing"

	"github.com/ioc-project/cognition-fabric/api/destination"
)

func TestResolve(t *testing.T) {
	for _, tc := range []struct {
		id, legacy, want string
		conflict         bool
	}{
		{"", "", "", false}, {"model", "", "model", false}, {"", "server", "server", false},
		{"agent", "agent", "agent", false}, {"model", "other", "", true}, {" a ", "", " a ", false},
	} {
		got, err := destination.Resolve(tc.id, tc.legacy)
		if got != tc.want || (err != nil) != tc.conflict {
			t.Fatalf("%q/%q: %q, %v", tc.id, tc.legacy, got, err)
		}
	}
}
