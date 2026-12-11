# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

package authz.operations.agent_policy_group

import rego.v1

admin := ["create_agent_policy_group", "get_agent_policy_group", "list_agent_policy_group", "update_agent_policy_group", "delete_agent_policy_group"]
viewer := ["get_agent_policy_group", "list_agent_policy_group"]
guest := []
