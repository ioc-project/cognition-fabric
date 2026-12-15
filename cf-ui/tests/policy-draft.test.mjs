// Copyright 2026 Cisco Systems, Inc. and its affiliates
//
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import test from 'node:test';
import ts from 'typescript';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';

function sourceModule(relative, dependencies = {}) {
  const url = new URL(relative, import.meta.url);
  const compiled = ts.transpileModule(readFileSync(url, 'utf8'), {
    compilerOptions: {module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX}
  }).outputText;
  const module = {exports: {}};
  const require = createRequire(url);
  new Function('require', 'module', 'exports', compiled)(
    (name) => (Object.hasOwn(dependencies, name) ? dependencies[name] : require(name)),
    module,
    module.exports
  );
  return module.exports;
}
const {
  assignmentWrite,
  assignmentWithParent,
  oppositeEffect,
  selectorContained,
  isExceptionDecisionError,
  PolicyWriteSchema,
  parseAssignment,
  parseAssignmentDraft,
  validateAssignment,
  policyWrite,
  GroupWriteSchema,
  OnboardingGroupsSchema,
  policyFieldErrors,
  clearPolicyFieldError,
  parentChangeFieldErrors,
  assignmentParentErrors,
  policyAssignmentOptions
} = sourceModule('../src/components/policies/policy-draft.ts');
const {collectPages} = sourceModule('../src/lib/policy-pagination.ts');

test('PolicyDialog uses its single existing error surface and optional Retry control', () => {
  const buttons = [];
  const dependencies = Object.fromEntries(
    ['confirm-dialog', 'inline-id', 'label', 'badge', 'select', 'dropdown-menu', 'meta-card'].map((name) => [`@/components/ui/${name}`, {}])
  );
  dependencies['@/components/ui/modal'] = {Modal: ({children, footer}) => React.createElement('section', null, children, footer)};
  dependencies['@/components/ui/button'] = {
    Button: ({children, type, disabled, onClick}) => {
      buttons.push({children, onClick});
      return React.createElement('button', {type, disabled, onClick}, children);
    }
  };
  dependencies['@/lib/utils'] = {parseError: (error) => (error instanceof Error ? error.message : String(error))};
  const {PolicyDialog} = sourceModule('../src/components/policies/policy-dialog.tsx', dependencies);
  const render = (error, retry, fieldErrors = {}) =>
    renderToStaticMarkup(
      React.createElement(PolicyDialog, {
        title: 'Assignment',
        error,
        retry,
        fieldErrors,
        busy: false,
        onSave() {},
        onClose() {},
        children: React.createElement('div', null, 'Draft fields')
      })
    );
  const stale = render(new Error("The parent's decision changed. Close and reopen this editor to load the current decision. Your draft is kept."));
  assert.equal((stale.match(/role="alert"/g) ?? []).length, 1);
  assert.ok(stale.includes('Close and reopen this editor'));
  assert.ok(!stale.includes('>Retry</button>'));
  let retries = 0;
  const failed = render(new Error('Could not refresh policy configuration. Your draft is kept.'), () => retries++);
  assert.equal((failed.match(/role="alert"/g) ?? []).length, 1);
  assert.ok(failed.includes('Your draft is kept.'));
  assert.equal((failed.match(/>Retry<\/button>/g) ?? []).length, 1);
  buttons.find((button) => button.children === 'Retry').onClick();
  assert.equal(retries, 1);
  const unchanged = render(null, undefined, {effect: 'Select a decision'});
  assert.ok(unchanged.includes('Please review the highlighted fields.'));
  assert.ok(!unchanged.includes('>Retry</button>'));
});
const id = '11111111-1111-4111-8111-111111111111';
const groupId = '22222222-2222-4222-8222-222222222222';
const parentId = '33333333-3333-4333-8333-333333333333';
const cfAgentId = '44444444-4444-4444-8444-444444444444';
const request = {
  ...assignmentWrite(),
  policy_id: id,
  effect: 'allow',
  coverage: 'response',
  enabled: false,
  source: {type: 'group', group_id: groupId},
  destination: {type: 'agent', cf_agent_id: cfAgentId},
  exception_to_assignment_id: parentId
};

test('root decisions are explicit and child effect intent survives every draft projection', () => {
  const root = {...request, exception_to_assignment_id: null};
  for (const effect of [undefined, null, '', 'block']) assert.throws(() => validateAssignment({...root, effect}));
  for (const effect of [undefined, null, 'allow', 'deny']) {
    const body = {...request};
    if (effect === undefined) delete body.effect;
    else body.effect = effect;
    assert.deepEqual(parseAssignment(JSON.stringify(parseAssignmentDraft(JSON.stringify(body)))), body);
  }
  const stale = assignmentWrite({...request, effect: 'allow'});
  assert.equal(parseAssignment(JSON.stringify(parseAssignmentDraft(JSON.stringify(stale)))).effect, 'allow');
  const parent = {...request, id: parentId, effect: 'allow', exception_to_assignment_id: null};
  assert.equal(oppositeEffect(parent.effect), 'deny');
  assert.equal(stale.effect, 'allow'); // A refreshed parent never rewrites an existing draft.
  assert.equal(assignmentWithParent(stale, parent).effect, 'deny'); // Explicit reparenting does.
  assert.equal(assignmentWithParent(stale).effect, undefined);
  assert.throws(() => validateAssignment(assignmentWithParent(stale)));
  assert.equal(
    isExceptionDecisionError({
      status: 422,
      body: {detail: {code: 'invalid_policy_scope', message: 'An exception must have the opposite effect of its parent'}}
    }),
    true
  );
  assert.equal(isExceptionDecisionError({status: 422, body: {detail: {code: 'invalid_policy_scope', message: 'Different scope error'}}}), false);
});

test('content descriptions validate without normalization, effect belongs only to assignments', () => {
  const body = {name: 'Credentials', description: ' \n Passwords.\t\u00a0', extensions: {effect: 'opaque'}};
  assert.deepEqual(PolicyWriteSchema.parse(body), body);
  for (const description of [undefined, null, '', ' \t\r\n', '\u0085\u00a0\u2003\u3000', '\u001c\u001f'])
    assert.equal(PolicyWriteSchema.safeParse({...body, description}).success, false);
  assert.equal(PolicyWriteSchema.parse({...body, description: '\ufeff'}).description, '\ufeff');
  for (const effect of [null, 'allow', 'deny']) assert.equal(PolicyWriteSchema.safeParse({...body, effect}).success, false);
  assert.deepEqual(GroupWriteSchema.parse({name: 'Empty', description: ''}), {name: 'Empty', description: ''});
  const blank = {...body, description: '   '};
  const result = PolicyWriteSchema.safeParse(blank);
  assert.equal(result.success, false);
  assert.equal(
    policyFieldErrors(result.error.issues, blank, {description: 'Content to detect'}).description,
    'Content to detect must contain a non-whitespace character'
  );
});

test('decision recovery rejects failed refreshes and publishes accepted configuration counts', async () => {
  let offline = true;
  const counts = [];
  const expected = {groups: [{id: groupId}], assignments: [{id: id, effect: 'deny'}]};
  const {refreshMASPolicies} = sourceModule('../src/hooks/usePolicies.ts', {
    swr: {mutate: async (...args) => counts.push(args)},
    '@/api/endpoints/policy': {
      policyApi: {
        allGroups: async () => expected.groups,
        allAssignments: async () => {
          if (offline) throw new Error('offline');
          return expected.assignments;
        }
      }
    },
    '@/lib/swr-config': {swrKeys: {masPolicyAssignmentCount: (workspace, mas) => `${workspace}/${mas}/count`}}
  });
  let cached = {groups: [], assignments: []};
  const mutate = async (promise, options) => {
    assert.ok(promise instanceof Promise); // Never the error-swallowing no-argument path.
    assert.equal(options.revalidate, false);
    assert.equal(options.throwOnError, true);
    cached = options.populateCache(await promise, cached);
    return cached;
  };
  await assert.rejects(refreshMASPolicies('ws', 'mas', mutate), /offline/);
  assert.deepEqual(cached, {groups: [], assignments: []});
  assert.deepEqual(counts, []);
  offline = false;
  assert.deepEqual(await refreshMASPolicies('ws', 'mas', mutate), expected);
  assert.deepEqual(cached, expected);
  assert.deepEqual(counts, [['ws/mas/count', 1, {revalidate: false}]]);
});

test('superseded SWR refreshes cannot publish old counts or signal success', async () => {
  const resolvers = [],
    counts = [];
  const {refreshMASPolicies} = sourceModule('../src/hooks/usePolicies.ts', {
    swr: {mutate: async (...args) => counts.push(args)},
    '@/api/endpoints/policy': {policyApi: {allGroups: async () => [], allAssignments: () => new Promise((resolve) => resolvers.push(resolve))}},
    '@/lib/swr-config': {swrKeys: {masPolicyAssignmentCount: () => 'count'}}
  });
  let generation = 0,
    cached;
  const mutate = async (promise, options) => {
    const attempt = ++generation,
      data = await promise;
    // Installed SWR returns discarded data but skips populateCache.
    if (generation !== attempt) return data;
    cached = options.populateCache(data, cached);
    return cached;
  };
  const old = refreshMASPolicies('ws', 'mas', mutate);
  const latest = refreshMASPolicies('ws', 'mas', mutate);
  const current = [{id}, {id: parentId}];
  resolvers[1](current);
  await latest;
  resolvers[0]([{id}]);
  await assert.rejects(old, /superseded/);
  assert.deepEqual(cached.assignments, current);
  assert.deepEqual(counts, [['count', 2, {revalidate: false}]]);
});

test('endpoint containment maps group runtime IDs to CF UUIDs and preserves wildcard tags', () => {
  const agent = {type: 'agent', cf_agent_id: cfAgentId};
  const group = {type: 'group', group_id: groupId};
  const inventory = {agents: [{agent_id: 'runtime-a', cf_agent_id: cfAgentId}]};
  for (const members of [[], ['runtime-a']]) {
    const groups = [{id: groupId, members}];
    assert.equal(selectorContained(agent, group, inventory, groups), true);
    assert.equal(selectorContained(group, {type: 'any'}, inventory, groups), false);
    assert.equal(selectorContained({type: 'any'}, group, inventory, groups), true);
  }
  assert.equal(selectorContained(agent, group, inventory, [{id: groupId, members: ['missing']}]), false);
  assert.equal(selectorContained({type: 'mcp_server', mcp_server_id: id}, {type: 'mcp_server', mcp_server_id: id}, inventory, []), true);
  assert.equal(selectorContained({type: 'mcp_server', mcp_server_id: id}, {type: 'mcp_server', mcp_server_id: groupId}, inventory, []), false);
});

test('selecting a parent aligns narrow coverage without losing the draft; detachment is explicit', () => {
  for (const coverage of ['request', 'response']) {
    const parent = {...request, id: parentId, coverage, protocol: 'a2a', exception_to_assignment_id: null};
    const draft = {...request, coverage: 'any', exception_to_assignment_id: null, future: {keep: true}};
    const before = structuredClone(draft);
    const child = assignmentWithParent(draft, parent);
    assert.equal(child.exception_to_assignment_id, parentId);
    assert.equal(child.coverage, coverage);
    assert.deepEqual(child.source, draft.source);
    assert.deepEqual(child.future, draft.future);
    assert.deepEqual(assignmentParentErrors(child, [parent]), {});
    assert.deepEqual(draft, before);
    assert.equal(child.effect, oppositeEffect(parent.effect));
    const {effect: _effect, ...detached} = child;
    assert.deepEqual(assignmentWithParent(child), {...detached, exception_to_assignment_id: null});
  }
  const broad = {...request, id: parentId, coverage: 'any', exception_to_assignment_id: null};
  assert.equal(assignmentWithParent(request, broad).coverage, 'response');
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
    {id, name: 'Same policy', readonly: false},
    {id: groupId, name: 'Same policy', readonly: false},
    {id: parentId, name: 'Other policy', readonly: true}
  ];
  const before = structuredClone(policies);
  const options = policyAssignmentOptions(policies);
  assert.ok(options[0].label.endsWith(`Policy ${id}`));
  assert.ok(options[1].label.endsWith(`Policy ${groupId}`));
  assert.equal(options[2].label, 'Other policy · Read Only');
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
  const minimal = {
    effect: 'deny',
    policy_id: request.policy_id,
    protocol: request.protocol,
    source: request.source,
    destination: request.destination
  };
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

test('changing or clearing a parent keeps unrelated validation errors and refreshes scope feedback', () => {
  const previous = {
    policy_id: 'Select a policy',
    enabled: 'Check enabled',
    exception_to_assignment_id: 'Select a root',
    effect: 'Select Allow or Deny',
    protocol: 'Protocol must match',
    coverage: 'Coverage must fit',
    source: 'Old source containment error',
    destination: 'Old destination containment error'
  };
  const before = structuredClone(previous);
  const endpointErrors = {source: 'Select endpoints contained in the parent assignment'};
  assert.deepEqual(parentChangeFieldErrors(previous, endpointErrors), {
    policy_id: previous.policy_id,
    enabled: previous.enabled,
    ...endpointErrors
  });
  assert.deepEqual(parentChangeFieldErrors(previous, {}), {policy_id: previous.policy_id, enabled: previous.enabled});
  assert.deepEqual(previous, before);
  assert.deepEqual(endpointErrors, {source: 'Select endpoints contained in the parent assignment'});
});
