// Copyright 2026 Cisco Systems, Inc. and its affiliates
//
// SPDX-License-Identifier: Apache-2.0

'use client';

import React, {useEffect, useId, useRef, useState} from 'react';
import {Check, Copy, ChevronDown, ChevronUp} from 'lucide-react';
import {toast} from 'sonner';
import {Button} from '@/components/ui/button';
import {FormControl, FormItem, FormLabel, FormMessage} from '@/components/ui/form';
import {JsonEditor} from '@/components/ui/json-editor';
import {validateJSON, formatJson, cn} from '@/lib/utils';
import {SyntaxJson} from '@/components/ui/syntax-json';
import {dtPanelHeaderInteractive, dtSectionHeader} from '@/lib/detail-typography';

interface CollapsibleJsonFieldProps {
  label: string;
  labelSuffix?: React.ReactNode;
  value: string;
  isExpanded?: boolean;
  onToggleExpand?: () => void;
  defaultExpanded?: boolean;
  onChange?: (value: string) => void;
  placeholder?: string;
  isEditMode: boolean;
  disabled?: boolean;
  copyable?: boolean;
  field?: any;
}

export function CollapsibleJsonField({
  label,
  labelSuffix,
  value,
  isExpanded: controlledExpanded,
  onToggleExpand,
  defaultExpanded = true,
  onChange: _onChange,
  placeholder,
  isEditMode,
  disabled,
  copyable = false,
  field
}: CollapsibleJsonFieldProps) {
  const contentId = useId();
  const [copied, setCopied] = useState(false);
  const copyTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => {
    setCopied(false);
    return () => {
      if (copyTimer.current) clearTimeout(copyTimer.current);
    };
  }, [value]);
  const [internalExpanded, setInternalExpanded] = useState(defaultExpanded);
  const isControlled = controlledExpanded !== undefined;
  const isExpanded = isControlled ? controlledExpanded! : internalExpanded;
  const handleToggle = isControlled ? onToggleExpand! : () => setInternalExpanded((v) => !v);

  if (!isEditMode) {
    let formatted = value;
    if (value && value.trim() !== '') {
      try {
        formatted = JSON.stringify(JSON.parse(value), null, 2);
      } catch {
        // leave as-is if not valid JSON
      }
    }
    const code = formatted || '{\n  "key": "value"\n}';
    const copy = async () => {
      try {
        await navigator.clipboard.writeText(code);
        if (copyTimer.current) clearTimeout(copyTimer.current);
        setCopied(true);
        copyTimer.current = setTimeout(() => setCopied(false), 2000);
      } catch {
        setCopied(false);
        toast.error('Could not copy JSON');
      }
    };

    return (
      <div className="rounded-lg border border-border bg-card shadow-sm">
        <button
          type="button"
          className={cn('w-full rounded-lg', dtPanelHeaderInteractive)}
          onClick={handleToggle}
          aria-expanded={isExpanded}
          aria-controls={contentId}
        >
          <span className="flex items-center gap-1.5">
            <span className={dtSectionHeader}>{label}</span>
            {labelSuffix}
          </span>
          <ChevronDown size={14} className={cn('text-muted-foreground transition-transform', !isExpanded && '-rotate-90')} />
        </button>
        {isExpanded && (
          <div
            id={contentId}
            role="region"
            aria-label={label}
            className={cn('border-t border-border bg-muted rounded-b-lg', copyable && 'relative [&_pre]:pr-12')}
          >
            {copyable && (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => void copy()}
                className="absolute right-2 top-2 h-6 w-6 p-0"
                aria-label={copied ? `${label} copied` : `Copy ${label}`}
                title={copied ? 'Copied' : `Copy ${label}`}
              >
                {copied ? <Check className="h-4 w-4 text-green-500" aria-hidden="true" /> : <Copy className="h-4 w-4" aria-hidden="true" />}
              </Button>
            )}
            <SyntaxJson code={code} />
          </div>
        )}
      </div>
    );
  }

  return (
    <FormItem>
      <div className="flex items-center justify-between cursor-pointer" onClick={handleToggle}>
        <div className="flex items-center gap-2">
          <FormLabel>{label}</FormLabel>
          {labelSuffix}
          {field?.value && field.value.trim() !== '' && (
            <span className={`text-xs px-2 py-0.5 rounded ${validateJSON(field.value) ? 'text-green-600 bg-green-50' : 'text-red-600 bg-red-50'}`}>
              {validateJSON(field.value) ? 'Valid JSON' : 'Invalid JSON'}
            </span>
          )}
        </div>
        {isExpanded ? <ChevronUp className="w-4 h-4 text-muted-foreground" /> : <ChevronDown className="w-4 h-4 text-muted-foreground" />}
      </div>
      {isExpanded && (
        <FormControl>
          <JsonEditor
            label={label}
            placeholder={placeholder}
            {...field}
            value={field?.value ?? value}
            disabled={disabled || field?.disabled}
            onBlur={() => {
              field?.onChange(formatJson(field.value || ''));
              field?.onBlur();
            }}
          />
        </FormControl>
      )}
      <FormMessage />
    </FormItem>
  );
}
