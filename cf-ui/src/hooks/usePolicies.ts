// Copyright 2026 Cisco Systems, Inc. and its affiliates
//
// SPDX-License-Identifier: Apache-2.0

'use client';

import useSWR, {mutate as globalMutate, type KeyedMutator} from 'swr';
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
  return useSWR(workspaceId && masId ? swrKeys.masPolicies(workspaceId, masId) : null, () => fetchMASPolicies(workspaceId, masId), {
    keepPreviousData: false,
    onSuccess: (data) => {
      // Publish only snapshots SWR accepts, so a superseded request cannot
      // restore an older count after a write or Retry.
      void globalMutate(swrKeys.masPolicyAssignmentCount(workspaceId, masId), data.assignments.length, {revalidate: false});
    }
  });
}

export async function fetchMASPolicies(workspaceId: string, masId: string) {
  const [groups, assignments] = await Promise.all([policyApi.allGroups(workspaceId, masId), policyApi.allAssignments(workspaceId, masId)]);
  return {groups, assignments};
}

/** Unlike a no-argument SWR revalidation, this rejects on a failed fetch. */
export async function refreshMASPolicies(workspaceId: string, masId: string, mutate: KeyedMutator<Awaited<ReturnType<typeof fetchMASPolicies>>>) {
  let countUpdate: Promise<unknown> | undefined;
  const data = await mutate(fetchMASPolicies(workspaceId, masId), {
    revalidate: false,
    throwOnError: true,
    populateCache: (fresh) => {
      // SWR skips this callback for superseded mutations, but still returns
      // their result. Publish the count only with an accepted configuration.
      countUpdate = globalMutate(swrKeys.masPolicyAssignmentCount(workspaceId, masId), fresh.assignments.length, {revalidate: false});
      return fresh;
    }
  });
  if (!countUpdate || !data) throw new Error('Policy configuration refresh was superseded; retry to load current decisions');
  await countUpdate;
  return data;
}
