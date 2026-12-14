// Copyright 2026 Cisco Systems, Inc. and its affiliates
//
// SPDX-License-Identifier: Apache-2.0

'use client';

import useSWR, {mutate as globalMutate} from 'swr';
import {policyApi} from '@/api/endpoints/policy';
import {swrKeys} from '@/lib/swr-config';

export function usePolicyOptions(workspaceId: string) {
  return useSWR(workspaceId ? swrKeys.policyOptions(workspaceId) : null, () => policyApi.allPolicies(workspaceId), {keepPreviousData: false});
}
export function refreshPolicies(workspaceId: string, policyId?: string) {
  return Promise.all([
    globalMutate(swrKeys.policyOptions(workspaceId)),
    // Clear unmounted detail data and its deduplication entry too, so reopening
    // an edited/deleted definition cannot reuse a stale record for editing.
    ...(policyId ? [globalMutate(swrKeys.policyDetails(workspaceId, policyId), undefined, {revalidate: true})] : [])
  ]);
}

export function usePolicy(workspaceId: string, policyId: string) {
  return useSWR(workspaceId && policyId ? swrKeys.policyDetails(workspaceId, policyId) : null, () => policyApi.getPolicy(workspaceId, policyId), {
    keepPreviousData: false
  });
}

export function useMASPolicyAssignmentCount(workspaceId: string, masId: string) {
  return useSWR(
    workspaceId && masId ? swrKeys.masPolicyAssignmentCount(workspaceId, masId) : null,
    async () => (await policyApi.listAssignments(workspaceId, masId, 0, 1)).total,
    {keepPreviousData: false}
  );
}

export function useMASPolicies(workspaceId: string, masId: string) {
  return useSWR(
    workspaceId && masId ? swrKeys.masPolicies(workspaceId, masId) : null,
    async () => {
      const [groups, assignments] = await Promise.all([policyApi.allGroups(workspaceId, masId), policyApi.allAssignments(workspaceId, masId)]);
      return {groups, assignments};
    },
    {
      keepPreviousData: false,
      onSuccess: (data) => {
        // Publish only snapshots SWR accepts, so a superseded request cannot
        // restore an older count after a write or Retry.
        void globalMutate(swrKeys.masPolicyAssignmentCount(workspaceId, masId), data.assignments.length, {revalidate: false});
      }
    }
  );
}
