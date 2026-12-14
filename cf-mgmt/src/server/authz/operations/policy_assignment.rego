# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

package authz.operations.policy_assignment

import rego.v1

admin := ["create_policy_assignment", "get_policy_assignment", "list_policy_assignment", "update_policy_assignment", "delete_policy_assignment"]
viewer := ["get_policy_assignment", "list_policy_assignment"]
guest := []
