// Copyright 2026 Cisco Systems, Inc. and its affiliates
//
// SPDX-License-Identifier: Apache-2.0

import {z} from 'zod';
import type {AssignmentWrite, PolicyAssignment, Policy, PolicyWrite} from '@/api/endpoints/policy';

export const coverageLabels = {any: 'All messages', request: 'Requests', response: 'Responses'};

function validText(value: string) {
  for (let i = 0; i < value.length; i++) {
    const code = value.charCodeAt(i);
    if (code === 0) return false;
    if (code >= 0xd800 && code <= 0xdbff) {
      const next = value.charCodeAt(++i);
      if (!(next >= 0xdc00 && next <= 0xdfff)) return false;
    } else if (code >= 0xdc00 && code <= 0xdfff) return false;
  }
  return true;
}
const text = (min: number, max: number) =>
  z
    .string()
    .refine((value) => validText(value) && [...value].length >= min && [...value].length <= max, `Use ${min}–${max} valid text characters (no NUL).`);
const selector = z.discriminatedUnion('type', [
  z.object({type: z.literal('any')}).strict(),
  z.object({type: z.literal('agent'), cf_agent_id: z.string().uuid()}).strict(),
  z.object({type: z.literal('group'), group_id: z.string().uuid()}).strict(),
  z.object({type: z.literal('mcp_server'), mcp_server_id: z.string().uuid()}).strict()
]);
export const GroupWriteSchema = z
  .object({
    name: text(1, 255),
    description: text(0, 8192).optional(),
    members: z
      .array(text(1, 255))
      .max(1024)
      .refine((items) => new Set(items).size === items.length, 'Duplicate group members')
      .optional()
  })
  .strict();
export const OnboardingGroupsSchema = z
  .array(GroupWriteSchema)
  .max(128)
  .refine((groups) => new Set(groups.map((group) => group.name)).size === groups.length, 'Duplicate group names');
export const AssignmentWriteSchema = z
  .object({
    policy_id: z.string().uuid(),
    protocol: z.enum(['a2a', 'mcp']),
    source: selector,
    destination: selector,
    coverage: z.enum(['any', 'request', 'response']).optional(),
    enabled: z.boolean().optional(),
    exception_to_assignment_id: z.string().uuid().nullable().optional()
  })
  .strict()
  .superRefine((body, context) => {
    if (body.source.type === 'mcp_server') context.addIssue({code: 'custom', path: ['source'], message: 'Source must be an agent, group or any'});
    const allowed = body.protocol === 'a2a' ? ['any', 'agent', 'group'] : ['any', 'mcp_server'];
    if (!allowed.includes(body.destination.type))
      context.addIssue({code: 'custom', path: ['destination'], message: 'Destination does not match protocol'});
  });
export const PolicyWriteSchema = z
  .object({
    schema_version: z.literal('1').optional(),
    name: text(1, 255),
    description: text(0, 8192),
    effect: z.enum(['allow', 'deny']),
    extensions: z.record(z.unknown()).optional()
  })
  .strict();

export function validateAssignment(value: unknown): AssignmentWrite {
  const result = AssignmentWriteSchema.safeParse(value);
  if (!result.success) throw new Error(result.error.issues.map((issue) => `${issue.path.join('.') || 'Assignment'}: ${issue.message}`).join('\n'));
  return value as AssignmentWrite;
}
export function parseAssignment(text: string): AssignmentWrite {
  return validateAssignment(JSON.parse(text));
}

// Switching editors is not a Save. Require only shapes the form can display;
// retain incomplete values and unsupported fields for validation on Save.
const draftSelector = z
  .object({type: z.string().optional(), cf_agent_id: z.string().optional(), group_id: z.string().optional(), mcp_server_id: z.string().optional()})
  .passthrough();
const AssignmentDraftSchema = z
  .object({
    policy_id: z.string().optional(),
    protocol: z.string().optional(),
    source: draftSelector.optional(),
    destination: draftSelector.optional(),
    coverage: z.string().optional(),
    enabled: z.boolean().optional(),
    exception_to_assignment_id: z.string().nullable().optional()
  })
  .passthrough();
export type AssignmentDraft = z.infer<typeof AssignmentDraftSchema>;
export type AssignmentSelectorDraft = z.infer<typeof draftSelector>;

export function parseAssignmentDraft(text: string): AssignmentDraft {
  let value: unknown;
  try {
    value = JSON.parse(text);
  } catch (cause) {
    throw new Error(`Assignment: ${cause instanceof Error ? cause.message : 'Invalid JSON'}\nYour JSON has been kept.`);
  }
  const result = AssignmentDraftSchema.safeParse(value);
  if (!result.success)
    throw new Error(
      `Cannot display this JSON in the form. Your JSON has been kept.\n${result.error.issues.map((issue) => `${issue.path.join('.') || 'Assignment'}: ${issue.message}`).join('\n')}`
    );
  return value as AssignmentDraft;
}

export function assignmentWrite(row?: PolicyAssignment): AssignmentWrite {
  if (!row)
    return {
      policy_id: '',
      protocol: 'a2a',
      source: {type: 'any'},
      destination: {type: 'any'},
      coverage: 'any',
      enabled: true,
      exception_to_assignment_id: null
    };
  return {
    policy_id: row.policy_id,
    protocol: row.protocol,
    source: row.source,
    destination: row.destination,
    coverage: row.coverage,
    enabled: row.enabled,
    exception_to_assignment_id: row.exception_to_assignment_id ?? null
  };
}
export function policyWrite(row?: Policy): PolicyWrite {
  if (!row) return {schema_version: '1', name: '', description: '', effect: 'deny', extensions: {}};
  return {schema_version: row.schema_version, name: row.name, description: row.description, effect: row.effect, extensions: row.extensions};
}

export function selectAssignmentParent(body: AssignmentDraft, parent: PolicyAssignment | null): AssignmentDraft {
  if (!parent) return {...body, exception_to_assignment_id: null};
  return {
    ...body,
    exception_to_assignment_id: parent.id,
    protocol: parent.protocol,
    coverage: parent.coverage === 'any' ? (body.coverage ?? 'any') : parent.coverage
  };
}

export function assignmentParentErrors(body: AssignmentDraft, assignments: PolicyAssignment[], selfId?: string): Record<string, string> {
  if (!body.exception_to_assignment_id) return {};
  const parent = assignments.find((candidate) => candidate.id === body.exception_to_assignment_id);
  if (!parent || parent.id === selfId || parent.exception_to_assignment_id)
    return {exception_to_assignment_id: 'Select a root assignment as the parent, or clear the parent to make an independent assignment.'};
  const errors: Record<string, string> = {};
  if (body.protocol !== parent.protocol) errors.protocol = 'Protocol must match the parent assignment. Clear the parent to change protocol.';
  if (parent.coverage !== 'any' && (body.coverage ?? 'any') !== parent.coverage)
    errors.coverage = `Coverage must be ${coverageLabels[parent.coverage]} to match the parent assignment.`;
  return errors;
}

export function policyAssignmentOptions(policies: Policy[]): {value: string; label: string}[] {
  const options = policies.map((policy) => ({
    value: policy.id,
    label: `${policy.name} · ${policy.effect === 'allow' ? 'Allow' : 'Deny'}${policy.readonly ? ' · Read Only' : ''}`
  }));
  const counts = new Map<string, number>();
  for (const {label} of options) counts.set(label, (counts.get(label) ?? 0) + 1);
  return options.map((option) => ((counts.get(option.label) ?? 0) > 1 ? {...option, label: `${option.label} · Policy ${option.value}`} : option));
}

/** Present schema diagnostics in the same field language as the UI forms. */
export function policyFieldErrors(issues: {path: (string | number)[]; message: string}[], value: unknown): Record<string, string> {
  const labels = new Map(
    Object.entries({
      name: 'Name',
      description: 'Description',
      policy_id: 'Policy',
      protocol: 'Protocol',
      source: 'Source',
      destination: 'Destination',
      coverage: 'Coverage',
      members: 'Members',
      exception_to_assignment_id: 'Parent assignment'
    })
  );
  const errors: Record<string, string> = Object.create(null);
  for (const issue of issues) {
    const key = String(issue.path[0] ?? 'root');
    if (errors[key]) continue;
    const label = labels.get(key) ?? 'Field';
    let input: unknown = value;
    for (const part of issue.path) input = input && typeof input === 'object' ? (input as Record<string, unknown>)[part] : undefined;
    errors[key] =
      input === '' || input === undefined || input === null
        ? `${label} is required`
        : key === 'name'
          ? 'Name must use valid text and be at most 255 characters'
          : key === 'description'
            ? 'Description must use valid text and be at most 8,192 characters'
            : key === 'policy_id'
              ? 'Select a valid policy'
              : key === 'protocol'
                ? 'Select a supported protocol'
                : key === 'source' || key === 'destination'
                  ? issue.path[1] === 'cf_agent_id'
                    ? `Select a valid CF agent UUID for the ${label.toLowerCase()}`
                    : `Check the ${label.toLowerCase()} selection`
                  : key === 'members'
                    ? 'Select each registered agent only once'
                    : key === 'coverage'
                      ? 'Select a supported coverage'
                      : 'Check the entered values';
  }
  return errors;
}

export function clearPolicyFieldError(errors: Record<string, string>, name: string): Record<string, string> {
  const next = {...errors};
  delete next[name];
  delete next[name.split('.')[0]];
  return next;
}
