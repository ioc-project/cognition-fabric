# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

package authz.roles.admin

import rego.v1
import data.authz.operations.workspaces
import data.authz.operations.users
import data.authz.operations.softwares
import data.authz.operations.cognition_fabric_node
import data.authz.operations.cognition_engine
import data.authz.operations.memory_provider
import data.authz.operations.multi_agentic_system
import data.authz.operations.policy
import data.authz.operations.agent_policy_group
import data.authz.operations.policy_assignment

# Admin role permissions - full access to all operations
allow if {
	input.user.role == "admin"
	input.resource == "workspace"
	input.operation in workspaces.admin
}

allow if {
	input.user.role == "admin"
	input.resource == "user"
	input.operation in users.admin
}

allow if {
	input.user.role == "admin"
	input.resource == "software"
	input.operation in softwares.admin
}

allow if {
	input.user.role == "admin"
	input.resource == "cognition_fabric_node"
	input.operation in cognition_fabric_node.admin
}

allow if {
	input.user.role == "admin"
	input.resource == "cognition_engine"
	input.operation in cognition_engine.admin
}

allow if {
	input.user.role == "admin"
	input.resource == "memory_provider"
	input.operation in memory_provider.admin
}

allow if {
	input.user.role == "admin"
	input.resource == "multi_agentic_system"
	input.operation in multi_agentic_system.admin
}

allow if {
	input.user.role == "admin"
	input.resource == "policy"
	input.operation in policy.admin
}

allow if {
	input.user.role == "admin"
	input.resource == "agent_policy_group"
	input.operation in agent_policy_group.admin
}

allow if {
	input.user.role == "admin"
	input.resource == "policy_assignment"
	input.operation in policy_assignment.admin
}
