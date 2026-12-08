# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

package authz.operations.policy

import rego.v1

admin := ["create_policy", "get_policy", "list_policy", "update_policy", "delete_policy"]
viewer := ["get_policy", "list_policy"]
guest := []
