// Copyright 2026 Cisco Systems, Inc. and its affiliates
//
// SPDX-License-Identifier: Apache-2.0

'use client';

import {createContext, useContext, useId, useState, type ReactNode} from 'react';
import {Slot} from '@radix-ui/react-slot';
import {toast} from 'sonner';
import {MoreVertical, type LucideIcon} from 'lucide-react';
import {Modal} from '@/components/ui/modal';
import {Button} from '@/components/ui/button';
import {ConfirmDialog} from '@/components/ui/confirm-dialog';
import {InlineId} from '@/components/ui/inline-id';
import {Label} from '@/components/ui/label';
import {Badge} from '@/components/ui/badge';
import {Select, SelectTrigger, SelectValue, SelectContent, SelectItem} from '@/components/ui/select';
import {DropdownMenu, DropdownMenuTrigger, DropdownMenuContent, DropdownMenuItem} from '@/components/ui/dropdown-menu';
import {MetaCard} from '@/components/ui/meta-card';
import {parseError, formatTimestamp} from '@/lib/utils';

const PolicyFormBusy = createContext(false);
const PolicyFieldErrors = createContext<Record<string, string>>({});
const PolicyFieldChange = createContext<(name: string) => void>(() => undefined);

export function PolicyError({error, retry}: {error: unknown; retry?: () => void}) {
  if (!error) return null;
  return (
    <div
      role="alert"
      className="p-3 text-sm text-red-600 dark:text-red-400 bg-red-50 dark:bg-red-950/30 border border-red-200 dark:border-red-800 rounded-md whitespace-pre-wrap"
    >
      {parseError(error)}
      {retry && (
        <Button type="button" variant="outline" size="sm" className="ml-3" onClick={retry}>
          Retry
        </Button>
      )}
    </div>
  );
}

export function PolicyDialog({
  title,
  description,
  children,
  busy,
  error,
  retry,
  onSave,
  onClose,
  readOnly = false,
  submitLabel = 'Save Changes',
  wide = false,
  fieldErrors = {},
  onFieldChange = () => undefined
}: {
  title: string;
  description?: string;
  children: ReactNode;
  busy: boolean;
  error: unknown;
  retry?: () => void;
  onSave: () => void;
  onClose: () => void;
  readOnly?: boolean;
  submitLabel?: string;
  wide?: boolean;
  fieldErrors?: Record<string, string>;
  onFieldChange?: (name: string) => void;
}) {
  const formId = useId();
  return (
    <Modal
      open
      onOpenChange={(open) => {
        if (!open && !busy) onClose();
      }}
      title={title}
      description={description}
      contentClassName={`${wide ? 'sm:max-w-[720px]' : 'sm:max-w-[560px]'} max-h-[90vh] overflow-y-auto p-6 gap-4 [&>div]:min-w-0`}
      onInteractOutside={(event) => {
        if (busy) event.preventDefault();
      }}
      footer={
        <div className={`flex w-full items-center gap-3 ${readOnly ? 'justify-end' : 'justify-between'}`}>
          <Button type="button" variant="outline" disabled={busy} onClick={onClose}>
            {readOnly ? 'Close' : 'Cancel'}
          </Button>
          {!readOnly && (
            <Button type="submit" form={formId} variant="sidebar" disabled={busy}>
              {busy ? 'Saving...' : submitLabel}
            </Button>
          )}
        </div>
      }
    >
      {readOnly ? (
        <div className="space-y-4">{children}</div>
      ) : (
        <form
          id={formId}
          className="min-w-0 space-y-4"
          onSubmit={(event) => {
            event.preventDefault();
            event.stopPropagation();
            if (!busy) onSave();
          }}
        >
          <PolicyError error={error || (Object.keys(fieldErrors).length ? 'Please review the highlighted fields.' : null)} retry={retry} />
          <PolicyFieldChange.Provider value={onFieldChange}>
            <PolicyFieldErrors.Provider value={fieldErrors}>
              <PolicyFormBusy.Provider value={busy}>
                <fieldset disabled={busy} className="min-w-0 space-y-4">
                  {children}
                </fieldset>
              </PolicyFormBusy.Provider>
            </PolicyFieldErrors.Provider>
          </PolicyFieldChange.Provider>
        </form>
      )}
    </Modal>
  );
}

export function DeletePolicyResource({
  name,
  remove,
  onClose,
  onDeleted,
  successMessage
}: {
  name: string;
  remove: () => Promise<void>;
  onClose: () => void;
  onDeleted: () => void;
  successMessage?: string;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  return (
    <ConfirmDialog
      open
      onOpenChange={(open) => {
        if (!open && !busy) onClose();
      }}
      title={`Delete ${name}`}
      description={error || `Delete "${name}"? This action is permanent and cannot be undone. Remove any dependencies first.`}
      variant="destructive"
      confirmText="Delete"
      loading={busy}
      disableCancelDuringProcessing
      closeOnConfirmSuccess={false}
      onConfirm={async () => {
        if (busy) return;
        setBusy(true);
        setError('');
        try {
          await remove();
          toast.success(successMessage ?? `"${name}" deleted successfully`);
          onDeleted();
        } catch (cause) {
          setError(parseError(cause));
        } finally {
          setBusy(false);
        }
      }}
    />
  );
}

export function PolicyField({
  label,
  children,
  required = false,
  name,
  inline = false,
  helpText
}: {
  label: string;
  children: ReactNode;
  required?: boolean;
  name?: string;
  inline?: boolean;
  helpText?: string;
}) {
  const id = useId();
  const errors = useContext(PolicyFieldErrors);
  const changed = useContext(PolicyFieldChange);
  const error = errors[name ?? label.toLowerCase()];
  return (
    <div className={inline ? 'min-w-0 flex items-center justify-between gap-3' : 'min-w-0 space-y-2'}>
      <Label htmlFor={id} className={error ? 'text-destructive !text-red-600 dark:!text-red-400' : undefined}>
        {label}
        {required && <span className="text-red-600 dark:text-red-400 ml-1">*</span>}
      </Label>
      <Slot
        id={id}
        onChange={() => changed(name ?? label.toLowerCase())}
        aria-required={required || undefined}
        aria-invalid={Boolean(error)}
        data-invalid={error ? 'true' : undefined}
        aria-describedby={[helpText ? `${id}-help` : '', error ? `${id}-error` : ''].filter(Boolean).join(' ') || undefined}
      >
        {children}
      </Slot>
      {helpText && (
        <p id={`${id}-help`} className="text-sm text-muted-foreground">
          {helpText}
        </p>
      )}
      {error && (
        <p id={`${id}-error`} className="text-xs text-destructive !text-red-600 dark:!text-red-400">
          {error}
        </p>
      )}
    </div>
  );
}
export function PolicySelect({
  label,
  value,
  options,
  onChange,
  placeholder = 'Select...',
  emptyLabel,
  disabled = false,
  required = false,
  name,
  helpText,
  wrapOptions = false
}: {
  label: string;
  value: string;
  options: {value: string; label: string}[];
  onChange: (value: string) => void;
  placeholder?: string;
  emptyLabel?: string;
  disabled?: boolean;
  required?: boolean;
  name?: string;
  helpText?: string;
  wrapOptions?: boolean;
}) {
  const busy = useContext(PolicyFormBusy);
  const changed = useContext(PolicyFieldChange);
  let clear = '__clear__';
  while (clear === value || options.some((option) => option.value === clear)) clear += '_';
  const known = !value || options.some((option) => option.value === value);
  const selectedLabel = options.find((option) => option.value === value)?.label ?? `Unavailable: ${value}`;
  return (
    <Select
      value={value || ''}
      onValueChange={(selected) => {
        if (!busy && !disabled) {
          changed(name ?? label.toLowerCase());
          onChange(selected === clear ? '' : selected);
        }
      }}
      disabled={disabled || busy}
    >
      <PolicyField label={label} required={required} name={name} helpText={helpText}>
        <SelectTrigger aria-label={label} title={wrapOptions && value ? selectedLabel : undefined}>
          <SelectValue placeholder={placeholder}>{wrapOptions && value ? selectedLabel : undefined}</SelectValue>
        </SelectTrigger>
      </PolicyField>
      <SelectContent className={wrapOptions ? 'z-[300] max-w-[calc(100vw-2rem)]' : 'z-[300]'}>
        {emptyLabel && <SelectItem value={clear}>{emptyLabel}</SelectItem>}
        {!known && <SelectItem value={value}>Unavailable: {value}</SelectItem>}
        {options.map((option) => (
          <SelectItem key={option.value} value={option.value}>
            {wrapOptions ? <span className="block whitespace-normal [overflow-wrap:anywhere]">{option.label}</span> : option.label}
          </SelectItem>
        ))}
        {!options.length && !emptyLabel && <div className="py-2 px-2 text-sm text-muted-foreground">No options available</div>}
      </SelectContent>
    </Select>
  );
}

export function ResourceId({id, label = 'ID'}: {id: string; label?: string}) {
  return (
    <span className="min-w-0 max-w-full">
      <InlineId value={id} label={label} truncate={false} alwaysShowCopyIcon />
    </span>
  );
}
export function PolicyMetadata({row}: {row: {created_at: string; updated_at: string}}) {
  return (
    <div className="grid grid-cols-2 gap-3">
      <MetaCard label="Created" mono>
        {formatTimestamp(row.created_at)}
      </MetaCard>
      <MetaCard label="Last Modified" mono>
        {formatTimestamp(row.updated_at)}
      </MetaCard>
    </div>
  );
}
export function PolicyEffect({effect}: {effect?: 'allow' | 'deny'}) {
  return (
    <Badge variant={effect === 'allow' ? 'success' : effect === 'deny' ? 'error' : 'inactive'}>
      {effect === 'allow' ? 'Allow' : effect === 'deny' ? 'Deny' : 'Unavailable'}
    </Badge>
  );
}

export function PolicyRowActions({
  label,
  actions
}: {
  label: string;
  actions: {label: string; icon: LucideIcon; onClick: () => void; disabled?: boolean; destructive?: boolean}[];
}) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="h-8 w-8"
          aria-label={`Actions for ${label}`}
          onClick={(event) => event.stopPropagation()}
        >
          <MoreVertical className="w-4 h-4" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" onClick={(event) => event.stopPropagation()}>
        {actions.map(({label: title, icon: Icon, onClick, disabled, destructive}) => (
          <DropdownMenuItem
            key={title}
            disabled={disabled}
            className={destructive ? 'text-red-600 dark:text-red-400' : undefined}
            onClick={(event) => {
              event.stopPropagation();
              onClick();
            }}
          >
            <Icon className="w-4 h-4 mr-2" />
            {title}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
