// Copyright 2026 Cisco Systems, Inc. and its affiliates
//
// SPDX-License-Identifier: Apache-2.0

'use client';

import {RefreshErrorNotice} from '@/components/ui/refresh-error-notice';

import {useRef, useState} from 'react';
import {toast} from 'sonner';
import {CollapsibleJsonField} from '@/components/mas/collapsible-json-field';
import {CornerDownRight, Edit, Eye, Plus, ShieldCheck, Trash2, Users} from 'lucide-react';
import {ResourceTable} from '@/components/ui/resource-table';
import {TruncatedText} from '@/components/ui/truncated-text';
import {InfoPanel, InfoRow} from '@/components/ui/info-panel';
import {Switch} from '@/components/ui/switch';
import ConditionalSWRRenderer from '@/components/ui/conditional-swr-renderer';
import {dtPanelHeader, dtSectionHeader} from '@/lib/detail-typography';
import {formatTimestamp} from '@/lib/utils';
import type {MultiAgenticSystem} from '@/api/endpoints/mas';
import {
  policyApi,
  type Policy,
  type AgentPolicyGroup,
  type PolicyAssignment,
  type AssignmentWrite,
  type GroupWrite,
  type Selector
} from '@/api/endpoints/policy';
import {useMASPolicies, usePolicyOptions, refreshMASPolicies} from '@/hooks/usePolicies';
import {Button} from '@/components/ui/button';
import {Input} from '@/components/ui/input';
import {Textarea} from '@/components/ui/textarea';
import {MultiSelect} from '@/components/ui/multi-select';
import {Badge} from '@/components/ui/badge';
import {JsonEditor} from '@/components/ui/json-editor';
import {MASInputMode} from '@/components/mas/mas-json-editor';
import {
  PolicyDialog,
  PolicyField,
  DeletePolicyResource,
  ResourceId,
  PolicySelect,
  PolicyRowActions,
  PolicyEffect,
  PolicyMetadata
} from './policy-dialog';
import {
  assignmentWrite,
  assignmentWithParent,
  oppositeEffect,
  selectorContained,
  isExceptionDecisionError,
  parseAssignment,
  parseAssignmentDraft,
  AssignmentWriteSchema,
  GroupWriteSchema,
  policyFieldErrors,
  clearPolicyFieldError,
  parentChangeFieldErrors,
  assignmentParentErrors,
  policyAssignmentOptions,
  coverageLabels,
  type AssignmentDraft,
  type AssignmentSelectorDraft
} from './policy-draft';

const decisionChangedMessage = "The parent's decision changed. Close and reopen this editor to load the current decision. Your draft is kept.";
type Inventory = Pick<MultiAgenticSystem, 'agents' | 'mcp_servers'>;

function agentLabel(agent: NonNullable<Inventory['agents']>[number]) {
  return agent.name && agent.name !== agent.agent_id ? `${agent.name} (${agent.agent_id})` : agent.agent_id;
}

function EndpointEditor({
  label,
  value,
  onChange,
  protocol,
  destination,
  inventory,
  groups,
  parentSelector
}: {
  label: string;
  value: AssignmentSelectorDraft;
  onChange: (value: AssignmentSelectorDraft) => void;
  protocol?: string;
  destination?: boolean;
  inventory: Inventory;
  groups: AgentPolicyGroup[];
  parentSelector?: AssignmentSelectorDraft;
}) {
  const kinds = destination && protocol === 'mcp' ? ['any', 'mcp_server'] : ['any', 'agent', 'group'];
  const labels: Record<string, string> = {
    any: destination && protocol === 'mcp' ? 'Any MCP server' : 'Any agent',
    agent: 'Agent',
    group: 'Agent group',
    mcp_server: 'MCP server'
  };
  const candidates =
    value.type === 'group'
      ? groups.map((group) => ({value: group.id, label: group.name}))
      : value.type === 'mcp_server'
        ? (inventory.mcp_servers ?? []).map((server) => ({value: server.id, label: server.name}))
        : (inventory.agents ?? []).map((agent) => ({value: agent.cf_agent_id, label: agentLabel(agent)}));
  const legal = (candidate: AssignmentSelectorDraft) => !parentSelector || selectorContained(parentSelector, candidate, inventory, groups);
  const options = candidates.filter((option) =>
    legal(
      value.type === 'group'
        ? {type: 'group', group_id: option.value}
        : value.type === 'mcp_server'
          ? {type: 'mcp_server', mcp_server_id: option.value}
          : {type: 'agent', cf_agent_id: option.value}
    )
  );
  const legalKinds = kinds.filter((kind) =>
    kind === 'any'
      ? legal({type: 'any'})
      : kind === 'agent'
        ? (inventory.agents ?? []).some((agent) => legal({type: 'agent', cf_agent_id: agent.cf_agent_id}))
        : kind === 'group'
          ? groups.some((group) => legal({type: 'group', group_id: group.id}))
          : (inventory.mcp_servers ?? []).some((server) => legal({type: 'mcp_server', mcp_server_id: server.id}))
  );
  const selected =
    value.type === 'agent' ? value.cf_agent_id : value.type === 'group' ? value.group_id : value.type === 'mcp_server' ? value.mcp_server_id : '';
  const hasSelection = Boolean(value.type && ['agent', 'group', 'mcp_server'].includes(value.type));
  const choose = (type: string, id = ''): Selector =>
    type === 'agent'
      ? {type: 'agent', cf_agent_id: id}
      : type === 'group'
        ? {type: 'group', group_id: id}
        : type === 'mcp_server'
          ? {type: 'mcp_server', mcp_server_id: id}
          : {type: 'any'};
  return (
    <div className="space-y-4">
      <PolicySelect
        label={label}
        required
        name={hasSelection ? `${label.toLowerCase()}.type` : label.toLowerCase()}
        value={value.type ?? ''}
        onChange={(type) => onChange(choose(type))}
        options={legalKinds.map((kind) => ({value: kind, label: labels[kind]}))}
      />
      {hasSelection && (
        <PolicySelect
          required
          name={label.toLowerCase()}
          label={`${label} selection`}
          value={selected ?? ''}
          onChange={(id) => onChange({...value, ...choose(value.type ?? '', id)})}
          options={options}
        />
      )}
    </div>
  );
}

function AssignmentEditor({
  workspaceId,
  mas,
  policies,
  groups,
  assignments,
  row,
  parent,
  onClose,
  onSaved,
  onRefresh
}: {
  workspaceId: string;
  mas: MultiAgenticSystem;
  policies: Policy[];
  groups: AgentPolicyGroup[];
  assignments: PolicyAssignment[];
  row?: PolicyAssignment;
  parent?: PolicyAssignment;
  onClose: () => void;
  onSaved: () => void;
  onRefresh: () => Promise<unknown>;
}) {
  const [body, setBody] = useState<AssignmentDraft>(() =>
    parent
      ? {...assignmentWrite(parent), policy_id: '', exception_to_assignment_id: parent.id, effect: oppositeEffect(parent.effect), enabled: true}
      : assignmentWrite(row)
  );
  const [mode, setMode] = useState<'form' | 'json'>('form');
  const [json, setJson] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [refreshFailed, setRefreshFailed] = useState(false);
  const refreshInFlight = useRef<Promise<void> | null>(null);
  const selectedParent = assignments.find((candidate) => candidate.id === body.exception_to_assignment_id);
  const expectedEffect = selectedParent ? oppositeEffect(selectedParent.effect) : undefined;
  const decisionHelp = body.exception_to_assignment_id
    ? `Exception to ${policies.find((policy) => policy.id === selectedParent?.policy_id)?.name ?? 'unavailable parent'}. ${body.effect != null && expectedEffect && body.effect !== expectedEffect ? `The retained decision differs from the parent's current opposite (${expectedEffect === 'allow' ? 'Allow' : 'Deny'}). Re-read before saving.` : 'The decision is always the opposite of the parent.'}`
    : undefined;
  const refreshDecision = () => {
    if (refreshInFlight.current) return refreshInFlight.current;
    const attempt = (async () => {
      try {
        await onRefresh();
        setRefreshFailed(false);
        setError(new Error(decisionChangedMessage));
      } catch {
        setRefreshFailed(true);
        setError(
          new Error(
            "The parent's decision changed. Could not refresh policy configuration. Retry, then close and reopen this editor to load the current decision. Your draft is kept."
          )
        );
      }
    })();
    refreshInFlight.current = attempt;
    void attempt.finally(() => {
      refreshInFlight.current = null;
    });
    return attempt;
  };
  const roots = assignments.filter(
    (candidate) =>
      !candidate.exception_to_assignment_id &&
      candidate.id !== row?.id &&
      (candidate.protocol === body.protocol || candidate.id === body.exception_to_assignment_id)
  );
  const parentOptions = roots.map((root) => ({value: root.id, label: assignmentSummary(root, policies, mas, groups)}));
  const parentLabelCounts = new Map<string, number>();
  for (const {label} of parentOptions) parentLabelCounts.set(label, (parentLabelCounts.get(label) ?? 0) + 1);
  for (const option of parentOptions) {
    if ((parentLabelCounts.get(option.label) ?? 0) > 1) {
      option.label += ` · Assignment ${option.value}`;
    }
  }
  const switchMode = (next: 'form' | 'json') => {
    if (next === mode) return;
    setRefreshFailed(false);
    try {
      if (next === 'json') setJson(JSON.stringify(body, null, 2));
      else setBody(parseAssignmentDraft(json));
      setMode(next);
      setFieldErrors({});
      setError(null);
    } catch (cause) {
      setError(cause);
    }
  };
  const save = async () => {
    if (busy) return;
    setError(null);
    setRefreshFailed(false);
    setFieldErrors({});
    let request: AssignmentWrite;
    try {
      if (mode === 'json') request = parseAssignment(json);
      else {
        const valid = AssignmentWriteSchema.safeParse(body);
        if (!valid.success) {
          setFieldErrors(policyFieldErrors(valid.error.issues, body));
          const jsonIssues = valid.error.issues.filter((issue) => issue.path.length === 0 || issue.code === 'unrecognized_keys');
          if (jsonIssues.length)
            setError(
              new Error(
                `Review these fields in JSON: ${jsonIssues.map((issue) => `${issue.path.join('.') || 'Assignment'}: ${issue.message}`).join('\n')}`
              )
            );
          return;
        }
        request = valid.data;
      }
    } catch (cause) {
      setError(cause);
      return;
    }
    const parentErrors = assignmentParentErrors(request, assignments, row?.id);
    if (Object.keys(parentErrors).length) {
      setFieldErrors(parentErrors);
      if (mode === 'json') setError(new Error(Object.values(parentErrors).join('\n')));
      return;
    }
    setBusy(true);
    try {
      if (row) await policyApi.updateAssignment(workspaceId, mas.id, row.id, request);
      else await policyApi.createAssignment(workspaceId, mas.id, request);
      const policyName = policies.find((policy) => policy.id === request.policy_id)?.name;
      toast.success(
        `${request.exception_to_assignment_id ? 'Policy exception' : 'Policy assignment'}${policyName ? ` for "${policyName}"` : ''} ${row ? 'updated' : 'created'} successfully`
      );
      onSaved();
    } catch (cause) {
      if (isExceptionDecisionError(cause)) {
        setError(new Error(decisionChangedMessage));
        await refreshDecision();
      } else setError(cause);
    } finally {
      setBusy(false);
    }
  };
  const referenceSets = [
    {label: 'Policies', idLabel: 'Policy ID', items: policies.map((policy) => ({name: policy.name, id: policy.id}))},
    {label: 'Agent groups', idLabel: 'Group ID', items: groups.map((group) => ({name: group.name, id: group.id}))},
    {
      label: 'Agents',
      idLabel: 'CF agent UUID',
      items: (mas.agents ?? []).map((agent) => ({
        name: `${agent.name || 'Unnamed agent'} · Runtime agent ID: ${agent.agent_id}`,
        id: agent.cf_agent_id
      }))
    },
    {label: 'MCP servers', idLabel: 'MCP server ID', items: (mas.mcp_servers ?? []).map((server) => ({name: server.name, id: server.id}))},
    {
      label: 'Root assignments',
      idLabel: 'Assignment ID',
      items: assignments
        .filter((assignment) => !assignment.exception_to_assignment_id && assignment.id !== row?.id)
        .map((assignment) => ({
          name: assignmentSummary(assignment, policies, mas, groups),
          id: assignment.id
        }))
    }
  ];
  return (
    <PolicyDialog
      title={row ? 'Edit Policy Assignment' : parent ? 'Add Policy Exception' : 'Assign Policy'}
      wide
      submitLabel={row ? 'Save Changes' : parent ? 'Add Exception' : 'Assign Policy'}
      busy={busy}
      error={error}
      retry={refreshFailed && !busy ? () => void refreshDecision() : undefined}
      fieldErrors={fieldErrors}
      onFieldChange={(name) => setFieldErrors((previous) => clearPolicyFieldError(previous, name))}
      onSave={() => void save()}
      onClose={onClose}
      description="Changes apply to subsequent evaluations. Set the decision per assignment; exceptions have the opposite decision and must fit their parent’s scope."
    >
      <MASInputMode mode={mode} onChange={switchMode} disabled={busy} label="Edit assignment as JSON" />
      {mode === 'json' ? (
        <div className="space-y-3">
          <p className="text-sm text-muted-foreground">
            Paste one assignment request body. This page supplies the MAS and assignment URL. Updates replace editable fields; omitted
            coverage/enabled reset to defaults, and an omitted or null parent makes a root. You can switch editors with an unfinished draft; complete
            the required fields before saving. Roots require effect (allow or deny). For exceptions, effect may be omitted, null or the opposite of
            the parent. Omitted/null effect derives on Save and skips the stale-decision check. Agent selectors use the CF agent UUID in cf_agent_id;
            runtime agent IDs remain group member references.
          </p>
          <JsonEditor id="assignment-json" label="Policy assignment JSON" disabled={busy} value={json} onChange={setJson} initialHeight={350} />
          <details className="text-sm">
            <summary className="cursor-pointer">Look up and copy reference IDs</summary>
            {referenceSets.map((set) => (
              <div key={set.label} className="my-3 space-y-2">
                <h4 className="font-medium">{set.label}</h4>
                {set.items.map((item) => (
                  <div key={item.id} className="flex flex-wrap gap-2">
                    <span>{item.name}</span>
                    <ResourceId id={item.id} label={set.idLabel} />
                  </div>
                ))}
              </div>
            ))}
          </details>
        </div>
      ) : (
        <>
          <PolicySelect
            label="Policy"
            name="policy_id"
            required
            value={body.policy_id ?? ''}
            onChange={(policy_id) => setBody({...body, policy_id})}
            options={policyAssignmentOptions(policies)}
            wrapOptions
          />
          <PolicySelect
            label="Decision"
            name="effect"
            required={!body.exception_to_assignment_id}
            value={
              typeof body.effect === 'string'
                ? body.effect
                : body.effect == null && body.exception_to_assignment_id
                  ? (expectedEffect ?? '')
                  : (JSON.stringify(body.effect) ?? '')
            }
            disabled={Boolean(body.exception_to_assignment_id)}
            helpText={decisionHelp}
            onChange={(effect) => setBody({...body, effect})}
            options={[
              {value: 'allow', label: 'Allow'},
              {value: 'deny', label: 'Deny'}
            ]}
          />
          <PolicySelect
            label="Protocol"
            required
            disabled={Boolean(body.exception_to_assignment_id)}
            helpText={
              body.exception_to_assignment_id ? 'Protocol matches the parent assignment. Clear the parent assignment to change it.' : undefined
            }
            value={body.protocol ?? ''}
            onChange={(protocol) => setBody({...body, protocol: protocol as 'a2a' | 'mcp', destination: {type: 'any'}})}
            options={[
              {value: 'a2a', label: 'Agent to agent (A2A)'},
              {value: 'mcp', label: 'Agent to MCP'}
            ]}
          />
          <div className="grid gap-4 sm:grid-cols-2">
            <EndpointEditor
              label="Source"
              value={body.source ?? {}}
              onChange={(source) => setBody({...body, source})}
              protocol={body.protocol}
              inventory={mas}
              groups={groups}
              parentSelector={selectedParent?.source}
            />
            <EndpointEditor
              label="Destination"
              value={body.destination ?? {}}
              onChange={(destination) => setBody({...body, destination})}
              protocol={body.protocol}
              destination
              inventory={mas}
              groups={groups}
              parentSelector={selectedParent?.destination}
            />
          </div>
          <PolicySelect
            label="Coverage"
            value={body.coverage ?? 'any'}
            onChange={(coverage) => setBody({...body, coverage: coverage as AssignmentWrite['coverage']})}
            options={Object.entries(coverageLabels)
              .filter(([value]) => !selectedParent || selectedParent.coverage === 'any' || value === selectedParent.coverage)
              .map(([value, label]) => ({value, label}))}
          />
          <PolicySelect
            label="Parent assignment (optional)"
            name="exception_to_assignment_id"
            value={body.exception_to_assignment_id ?? ''}
            onChange={(id) => {
              const nextParent = roots.find((candidate) => candidate.id === id);
              const next = assignmentWithParent(body, nextParent);
              setBody(next);
              const errors: Record<string, string> = {};
              if (nextParent)
                for (const endpoint of ['source', 'destination'] as const) {
                  if (!selectorContained(nextParent[endpoint], next[endpoint] ?? {}, mas, groups))
                    errors[endpoint] = 'Select endpoints contained in the parent assignment';
                }
              setFieldErrors((previous) => parentChangeFieldErrors(previous, errors));
            }}
            placeholder="No parent — independent assignment"
            emptyLabel="No parent — independent assignment"
            helpText="Select a parent assignment to make this assignment an exception to it. Leave empty for an independent assignment. Protocol and coverage must fit the parent; selecting a parent with Requests or Responses coverage sets the same coverage here. Each exception has one parent."
            options={parentOptions}
            wrapOptions
          />
          <PolicyField label="Enabled" inline>
            <Switch
              aria-label="Assignment enabled"
              checked={body.enabled ?? true}
              disabled={busy}
              onCheckedChange={(enabled) => setBody({...body, enabled})}
            />
          </PolicyField>
        </>
      )}
      <p className="text-sm text-muted-foreground">
        Assignments apply to agent-to-agent (A2A) and agent-to-MCP interactions only; LLM calls receive no policies. Any agent or Any MCP server is
        limited to the selected protocol and this MAS’s registered endpoints. Source and destination identify the initiating caller and callee.
        Responses cover the callee’s reply to that caller. When direction is unavailable, only All messages applies; Requests/Responses roots and
        exceptions, including denies, do not apply. Exceptions apply only with an enabled, matching parent.
      </p>
    </PolicyDialog>
  );
}

function GroupEditor({
  workspaceId,
  mas,
  row,
  onSaved,
  onClose
}: {
  workspaceId: string;
  mas: MultiAgenticSystem;
  row?: AgentPolicyGroup;
  onSaved: () => void;
  onClose: () => void;
}) {
  const [body, setBody] = useState<GroupWrite>(() => ({name: row?.name ?? '', description: row?.description ?? '', members: row?.members ?? []}));
  const [error, setError] = useState<unknown>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const members = body.members ?? [];
  const agents = (mas.agents ?? []).map((agent) => ({
    value: agent.agent_id,
    label: agent.name && agent.name !== agent.agent_id ? `${agent.name} (${agent.agent_id})` : agent.agent_id
  }));
  const missing = members.filter((id) => !agents.some((agent) => agent.value === id)).map((id) => ({value: id, label: `Unavailable: ${id}`}));
  const options = [...agents, ...missing];
  const save = async () => {
    if (busy) return;
    setError(null);
    setFieldErrors({});
    const parsed = GroupWriteSchema.safeParse(body);
    if (!parsed.success) {
      setFieldErrors(policyFieldErrors(parsed.error.issues, body));
      return;
    }
    setBusy(true);
    try {
      if (row) await policyApi.updateGroup(workspaceId, mas.id, row.id, body);
      else await policyApi.createGroup(workspaceId, mas.id, body);
      toast.success(`Agent group "${body.name}" ${row ? 'updated' : 'created'} successfully`);
      onSaved();
    } catch (cause) {
      setError(cause);
    } finally {
      setBusy(false);
    }
  };
  return (
    <PolicyDialog
      title={row ? 'Edit Agent Group' : 'Create Agent Group'}
      submitLabel={row ? 'Save Changes' : 'Create Group'}
      description="Membership changes affect every referencing assignment on subsequent evaluations. An empty group matches no agents."
      busy={busy}
      error={error}
      fieldErrors={fieldErrors}
      onFieldChange={(name) => setFieldErrors((previous) => clearPolicyFieldError(previous, name))}
      onSave={() => void save()}
      onClose={onClose}
    >
      <PolicyField label="Name" required>
        <Input value={body.name} onChange={(event) => setBody({...body, name: event.target.value})} />
      </PolicyField>
      <PolicyField label="Description">
        <Textarea value={body.description} onChange={(event) => setBody({...body, description: event.target.value})} />
      </PolicyField>
      <PolicyField label={`Members (${members.length})`} name="members">
        <MultiSelect
          disabled={busy}
          value={members}
          options={options}
          onChange={(selected) => setBody({...body, members: selected})}
          placeholder="Select registered agents"
          selectionSummary={members.length > 1 ? `${members.length} agents selected` : undefined}
          searchPlaceholder="Search agents…"
        />
      </PolicyField>
    </PolicyDialog>
  );
}

function endpointName(selector: Selector, mas: Inventory, groups: AgentPolicyGroup[], mcpDestination = false) {
  if (selector.type === 'any') return mcpDestination ? 'Any MCP server' : 'Any agent';
  if (selector.type === 'group') return `Group: ${groups.find((group) => group.id === selector.group_id)?.name ?? 'Unavailable'}`;
  if (selector.type === 'mcp_server')
    return mas.mcp_servers?.find((server) => server.id === selector.mcp_server_id)?.name ?? 'Unavailable MCP server';
  const agent = mas.agents?.find((agent) => agent.cf_agent_id === selector.cf_agent_id);
  return agent ? agentLabel(agent) : selector.cf_agent_id;
}
function endpointId(selector: Selector) {
  return selector.type === 'agent'
    ? selector.cf_agent_id
    : selector.type === 'group'
      ? selector.group_id
      : selector.type === 'mcp_server'
        ? selector.mcp_server_id
        : undefined;
}

function assignmentSummary(row: PolicyAssignment, policies: Policy[], mas: Inventory, groups: AgentPolicyGroup[]) {
  const policy = policies.find((policy) => policy.id === row.policy_id)?.name ?? 'Unavailable policy';
  const source = endpointName(row.source, mas, groups);
  const destination = endpointName(row.destination, mas, groups, row.protocol === 'mcp');
  return `${policy} · ${source} → ${destination} · ${row.protocol.toUpperCase()} · ${coverageLabels[row.coverage]}${row.enabled ? '' : ' · Disabled'}`;
}

function AssignmentDetails({
  row,
  mas,
  policies,
  groups,
  onClose
}: {
  row: PolicyAssignment;
  mas: MultiAgenticSystem;
  policies: Policy[];
  groups: AgentPolicyGroup[];
  onClose: () => void;
}) {
  const policy = policies.find((policy) => policy.id === row.policy_id);
  return (
    <PolicyDialog
      title="Policy Assignment"
      description={policy?.name ?? 'Policy details unavailable'}
      readOnly
      wide
      busy={false}
      error={null}
      onSave={() => undefined}
      onClose={onClose}
    >
      <InfoPanel>
        <InfoRow label="Assignment ID">
          <ResourceId id={row.id} label="Assignment ID" />
        </InfoRow>
        <InfoRow label="Policy">
          <div className="space-y-1 min-w-0">
            <span className="text-sm">{policy?.name ?? 'Unavailable'}</span>
            <ResourceId id={row.policy_id} label="Policy ID" />
          </div>
        </InfoRow>
        <InfoRow label="Decision">
          <PolicyEffect effect={row.effect} />
        </InfoRow>
        {(['source', 'destination'] as const).map((key) => (
          <InfoRow key={key} label={key === 'source' ? 'Source' : 'Destination'}>
            <div className="space-y-1 min-w-0">
              <span className="text-sm">{endpointName(row[key], mas, groups, key === 'destination' && row.protocol === 'mcp')}</span>
              {endpointId(row[key]) && <ResourceId id={endpointId(row[key])!} label={row[key].type === 'agent' ? 'CF agent UUID' : `${key} ID`} />}
            </div>
          </InfoRow>
        ))}
        <InfoRow label="Protocol">
          <Badge variant="inactive">{row.protocol.toUpperCase()}</Badge>
        </InfoRow>
        <InfoRow label="Coverage">
          <span className="text-sm">{coverageLabels[row.coverage]}</span>
        </InfoRow>
        <InfoRow label="Enabled">
          <Badge variant={row.enabled ? 'info' : 'inactive'}>{row.enabled ? 'Enabled' : 'Disabled'}</Badge>
        </InfoRow>
        {row.exception_to_assignment_id && (
          <InfoRow label="Parent assignment">
            <ResourceId id={row.exception_to_assignment_id} label="Parent assignment ID" />
          </InfoRow>
        )}
      </InfoPanel>
      <PolicyMetadata row={row} />
      <CollapsibleJsonField label="Assignment JSON" value={JSON.stringify(row, null, 2)} isEditMode={false} defaultExpanded={false} copyable />
    </PolicyDialog>
  );
}
function GroupDetails({row, mas, onClose}: {row: AgentPolicyGroup; mas: MultiAgenticSystem; onClose: () => void}) {
  return (
    <PolicyDialog title={row.name} description="Agent group details" readOnly busy={false} error={null} onSave={() => undefined} onClose={onClose}>
      <InfoPanel>
        <InfoRow label="Group ID">
          <ResourceId id={row.id} label="Group ID" />
        </InfoRow>
        <InfoRow label="Description">
          <span className="text-sm whitespace-pre-wrap break-words min-w-0">{row.description || '—'}</span>
        </InfoRow>
        <InfoRow label={`Members (${(row.members ?? []).length})`}>
          <div className="space-y-3 min-w-0">
            {(row.members ?? []).length ? (
              (row.members ?? []).map((id) => (
                <div key={id} className="space-y-1">
                  <span className="text-sm">{mas.agents?.find((agent) => agent.agent_id === id)?.name || id}</span>
                  <ResourceId id={id} label="Runtime agent ID" />
                </div>
              ))
            ) : (
              <span className="text-sm text-muted-foreground">No agents — matches none</span>
            )}
          </div>
        </InfoRow>
      </InfoPanel>
      <PolicyMetadata row={row} />
      <CollapsibleJsonField label="Group JSON" value={JSON.stringify(row, null, 2)} isEditMode={false} defaultExpanded={false} copyable />
    </PolicyDialog>
  );
}

export function MASPolicies({
  workspaceId,
  mas,
  assignmentCountError
}: {
  workspaceId: string;
  mas: MultiAgenticSystem;
  assignmentCountError?: unknown;
}) {
  const config = useMASPolicies(workspaceId, mas.id);
  const catalogue = usePolicyOptions(workspaceId);
  const [editor, setEditor] = useState<
    {kind: 'group'; row?: AgentPolicyGroup} | {kind: 'assignment'; row?: PolicyAssignment; parent?: PolicyAssignment} | null
  >(null);
  const [viewing, setViewing] = useState<{kind: 'group'; row: AgentPolicyGroup} | {kind: 'assignment'; row: PolicyAssignment} | null>(null);
  const [deleting, setDeleting] = useState<{name: string; remove: () => Promise<void>} | null>(null);
  const changed = () => {
    setEditor(null);
    setDeleting(null);
    void config.mutate().catch(() => undefined);
  };
  const retry = () => {
    void config.mutate().catch(() => undefined);
    void catalogue.mutate().catch(() => undefined);
  };
  const groups = config.data?.groups ?? [];
  const assignments = config.data?.assignments ?? [];
  const policies = catalogue.data ?? [];
  const ready = Boolean(config.data && catalogue.data);
  const ordered = assignments
    .filter((row) => !row.exception_to_assignment_id)
    .flatMap((root) => [
      {row: root, exception: false},
      ...assignments.filter((row) => row.exception_to_assignment_id === root.id).map((row) => ({row, exception: true}))
    ]);
  return (
    <>
      <div className="space-y-6">
        {ready && Boolean(config.error || catalogue.error || assignmentCountError) && (
          <RefreshErrorNotice
            message="Could not refresh policy configuration. Showing the last loaded data; unsaved edits are preserved."
            onRetry={retry}
          />
        )}
        <ConditionalSWRRenderer
          data={ready ? config.data : undefined}
          error={ready ? undefined : config.error || catalogue.error}
          customIsLoading={!ready && !config.error && !catalogue.error}
          itemName="Policy configuration"
          errorListStateProps={{
            actions: (
              <Button type="button" variant="outline" onClick={retry}>
                Retry
              </Button>
            )
          }}
        >
          <div className="space-y-6">
            <section className="bg-card border border-border rounded shadow-sm overflow-hidden" aria-label="Policy assignments">
              <div className={dtPanelHeader}>
                <div className="flex items-center gap-0.5">
                  <ShieldCheck size={13} className="text-[hsl(var(--sidebar-icon-active))]" />
                  <span className={dtSectionHeader}>Policy Assignments</span>
                  {assignments.length > 0 && (
                    <Badge variant="accent" className="rounded px-1.5">
                      {assignments.length}
                    </Badge>
                  )}
                </div>
                <Button type="button" variant="sidebar" size="sm" className="gap-2" disabled={!ready} onClick={() => setEditor({kind: 'assignment'})}>
                  <Plus className="w-4 h-4" />
                  Assign Policy
                </Button>
              </div>
              <ResourceTable
                items={ordered}
                rowKey={({row}) => row.id}
                isSelected={({row}) => viewing?.kind === 'assignment' && viewing.row.id === row.id}
                onRowClick={({row}) => setViewing({kind: 'assignment', row})}
                emptyMessage="No policy assignments."
                headers={[
                  {content: 'Policy'},
                  {content: 'Decision'},
                  {content: 'Source'},
                  {content: 'Destination'},
                  {content: 'Protocol'},
                  {content: 'Coverage'},
                  {content: 'Enabled'},
                  {content: 'Actions', className: 'text-right'}
                ]}
                renderRow={({row, exception}) => {
                  const policy = policies.find((policy) => policy.id === row.policy_id);
                  const name = policy?.name ?? 'Unavailable policy';
                  return [
                    {
                      content: (
                        <span className={`flex items-center gap-2 font-medium ${exception ? 'pl-4' : ''}`}>
                          {exception && <CornerDownRight className="h-3 w-3 shrink-0 text-muted-foreground" aria-label="Exception" />}
                          {name}
                        </span>
                      )
                    },
                    {content: <PolicyEffect effect={row.effect} />},
                    {content: <TruncatedText text={endpointName(row.source, mas, groups)} maxLength={25} />},
                    {content: <TruncatedText text={endpointName(row.destination, mas, groups, row.protocol === 'mcp')} maxLength={25} />},
                    {content: <Badge variant="inactive">{row.protocol.toUpperCase()}</Badge>},
                    {content: coverageLabels[row.coverage]},
                    {content: <Badge variant={row.enabled ? 'info' : 'inactive'}>{row.enabled ? 'Enabled' : 'Disabled'}</Badge>},
                    {
                      content: (
                        <PolicyRowActions
                          label={name}
                          actions={[
                            {label: 'View Details', icon: Eye, onClick: () => setViewing({kind: 'assignment', row})},
                            {label: 'Edit', icon: Edit, onClick: () => setEditor({kind: 'assignment', row})},
                            ...(!exception
                              ? [{label: 'Add Exception', icon: Plus, onClick: () => setEditor({kind: 'assignment', parent: row})}]
                              : []),
                            {
                              label: 'Delete',
                              icon: Trash2,
                              destructive: true,
                              onClick: () =>
                                setDeleting({name: `${name} assignment`, remove: () => policyApi.deleteAssignment(workspaceId, mas.id, row.id)})
                            }
                          ]}
                        />
                      ),
                      className: 'text-right'
                    }
                  ];
                }}
              />
            </section>
            <section className="bg-card border border-border rounded shadow-sm overflow-hidden" aria-label="Agent policy groups">
              <div className={dtPanelHeader}>
                <div className="flex items-center gap-0.5">
                  <Users size={13} className="text-[hsl(var(--sidebar-icon-active))]" />
                  <span className={dtSectionHeader}>Agent Policy Groups</span>
                  {groups.length > 0 && (
                    <Badge variant="accent" className="rounded px-1.5">
                      {groups.length}
                    </Badge>
                  )}
                </div>
                <Button type="button" variant="sidebar" size="sm" className="gap-2" disabled={!ready} onClick={() => setEditor({kind: 'group'})}>
                  <Plus className="w-4 h-4" />
                  Create Group
                </Button>
              </div>
              <ResourceTable
                items={groups}
                rowKey={(row) => row.id}
                isSelected={(row) => viewing?.kind === 'group' && viewing.row.id === row.id}
                onRowClick={(row) => setViewing({kind: 'group', row})}
                emptyMessage="No agent policy groups."
                headers={[
                  {content: 'Name'},
                  {content: 'Description'},
                  {content: 'Members'},
                  {content: 'Last Updated'},
                  {content: 'Actions', className: 'text-right'}
                ]}
                renderRow={(row) => [
                  {content: row.name, className: 'font-medium'},
                  {
                    content: row.description ? <TruncatedText text={row.description} maxLength={50} className="text-muted-foreground" /> : '—',
                    className: 'text-muted-foreground'
                  },
                  {content: `${(row.members ?? []).length} ${(row.members ?? []).length === 1 ? 'agent' : 'agents'}`},
                  {content: formatTimestamp(row.updated_at)},
                  {
                    content: (
                      <PolicyRowActions
                        label={row.name}
                        actions={[
                          {label: 'View Details', icon: Eye, onClick: () => setViewing({kind: 'group', row})},
                          {label: 'Edit', icon: Edit, onClick: () => setEditor({kind: 'group', row})},
                          {
                            label: 'Delete',
                            icon: Trash2,
                            destructive: true,
                            onClick: () => setDeleting({name: row.name, remove: () => policyApi.deleteGroup(workspaceId, mas.id, row.id)})
                          }
                        ]}
                      />
                    ),
                    className: 'text-right'
                  }
                ]}
              />
            </section>
          </div>
        </ConditionalSWRRenderer>
      </div>
      {editor?.kind === 'assignment' && (
        <AssignmentEditor
          workspaceId={workspaceId}
          mas={mas}
          policies={policies}
          groups={groups}
          assignments={assignments}
          row={editor.row ? (assignments.find((row) => row.id === editor.row?.id) ?? editor.row) : undefined}
          parent={editor.parent}
          onRefresh={() => refreshMASPolicies(workspaceId, mas.id, config.mutate)}
          onSaved={changed}
          onClose={() => setEditor(null)}
        />
      )}
      {editor?.kind === 'group' && (
        <GroupEditor workspaceId={workspaceId} mas={mas} row={editor.row} onSaved={changed} onClose={() => setEditor(null)} />
      )}
      {viewing?.kind === 'assignment' && (
        <AssignmentDetails
          row={assignments.find((row) => row.id === viewing.row.id) ?? viewing.row}
          mas={mas}
          policies={policies}
          groups={groups}
          onClose={() => setViewing(null)}
        />
      )}
      {viewing?.kind === 'group' && <GroupDetails row={viewing.row} mas={mas} onClose={() => setViewing(null)} />}
      {deleting && <DeletePolicyResource name={deleting.name} remove={deleting.remove} onClose={() => setDeleting(null)} onDeleted={changed} />}
    </>
  );
}
