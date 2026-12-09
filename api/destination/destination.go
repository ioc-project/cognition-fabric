// Copyright 2026 Cisco Systems, Inc. and its affiliates
//
// SPDX-License-Identifier: Apache-2.0

// Package destination resolves the generic destination and its deprecated alias.
package destination

import "errors"

// Resolve preserves identifier bytes. Callers retain their existing rules for
// whether an empty effective destination is permitted.
func Resolve(id, legacy string) (string, error) {
	if id != "" && legacy != "" && id != legacy {
		return "", errors.New("destination_id and destination_agent_id must match when both are supplied")
	}
	if id != "" {
		return id, nil
	}
	return legacy, nil
}
