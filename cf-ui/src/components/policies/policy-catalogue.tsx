// Copyright 2026 Cisco Systems, Inc. and its affiliates
//
// SPDX-License-Identifier: Apache-2.0

'use client';

import {useMemo, useState} from 'react';
import {useParams, useRouter} from 'next/navigation';
import {ArrowDown, ArrowUp, ArrowUpDown, Edit, Eye, Plus, ShieldCheck, Trash2} from 'lucide-react';
import {Button} from '@/components/ui/button';
import {Input} from '@/components/ui/input';
import {Textarea} from '@/components/ui/textarea';
import {Badge} from '@/components/ui/badge';
import {BasePage} from '@/components/ui/base-page';
import {DetailsPageActions} from '@/components/ui/details-page-actions';
import {RefreshErrorNotice} from '@/components/ui/refresh-error-notice';
import {ResourceTable} from '@/components/ui/resource-table';
import {TruncatedText} from '@/components/ui/truncated-text';
import {SearchInput} from '@/components/ui/search-input';
import {ListShell} from '@/components/ui/list-shell';
import {InfoPanel, InfoRow} from '@/components/ui/info-panel';
import ConditionalSWRRenderer from '@/components/ui/conditional-swr-renderer';
import {CollapsibleJsonField} from '@/components/mas/collapsible-json-field';
import {toast} from 'sonner';
import {formatTimestamp, compareTimestamps, sortByCreatedAtDesc} from '@/lib/utils';
import {usePolicy, usePolicyOptions, refreshPolicies} from '@/hooks/usePolicies';
import {useDefaultWorkspace} from '@/hooks/useDefaultWorkspace';
import {policyApi, type Policy} from '@/api/endpoints/policy';
import {breadcrumbs, routes} from '@/constants/routes';
import {policyWrite, PolicyWriteSchema, policyFieldErrors, clearPolicyFieldError} from './policy-draft';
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

function PolicyEditor({workspaceId, row, onClose, onSaved}: {workspaceId: string; row?: Policy; onClose: () => void; onSaved: () => void}) {
  const [body, setBody] = useState(() => policyWrite(row));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const save = async () => {
    if (busy || row?.readonly || row?.workspace_id === null) return;
    setError(null);
    setFieldErrors({});
    const valid = PolicyWriteSchema.safeParse(body);
    if (!valid.success) {
      setFieldErrors(policyFieldErrors(valid.error.issues, body));
      return;
    }
    setBusy(true);
    try {
      if (row) await policyApi.updatePolicy(workspaceId, row.id, body);
      else await policyApi.createPolicy(workspaceId, body);
      toast.success(`Policy "${body.name}" ${row ? 'updated' : 'created'} successfully`);
      onSaved();
    } catch (cause) {
      setError(cause);
    } finally {
      setBusy(false);
    }
  };
  return (
    <PolicyDialog
      title={row ? 'Edit Policy' : 'Create Policy'}
      description="Workspace policy definitions are shared across the MAS assignments that reference them."
      busy={busy}
      error={error}
      fieldErrors={fieldErrors}
      onFieldChange={(name) => setFieldErrors((previous) => clearPolicyFieldError(previous, name))}
      onClose={onClose}
      onSave={() => void save()}
      submitLabel={row ? 'Save Changes' : 'Create Policy'}
    >
      <PolicyField label="Name" required>
        <Input value={body.name} placeholder="Enter policy name" onChange={(event) => setBody({...body, name: event.target.value})} />
      </PolicyField>
      <PolicyField label="Description">
        <Textarea
          rows={4}
          value={body.description}
          placeholder="Describe the policy"
          onChange={(event) => setBody({...body, description: event.target.value})}
        />
      </PolicyField>
      <PolicySelect
        label="Effect"
        required
        value={body.effect}
        onChange={(effect) => setBody({...body, effect: effect as 'allow' | 'deny'})}
        options={[
          {value: 'deny', label: 'Deny'},
          {value: 'allow', label: 'Allow'}
        ]}
      />
    </PolicyDialog>
  );
}

function PolicyDetails({row}: {row: Policy}) {
  return (
    <div className="space-y-4">
      <InfoPanel>
        <InfoRow label="Policy ID">
          <ResourceId id={row.id} label="Policy ID" />
        </InfoRow>
        <InfoRow label="Name">
          <span className="text-sm">{row.name}</span>
        </InfoRow>
        <InfoRow label="Description">
          <span className="text-sm whitespace-pre-wrap break-words min-w-0">{row.description || '—'}</span>
        </InfoRow>
        <InfoRow label="Effect">
          <PolicyEffect effect={row.effect} />
        </InfoRow>
        <InfoRow label="Scope">
          <span className="text-sm">{row.workspace_id === null ? 'Global' : 'Workspace'}</span>
        </InfoRow>
        <InfoRow label="Access">
          <Badge variant={row.readonly || row.workspace_id === null ? 'inactive' : 'info'}>
            {row.readonly || row.workspace_id === null ? 'Read Only' : 'Editable'}
          </Badge>
        </InfoRow>
      </InfoPanel>
      <PolicyMetadata row={row} />
      {Object.keys(row.extensions ?? {}).length > 0 && (
        <CollapsibleJsonField label="Extensions" value={JSON.stringify(row.extensions, null, 2)} isEditMode={false} defaultExpanded={false} />
      )}
      <CollapsibleJsonField label="Policy JSON" value={JSON.stringify(row, null, 2)} isEditMode={false} defaultExpanded={false} copyable />
    </div>
  );
}

export function PolicyDetailsPage() {
  const {policyId} = useParams<{policyId: string}>();
  const {defaultWorkspaceId, isLoading} = useDefaultWorkspace();
  return (
    <WorkspacePolicyDetails
      key={`${defaultWorkspaceId ?? 'no-workspace'}:${policyId}`}
      workspaceId={defaultWorkspaceId ?? ''}
      policyId={policyId}
      workspaceLoading={isLoading}
    />
  );
}

function WorkspacePolicyDetails({workspaceId, policyId, workspaceLoading}: {workspaceId: string; policyId: string; workspaceLoading: boolean}) {
  const router = useRouter();
  const {data: row, error, isLoading, mutate} = usePolicy(workspaceId, policyId);
  const [editing, setEditing] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const editable = row && !row.readonly && row.workspace_id === workspaceId;
  const changed = () => {
    setEditing(false);
    void refreshPolicies(workspaceId, policyId).catch(() => undefined);
  };
  const retry = () => void mutate().catch(() => undefined);
  return (
    <>
      <BasePage
        title={row?.name ?? 'Policy'}
        description="Policy details"
        useBreadcrumbs
        breadcrumbs={breadcrumbs.policyDetails(row?.name ?? 'Policy')}
        callToAction={editable ? <DetailsPageActions onEdit={() => setEditing(true)} onDelete={() => setDeleting(true)} /> : undefined}
      >
        {row && error && <RefreshErrorNotice message="Could not refresh policy details. Showing the last loaded data." onRetry={retry} />}
        <ConditionalSWRRenderer
          data={row}
          error={row ? undefined : error}
          customIsLoading={workspaceLoading || (Boolean(workspaceId) && isLoading)}
          itemName="Policy details"
          errorListStateProps={{
            title: 'Failed to load policy details',
            actions: (
              <Button type="button" variant="outline" onClick={retry}>
                Retry
              </Button>
            )
          }}
          emptyListStateProps={{title: workspaceId ? 'No policy found.' : 'No workspace available.'}}
        >
          {row && <PolicyDetails row={row} />}
        </ConditionalSWRRenderer>
      </BasePage>
      {editing && editable && row && <PolicyEditor workspaceId={workspaceId} row={row} onClose={() => setEditing(false)} onSaved={changed} />}
      {deleting && editable && row && (
        <DeletePolicyResource
          name={row.name}
          remove={() => policyApi.deletePolicy(workspaceId, row.id)}
          successMessage={`Policy "${row.name}" deleted successfully`}
          onClose={() => setDeleting(false)}
          onDeleted={() => {
            void refreshPolicies(workspaceId, policyId).catch(() => undefined);
            router.push(routes.policies.list);
          }}
        />
      )}
    </>
  );
}

type SortConfig = {key: 'name' | 'effect' | 'created_at'; dir: 'asc' | 'desc'} | null;

export function PolicyCatalogue() {
  const {defaultWorkspaceId, isLoading} = useDefaultWorkspace();
  return <WorkspacePolicyCatalogue key={defaultWorkspaceId ?? 'no-workspace'} workspaceId={defaultWorkspaceId ?? ''} workspaceLoading={isLoading} />;
}

function WorkspacePolicyCatalogue({workspaceId, workspaceLoading}: {workspaceId: string; workspaceLoading: boolean}) {
  const router = useRouter();
  const [search, setSearch] = useState('');
  const [sort, setSort] = useState<SortConfig>(null);
  const {data, error, isLoading, mutate} = usePolicyOptions(workspaceId);
  const [editor, setEditor] = useState<{row?: Policy} | null>(null);
  const [deleting, setDeleting] = useState<Policy | null>(null);
  const filtered = useMemo(() => {
    const query = search.trim().toLowerCase();
    const rows = sortByCreatedAtDesc(
      (data ?? []).filter((row) => !query || [row.name, row.description, row.id].some((value) => value.toLowerCase().includes(query)))
    );
    if (sort)
      rows.sort((a, b) => {
        const comparison =
          sort.key === 'name' || sort.key === 'effect' ? a[sort.key].localeCompare(b[sort.key]) : compareTimestamps(a[sort.key], b[sort.key]);
        return sort.dir === 'asc' ? comparison : -comparison;
      });
    return rows;
  }, [data, search, sort]);
  const sortable = (key: NonNullable<SortConfig>['key'], label: string) => {
    const Icon = sort?.key !== key ? ArrowUpDown : sort.dir === 'asc' ? ArrowUp : ArrowDown;
    return {
      content: (
        <span className="flex items-center">
          {label}
          <Icon className={`ml-1 inline h-3 w-3 ${sort?.key !== key ? 'opacity-40' : ''}`} />
        </span>
      ),
      className: 'cursor-pointer select-none hover:text-foreground',
      onClick: () => {
        setSort((previous) => (previous?.key === key ? (previous.dir === 'asc' ? {key, dir: 'desc'} : null) : {key, dir: 'asc'}));
      }
    };
  };
  const changed = () => {
    const policyId = editor?.row?.id ?? deleting?.id;
    setEditor(null);
    setDeleting(null);

    void refreshPolicies(workspaceId, policyId).catch(() => undefined);
  };
  return (
    <>
      <div className="space-y-8">
        <BasePage
          title="Policies"
          description="Manage workspace policies and view global defaults"
          callToAction={
            data?.length ? (
              <Button type="button" variant="sidebar" className="gap-2" size="default" onClick={() => setEditor({})}>
                <Plus className="w-4 h-4" />
                Create Policy
              </Button>
            ) : undefined
          }
        >
          {data && error && (
            <RefreshErrorNotice
              message="Could not refresh policies. Showing the last loaded data; unsaved edits are preserved."
              onRetry={() => void mutate().catch(() => undefined)}
            />
          )}
          <ConditionalSWRRenderer
            data={workspaceId ? data : []}
            error={data ? undefined : error}
            customIsLoading={workspaceLoading || (isLoading && !data)}
            itemName="Policies"
            errorListStateProps={{
              actions: (
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => {
                    void mutate().catch(() => undefined);
                  }}
                >
                  Retry
                </Button>
              )
            }}
            customEmptyComponent={
              <div className="flex items-center justify-center min-h-[50vh]">
                <ListShell
                  empty={{
                    icon: ShieldCheck,
                    title: workspaceId ? 'No policies yet.' : 'No workspace available.',
                    description: workspaceId
                      ? 'Create a policy to assign it to your multi-agentic systems.'
                      : 'A workspace is required to manage policies.',
                    actionLabel: workspaceId ? 'Create Policy' : undefined,
                    onAction: workspaceId ? () => setEditor({}) : undefined
                  }}
                />
              </div>
            }
          >
            <div className="space-y-6">
              <SearchInput
                value={search}
                onChange={(value) => {
                  setSearch(value);
                }}
                placeholder="Search…"
                className="max-w-xs"
              />
              <ResourceTable
                items={filtered}
                rowKey={(row) => row.id}
                onRowClick={(row) => router.push(routes.policies.details(row.id))}
                headers={[
                  sortable('name', 'Name'),
                  {content: 'Description'},
                  sortable('effect', 'Effect'),
                  {content: 'Access'},
                  sortable('created_at', 'Created'),
                  {content: 'Actions', className: 'text-right'}
                ]}
                emptyMessage="No policies match your search."
                renderRow={(row) => [
                  {content: row.name, className: 'font-medium'},
                  {
                    content: row.description ? <TruncatedText text={row.description} maxLength={50} className="text-muted-foreground" /> : '—',
                    className: 'text-muted-foreground'
                  },
                  {content: <PolicyEffect effect={row.effect} />},
                  {
                    content: (
                      <Badge variant={row.readonly || row.workspace_id === null ? 'inactive' : 'info'}>
                        {row.readonly || row.workspace_id === null ? 'Read Only' : 'Editable'}
                      </Badge>
                    )
                  },
                  {content: formatTimestamp(row.created_at)},
                  {
                    content: (
                      <PolicyRowActions
                        label={row.name}
                        actions={[
                          {label: 'View Details', icon: Eye, onClick: () => router.push(routes.policies.details(row.id))},
                          {label: 'Edit', icon: Edit, disabled: row.readonly || row.workspace_id === null, onClick: () => setEditor({row})},
                          {
                            label: 'Delete',
                            icon: Trash2,
                            disabled: row.readonly || row.workspace_id === null,
                            destructive: true,
                            onClick: () => setDeleting(row)
                          }
                        ]}
                      />
                    ),
                    className: 'text-right'
                  }
                ]}
              />
            </div>
          </ConditionalSWRRenderer>
        </BasePage>
      </div>
      {editor && <PolicyEditor workspaceId={workspaceId} row={editor.row} onClose={() => setEditor(null)} onSaved={changed} />}
      {deleting && (
        <DeletePolicyResource
          name={deleting.name}
          remove={() => policyApi.deletePolicy(workspaceId, deleting.id)}
          successMessage={`Policy "${deleting.name}" deleted successfully`}
          onClose={() => setDeleting(null)}
          onDeleted={changed}
        />
      )}
    </>
  );
}
