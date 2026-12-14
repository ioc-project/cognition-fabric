// Copyright 2026 Cisco Systems, Inc. and its affiliates
//
// SPDX-License-Identifier: Apache-2.0

import {apiClient} from '../client';
import type {components} from '../generated/schema';
import {collectPages} from '@/lib/policy-pagination';

export type Policy = components['schemas']['PolicyRead'];
export type PolicyWrite = components['schemas']['PolicyWrite'];
export type AgentPolicyGroup = components['schemas']['AgentPolicyGroupRead'];
export type GroupWrite = components['schemas']['AgentPolicyGroupWrite'];
export type PolicyAssignment = components['schemas']['PolicyAssignmentRead'];
// The API accepts omitted defaults; generated types mark defaulted fields required.
type GeneratedAssignmentWrite = components['schemas']['PolicyAssignmentWrite'];
export type AssignmentWrite = Omit<GeneratedAssignmentWrite, 'coverage' | 'enabled'> &
  Partial<Pick<GeneratedAssignmentWrite, 'coverage' | 'enabled'>>;
export type Selector = AssignmentWrite['source'];

function assignmentBody(body: AssignmentWrite): GeneratedAssignmentWrite {
  return {...body, coverage: body.coverage ?? 'any', enabled: body.enabled ?? true};
}

function result<T>({data, error}: {data?: T; error?: unknown}): T {
  if (error) throw error;
  if (data === undefined) throw new Error('Empty Management API response');
  return data;
}

export const policyApi = {
  async getPolicy(workspace_id: string, policy_id: string): Promise<Policy> {
    return result(await apiClient.GET('/api/policies/{policy_id}', {params: {path: {policy_id}, query: {workspace_id}}}));
  },
  async listPolicies(workspace_id: string, offset = 0, limit = 100) {
    return result(await apiClient.GET('/api/policies', {params: {query: {workspace_id, limit, offset}}}));
  },
  async allPolicies(workspace_id: string): Promise<Policy[]> {
    return collectPages(async (offset) => {
      const page = await policyApi.listPolicies(workspace_id, offset);
      return {items: page.policies, total: page.total};
    });
  },
  async createPolicy(workspace_id: string, body: PolicyWrite): Promise<Policy> {
    return result(await apiClient.POST('/api/policies', {params: {query: {workspace_id}}, body}));
  },
  async updatePolicy(workspace_id: string, policy_id: string, body: PolicyWrite): Promise<Policy> {
    return result(await apiClient.PUT('/api/policies/{policy_id}', {params: {path: {policy_id}, query: {workspace_id}}, body}));
  },
  async deletePolicy(workspace_id: string, policy_id: string): Promise<void> {
    const {error} = await apiClient.DELETE('/api/policies/{policy_id}', {params: {path: {policy_id}, query: {workspace_id}}});
    if (error) throw error;
  },
  async listGroups(workspace_id: string, mas_id: string, offset = 0, limit = 100) {
    return result(
      await apiClient.GET('/api/workspaces/{workspace_id}/multi-agentic-systems/{mas_id}/agent-policy-groups', {
        params: {path: {workspace_id, mas_id}, query: {limit, offset}}
      })
    );
  },
  async allGroups(workspace_id: string, mas_id: string): Promise<AgentPolicyGroup[]> {
    return collectPages(async (offset) => {
      const page = await policyApi.listGroups(workspace_id, mas_id, offset);
      return {items: page.groups, total: page.total};
    });
  },
  async createGroup(workspace_id: string, mas_id: string, body: GroupWrite): Promise<AgentPolicyGroup> {
    return result(
      await apiClient.POST('/api/workspaces/{workspace_id}/multi-agentic-systems/{mas_id}/agent-policy-groups', {
        params: {path: {workspace_id, mas_id}},
        body
      })
    );
  },
  async updateGroup(workspace_id: string, mas_id: string, group_id: string, body: GroupWrite): Promise<AgentPolicyGroup> {
    return result(
      await apiClient.PUT('/api/workspaces/{workspace_id}/multi-agentic-systems/{mas_id}/agent-policy-groups/{group_id}', {
        params: {path: {workspace_id, mas_id, group_id}},
        body
      })
    );
  },
  async deleteGroup(workspace_id: string, mas_id: string, group_id: string): Promise<void> {
    const {error} = await apiClient.DELETE('/api/workspaces/{workspace_id}/multi-agentic-systems/{mas_id}/agent-policy-groups/{group_id}', {
      params: {path: {workspace_id, mas_id, group_id}}
    });
    if (error) throw error;
  },
  async listAssignments(workspace_id: string, mas_id: string, offset = 0, limit = 100) {
    return result(
      await apiClient.GET('/api/workspaces/{workspace_id}/multi-agentic-systems/{mas_id}/policy-assignments', {
        params: {path: {workspace_id, mas_id}, query: {limit, offset}}
      })
    );
  },
  async allAssignments(workspace_id: string, mas_id: string): Promise<PolicyAssignment[]> {
    return collectPages(async (offset) => {
      const page = await policyApi.listAssignments(workspace_id, mas_id, offset);
      return {items: page.assignments, total: page.total};
    });
  },
  async createAssignment(workspace_id: string, mas_id: string, body: AssignmentWrite): Promise<PolicyAssignment> {
    return result(
      await apiClient.POST('/api/workspaces/{workspace_id}/multi-agentic-systems/{mas_id}/policy-assignments', {
        params: {path: {workspace_id, mas_id}},
        body: assignmentBody(body)
      })
    );
  },
  async updateAssignment(workspace_id: string, mas_id: string, assignment_id: string, body: AssignmentWrite): Promise<PolicyAssignment> {
    return result(
      await apiClient.PUT('/api/workspaces/{workspace_id}/multi-agentic-systems/{mas_id}/policy-assignments/{assignment_id}', {
        params: {path: {workspace_id, mas_id, assignment_id}},
        body: assignmentBody(body)
      })
    );
  },
  async deleteAssignment(workspace_id: string, mas_id: string, assignment_id: string): Promise<void> {
    const {error} = await apiClient.DELETE('/api/workspaces/{workspace_id}/multi-agentic-systems/{mas_id}/policy-assignments/{assignment_id}', {
      params: {path: {workspace_id, mas_id, assignment_id}}
    });
    if (error) throw error;
  }
};
