# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""Policy configuration APIs. Saving configuration does not activate CE policy delivery."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from server.authn.auth import get_auth_user
from server.authz.authz_service import authz_service
from server.schemas.policy import (
    AgentPolicyGroupList,
    AgentPolicyGroupRead,
    AgentPolicyGroupWrite,
    PolicyAPIError,
    PolicyAssignmentList,
    PolicyAssignmentRead,
    PolicyAssignmentWrite,
    PolicyList,
    PolicyRead,
    PolicyWrite,
)
from server.services.policy import policy_service


class PolicyRoute(APIRoute):
    """Never reflect invalid policy data into a second JSON encoding failure."""

    def get_route_handler(self):
        handler = super().get_route_handler()

        def display(value):
            return str(value).encode("utf-8", errors="backslashreplace").decode("utf-8")[:512]

        async def validated(request):
            try:
                return await handler(request)
            except RequestValidationError as error:
                # Raw input/ctx may contain NaN, lone surrogates or policy content.
                # Preserve useful field diagnostics without reflecting that data.
                details = [
                    {
                        "type": display(item["type"]),
                        "loc": [part if isinstance(part, int) else display(part) for part in item["loc"]],
                        "msg": display(item["msg"]),
                    }
                    for item in error.errors()
                ]
                return JSONResponse(status_code=422, content={"detail": details})

        return validated


router = APIRouter(
    route_class=PolicyRoute,
    responses={
        403: {"description": "Permission denied"},
        404: {"model": PolicyAPIError, "description": "Resource not found in the accessible scope"},
        409: {"model": PolicyAPIError, "description": "Read-only policy, dependency or uniqueness conflict"},
        422: {"model": PolicyAPIError, "description": "Invalid payload, selector, membership or exception scope"},
    },
)


@router.get("/policies", response_model=PolicyList)
def list_policies(
    limit: int = Query(100, ge=1, le=100), offset: int = Query(0, ge=0), user: dict = Depends(get_auth_user)
):
    authz_service.require_permission(user, "list", "policy")
    return policy_service.list_policies(limit, offset)


@router.post("/policies", response_model=PolicyRead, status_code=201)
def create_policy(data: PolicyWrite, user: dict = Depends(get_auth_user)):
    authz_service.require_permission(user, "create", "policy")
    return policy_service.save_policy(data, user["id"])


@router.get("/policies/{policy_id}", response_model=PolicyRead)
def get_policy(policy_id: UUID, user: dict = Depends(get_auth_user)):
    authz_service.require_permission(user, "get", "policy")
    return policy_service.get_policy(policy_id)


@router.put("/policies/{policy_id}", response_model=PolicyRead)
def replace_policy(policy_id: UUID, data: PolicyWrite, user: dict = Depends(get_auth_user)):
    """Replace editable fields; id, readonly and audit metadata are server-owned."""
    authz_service.require_permission(user, "update", "policy")
    return policy_service.save_policy(data, user["id"], policy_id)


@router.delete("/policies/{policy_id}", status_code=204)
def delete_policy(policy_id: UUID, user: dict = Depends(get_auth_user)):
    authz_service.require_permission(user, "delete", "policy")
    policy_service.delete_policy(policy_id)


@router.get(
    "/workspaces/{workspace_id}/multi-agentic-systems/{mas_id}/agent-policy-groups", response_model=AgentPolicyGroupList
)
def list_groups(
    workspace_id: str,
    mas_id: str,
    limit: int = Query(100, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: dict = Depends(get_auth_user),
):
    authz_service.require_permission(user, "list", "agent_policy_group")
    return policy_service.list_owned(workspace_id, mas_id, user, "groups", limit, offset)


@router.post(
    "/workspaces/{workspace_id}/multi-agentic-systems/{mas_id}/agent-policy-groups",
    response_model=AgentPolicyGroupRead,
    status_code=201,
)
def create_agent_policy_group(
    workspace_id: str, mas_id: str, data: AgentPolicyGroupWrite, user: dict = Depends(get_auth_user)
):
    authz_service.require_permission(user, "create", "agent_policy_group")
    return policy_service.save_group(workspace_id, mas_id, data, user)


@router.get(
    "/workspaces/{workspace_id}/multi-agentic-systems/{mas_id}/agent-policy-groups/{group_id}",
    response_model=AgentPolicyGroupRead,
)
def get_agent_policy_group(workspace_id: str, mas_id: str, group_id: UUID, user: dict = Depends(get_auth_user)):
    authz_service.require_permission(user, "get", "agent_policy_group")
    return policy_service.get_owned(workspace_id, mas_id, group_id, user, "groups")


@router.put(
    "/workspaces/{workspace_id}/multi-agentic-systems/{mas_id}/agent-policy-groups/{group_id}",
    response_model=AgentPolicyGroupRead,
)
def replace_agent_policy_group(
    workspace_id: str, mas_id: str, group_id: UUID, data: AgentPolicyGroupWrite, user: dict = Depends(get_auth_user)
):
    """Replace editable configuration; references are validated atomically."""
    authz_service.require_permission(user, "update", "agent_policy_group")
    return policy_service.save_group(workspace_id, mas_id, data, user, group_id)


@router.delete(
    "/workspaces/{workspace_id}/multi-agentic-systems/{mas_id}/agent-policy-groups/{group_id}", status_code=204
)
def delete_agent_policy_group(workspace_id: str, mas_id: str, group_id: UUID, user: dict = Depends(get_auth_user)):
    authz_service.require_permission(user, "delete", "agent_policy_group")
    policy_service.delete_owned(workspace_id, mas_id, group_id, user, "groups")


@router.get(
    "/workspaces/{workspace_id}/multi-agentic-systems/{mas_id}/policy-assignments", response_model=PolicyAssignmentList
)
def list_assignments(
    workspace_id: str,
    mas_id: str,
    limit: int = Query(100, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: dict = Depends(get_auth_user),
):
    authz_service.require_permission(user, "list", "policy_assignment")
    return policy_service.list_owned(workspace_id, mas_id, user, "assignments", limit, offset)


@router.post(
    "/workspaces/{workspace_id}/multi-agentic-systems/{mas_id}/policy-assignments",
    response_model=PolicyAssignmentRead,
    status_code=201,
)
def create_policy_assignment(
    workspace_id: str, mas_id: str, data: PolicyAssignmentWrite, user: dict = Depends(get_auth_user)
):
    authz_service.require_permission(user, "create", "policy_assignment")
    return policy_service.save_assignment(workspace_id, mas_id, data, user)


@router.get(
    "/workspaces/{workspace_id}/multi-agentic-systems/{mas_id}/policy-assignments/{assignment_id}",
    response_model=PolicyAssignmentRead,
)
def get_policy_assignment(workspace_id: str, mas_id: str, assignment_id: UUID, user: dict = Depends(get_auth_user)):
    authz_service.require_permission(user, "get", "policy_assignment")
    return policy_service.get_owned(workspace_id, mas_id, assignment_id, user, "assignments")


@router.put(
    "/workspaces/{workspace_id}/multi-agentic-systems/{mas_id}/policy-assignments/{assignment_id}",
    response_model=PolicyAssignmentRead,
)
def replace_policy_assignment(
    workspace_id: str,
    mas_id: str,
    assignment_id: UUID,
    data: PolicyAssignmentWrite,
    user: dict = Depends(get_auth_user),
):
    """Replace editable configuration; references are validated atomically."""
    authz_service.require_permission(user, "update", "policy_assignment")
    return policy_service.save_assignment(workspace_id, mas_id, data, user, assignment_id)


@router.delete(
    "/workspaces/{workspace_id}/multi-agentic-systems/{mas_id}/policy-assignments/{assignment_id}", status_code=204
)
def delete_policy_assignment(workspace_id: str, mas_id: str, assignment_id: UUID, user: dict = Depends(get_auth_user)):
    authz_service.require_permission(user, "delete", "policy_assignment")
    policy_service.delete_owned(workspace_id, mas_id, assignment_id, user, "assignments")
