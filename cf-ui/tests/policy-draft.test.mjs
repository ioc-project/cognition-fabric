// Copyright 2026 Cisco Systems, Inc. and its affiliates
//
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import test from 'node:test';
import ts from 'typescript';

function sourceModule(relative) {
  const url = new URL(relative, import.meta.url);
  const compiled = ts.transpileModule(readFileSync(url, 'utf8'), {
    compilerOptions: {module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022}
  }).outputText;
  const module = {exports: {}};
  new Function('require', 'module', 'exports', compiled)(createRequire(url), module, module.exports);
  return module.exports;
}
const {
  assignmentWrite,
  parseAssignment,
  parseAssignmentDraft,
  validateAssignment,
  policyWrite,
  GroupWriteSchema,
  OnboardingGroupsSchema,
  policyFieldErrors,
  clearPolicyFieldError,
  selectAssignmentParent,
  assignmentParentErrors,
  policyAssignmentOptions
} = sourceModule('../src/components/policies/policy-draft.ts');
const {collectPages} = sourceModule('../src/lib/policy-pagination.ts');
const id = '11111111-1111-4111-8111-111111111111';
const groupId = '22222222-2222-4222-8222-222222222222';
const parentId = '33333333-3333-4333-8333-333333333333';
const cfAgentId = '44444444-4444-4444-8444-444444444444';
const request = {
  ...assignmentWrite(),
  policy_id: id,
  coverage: 'response',
  enabled: false,
  source: {type: 'group', group_id: groupId},
  destination: {type: 'agent', cf_agent_id: cfAgentId},
  exception_to_assignment_id: parentId
};

test('selecting a parent aligns narrow coverage without losing the draft; detachment is explicit', () => {
  for (const coverage of ['request', 'response']) {
    const parent = {...request, id: parentId, coverage, protocol: 'a2a', exception_to_assignment_id: null};
    const draft = {...request, coverage: 'any', exception_to_assignment_id: null, future: {keep: true}};
    const before = structuredClone(draft);
    const child = selectAssignmentParent(draft, parent);
    assert.equal(child.exception_to_assignment_id, parentId);
    assert.equal(child.coverage, coverage);
    assert.deepEqual(child.source, draft.source);
    assert.deepEqual(child.future, draft.future);
    assert.deepEqual(assignmentParentErrors(child, [parent]), {});
    assert.deepEqual(draft, before);
    assert.deepEqual(selectAssignmentParent(child, null), {...child, exception_to_assignment_id: null});
  }
  const broad = {...request, id: parentId, coverage: 'any', exception_to_assignment_id: null};
  assert.equal(selectAssignmentParent(request, broad).coverage, 'response');
});

test('parent validation rejects stale or incompatible form and JSON drafts without promoting them to roots', () => {
  const parent = {...request, id: parentId, coverage: 'request', exception_to_assignment_id: null};
  for (const body of [request, {...request, protocol: 'mcp', destination: {type: 'any'}}, {...request, coverage: undefined}]) {
    const draft = parseAssignmentDraft(JSON.stringify(body));
    const before = structuredClone(draft);
    assert.ok(Object.keys(assignmentParentErrors(draft, [parent])).length);
    assert.deepEqual(draft, before);
    assert.equal(draft.exception_to_assignment_id, parentId);
  }
  for (const parents of [[], [{...parent, exception_to_assignment_id: groupId}]]) {
    assert.ok(assignmentParentErrors(request, parents).exception_to_assignment_id);
  }
  assert.ok(assignmentParentErrors(request, [parent], parentId).exception_to_assignment_id);
  assert.deepEqual(assignmentParentErrors({...request, exception_to_assignment_id: null}, []), {});
});

test('duplicate policy choices show full identifying IDs, while unique choices retain concise labels', () => {
  const policies = [
    {id, name: 'Same policy', effect: 'deny', readonly: false},
    {id: groupId, name: 'Same policy', effect: 'deny', readonly: false},
    {id: parentId, name: 'Other policy', effect: 'allow', readonly: true}
  ];
  const before = structuredClone(policies);
  const options = policyAssignmentOptions(policies);
  assert.ok(options[0].label.endsWith(`Policy ${id}`));
  assert.ok(options[1].label.endsWith(`Policy ${groupId}`));
  assert.equal(options[2].label, 'Other policy · Allow · Read Only');
  assert.equal(new Set(options.map(({label}) => label)).size, options.length);
  assert.deepEqual(policies, before);
});

test('edit JSON retains CF agent UUIDs, group IDs, disabled state, response coverage and parent without sending read metadata', () => {
  const saved = {...request, id: groupId, mas_id: 'mas', updated_at: 'timestamp', created_by: 'owner'};
  const editable = assignmentWrite(saved);
  assert.deepEqual(editable, request);
  assert.deepEqual(parseAssignment(JSON.stringify(editable)), request);
  assert.deepEqual(validateAssignment({...editable, exception_to_assignment_id: null}), {...request, exception_to_assignment_id: null});
  assert.throws(() => parseAssignment(JSON.stringify(saved)), /Unrecognized/);
});
test('invalid JSON, selectors and write fields never produce a writable body', () => {
  for (const value of [
    '{',
    '[]',
    'null',
    JSON.stringify({...request, enabled: 'false'}),
    JSON.stringify({...request, readonly: false}),
    JSON.stringify({...request, protocol: 'mcp'}),
    JSON.stringify({...request, coverage: 'both'}),
    JSON.stringify({...request, source: {type: 'mcp_server', mcp_server_id: id}}),
    JSON.stringify({...request, destination: {type: 'agent', cf_agent_id: '\ud800'}})
  ]) {
    assert.throws(() => parseAssignment(value));
  }
  assert.throws(() => parseAssignment(`{"__proto__":{},${JSON.stringify(request).slice(1)}`));
  assert.deepEqual(parseAssignment(JSON.stringify({...request, protocol: 'mcp', destination: {type: 'mcp_server', mcp_server_id: id}})).destination, {
    type: 'mcp_server',
    mcp_server_id: id
  });
});
test('agent assignment endpoints accept CF UUIDs and reject missing, malformed and incorrectly typed references', () => {
  for (const endpoint of ['source', 'destination']) {
    const body = {...request, [endpoint]: {type: 'agent', cf_agent_id: cfAgentId}};
    assert.deepEqual(validateAssignment(body), body);
    assert.deepEqual(parseAssignment(JSON.stringify(body)), body);
    for (const value of [undefined, '', 'callee', `${cfAgentId}x`, null, 7, {}, []]) {
      assert.throws(() => validateAssignment({...body, [endpoint]: {type: 'agent', cf_agent_id: value}}));
    }
  }
});
test('legacy runtime agent selectors are retained as drafts and cannot pass Save, including alongside a valid CF UUID', () => {
  for (const endpoint of ['source', 'destination']) {
    for (const selector of [
      {type: 'agent', agent_id: 'callee'},
      {type: 'agent', agent_id: cfAgentId},
      {type: 'agent', cf_agent_id: cfAgentId, agent_id: 'callee'}
    ]) {
      const body = {...request, [endpoint]: selector};
      const draft = parseAssignmentDraft(JSON.stringify(body));
      assert.deepEqual(draft, body);
      assert.deepEqual(JSON.parse(JSON.stringify(draft)), body);
      assert.throws(() => validateAssignment(draft));
      assert.throws(() => parseAssignment(JSON.stringify(draft)), /Unrecognized/);
    }
  }
});
test('switching editors accepts untouched create and exception drafts while Save still rejects them', () => {
  for (const draft of [assignmentWrite(), {...assignmentWrite(), exception_to_assignment_id: parentId}]) {
    assert.deepEqual(parseAssignmentDraft(JSON.stringify(draft)), draft);
    assert.throws(() => parseAssignment(JSON.stringify(draft)));
  }
});
test('incomplete endpoint selections and unsupported values survive editor round trips', () => {
  for (const draft of [
    {},
    {policy_id: '', source: {type: 'agent', cf_agent_id: ''}},
    {...request, source: {type: 'agent', cf_agent_id: '44444444-'}},
    {...request, destination: {type: 'group', group_id: ''}},
    {...request, protocol: 'future', coverage: 'future', future: {keep: [false, null]}, source: {type: 'future', extra: 'keep'}},
    {...request, readonly: true},
    {...request, source: {...request.source, extra: 'keep'}}
  ]) {
    const formDraft = parseAssignmentDraft(JSON.stringify(draft));
    assert.deepEqual(JSON.parse(JSON.stringify(formDraft)), draft);
    assert.throws(() => validateAssignment(formDraft));
  }
});
test('editor switching preserves valid optional omissions and explicit false/null values without defaults', () => {
  const minimal = {policy_id: request.policy_id, protocol: request.protocol, source: request.source, destination: request.destination};
  for (const draft of [request, minimal, {...request, enabled: false, exception_to_assignment_id: null}]) {
    const result = parseAssignmentDraft(JSON.stringify(draft));
    assert.deepEqual(result, draft);
    assert.deepEqual(validateAssignment(result), draft);
  }
});
test('unsafe JSON shapes stay in JSON mode rather than reaching controls or being coerced', () => {
  for (const value of [
    '{',
    '[]',
    'null',
    '"text"',
    'false',
    ...[
      {...request, source: null},
      {...request, destination: []},
      ...[null, 7, false, {}, []].map((cf_agent_id) => ({...request, source: {type: 'agent', cf_agent_id}})),
      {...request, enabled: 'false'},
      {...request, policy_id: null}
    ].map((value) => JSON.stringify(value))
  ]) {
    assert.throws(() => parseAssignmentDraft(value));
  }
});
test('switch errors identify syntax or the unsafe field while confirming that JSON is retained', () => {
  assert.throws(() => parseAssignmentDraft('{'), /Assignment:.*\nYour JSON has been kept\./);
  for (const [field, draft] of [
    ['source', {...request, source: null}],
    ['source.cf_agent_id', {...request, source: {type: 'agent', cf_agent_id: 7}}],
    ['enabled', {...request, enabled: 'false'}],
    ['policy_id', {...request, policy_id: null}]
  ]) {
    assert.throws(
      () => parseAssignmentDraft(JSON.stringify(draft)),
      (error) => {
        assert.match(error.message, /Your JSON has been kept\./);
        assert.ok(error.message.includes(`${field}:`));
        return true;
      }
    );
  }
});
test('definition edits retain opaque extension data and omit readonly/identity metadata', () => {
  const definition = {
    schema_version: '1',
    name: 'PII',
    description: 'Protected',
    effect: 'deny',
    extensions: {opaque: {enabled: false, list: [null, 1, 'secret category']}}
  };
  assert.deepEqual(policyWrite({...definition, id, workspace_id: 'workspace', readonly: true, created_by: 'owner'}), definition);
});
test('onboarding group input is bounded and unique', () => {
  assert.equal(OnboardingGroupsSchema.safeParse([{name: 'Empty', members: []}]).success, true);
  for (const value of [
    null,
    [{name: 'A'}, {name: 'A'}],
    [{name: 'A', members: ['a', 'a']}],
    [{name: 'A', id}],
    Array.from({length: 129}, (_, i) => ({name: String(i)}))
  ])
    assert.equal(OnboardingGroupsSchema.safeParse(value).success, false);
});
test('group edits and onboarding keep runtime agent IDs as members', () => {
  const group = {name: 'Runtime agents', members: ['caller', 'callee']};
  assert.deepEqual(GroupWriteSchema.parse(group), group);
  assert.deepEqual(OnboardingGroupsSchema.parse([group]), [group]);
  for (const member of [{cf_agent_id: cfAgentId}, {agent_id: 'caller'}]) {
    assert.equal(GroupWriteSchema.safeParse({...group, members: [member]}).success, false);
    assert.equal(OnboardingGroupsSchema.safeParse([{...group, members: [member]}]).success, false);
  }
});
test('option pagination includes the final page and rejects incomplete or changing collections', async () => {
  const calls = [];
  const rows = await collectPages(async (offset) => {
    calls.push(offset);
    return {total: 128, items: Array.from({length: offset === 0 ? 100 : 28}, (_, i) => ({id: String(offset + i)}))};
  });
  assert.deepEqual(calls, [0, 100]);
  assert.equal(rows.at(-1).id, '127');
  await assert.rejects(
    collectPages(async () => ({total: 1, items: []})),
    /Incomplete/
  );
  await assert.rejects(
    collectPages(async (offset) => ({total: offset ? 3 : 2, items: [{id: String(offset)}]})),
    /changed/
  );
  await assert.rejects(
    collectPages(async () => ({total: 2, items: [{id: 'same'}]})),
    /changed/
  );
});

test('required form feedback uses human field names instead of schema paths', () => {
  const errors = policyFieldErrors(
    [
      {path: ['name'], message: 'invalid text'},
      {path: ['policy_id'], message: 'Invalid uuid'},
      {path: ['source', 'group_id'], message: 'Invalid uuid'}
    ],
    {name: '', policy_id: '', source: {type: 'group', group_id: ''}}
  );
  assert.equal(errors.name, 'Name is required');
  assert.equal(errors.policy_id, 'Policy is required');
  assert.equal(errors.source, 'Source is required');
});

test('invalid agent reference feedback names the CF agent UUID for each endpoint', () => {
  const body = {...request, source: {type: 'agent', cf_agent_id: 'caller'}, destination: {type: 'agent', cf_agent_id: 'callee'}};
  const errors = policyFieldErrors(
    [
      {path: ['source', 'cf_agent_id'], message: 'Invalid uuid'},
      {path: ['destination', 'cf_agent_id'], message: 'Invalid uuid'}
    ],
    body
  );
  assert.equal(errors.source, 'Select a valid CF agent UUID for the source');
  assert.equal(errors.destination, 'Select a valid CF agent UUID for the destination');
});

test('correcting a field clears only its diagnostic, including endpoint selections', () => {
  const remaining = clearPolicyFieldError({name: 'Name is required', source: 'Source is required', policy_id: 'Policy is required'}, 'name');
  assert.deepEqual(remaining, {source: 'Source is required', policy_id: 'Policy is required'});
  assert.deepEqual(clearPolicyFieldError(remaining, 'source.type'), {policy_id: 'Policy is required'});
});
