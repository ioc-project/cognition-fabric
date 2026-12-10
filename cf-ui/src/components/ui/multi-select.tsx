// Copyright 2026 Cisco Systems, Inc. and its affiliates
//
// SPDX-License-Identifier: Apache-2.0

'use client';

import * as React from 'react';
import {DropdownMenu, DropdownMenuTrigger, DropdownMenuContent, DropdownMenuCheckboxItem} from '@/components/ui/dropdown-menu';
import {Input} from '@/components/ui/input';
import {Tooltip, TooltipContent, TooltipProvider, TooltipTrigger} from '@/components/ui/tooltip';
import {ChevronDown, Info, Search} from 'lucide-react';
import {cn} from '@/lib/utils';

type Option = string | {label: string; value: string; disabled?: boolean; hint?: string};

export interface MultiSelectProps {
  id?: string;
  'data-invalid'?: string;
  'aria-invalid'?: boolean;
  'aria-describedby'?: string;
  value?: string[];
  options: Option[];
  placeholder?: string;
  emptyMessage?: string;
  selectionSummary?: string;
  searchPlaceholder?: string;
  onChange?: (value: string[]) => void;
  disabled?: boolean;
  className?: string;
  contentClassName?: string;
  align?: 'start' | 'center' | 'end';
}

export function MultiSelect({
  id,
  'data-invalid': dataInvalid,
  'aria-invalid': invalid,
  'aria-describedby': describedBy,
  value = [],
  options,
  placeholder = 'Select items...',
  emptyMessage = 'No items available',
  selectionSummary,
  searchPlaceholder,
  onChange,
  disabled = false,
  className,
  contentClassName,
  align = 'start'
}: MultiSelectProps) {
  const generatedId = React.useId();
  const triggerId = id || generatedId;
  const [search, setSearch] = React.useState('');
  const searchRef = React.useRef<HTMLInputElement>(null);
  const norm = React.useMemo(() => {
    return options.map((o) => (typeof o === 'string' ? {label: o, value: o, disabled: false, hint: undefined} : o));
  }, [options]);

  const displayText =
    value.length > 0
      ? (selectionSummary ??
        norm
          .filter((o) => value.includes(o.value))
          .map((o) => o.label)
          .join(', '))
      : placeholder;
  const filtered = norm.filter((option) => option.label.toLowerCase().includes(search.trim().toLowerCase()));

  return (
    <DropdownMenu onOpenChange={() => setSearch('')}>
      <DropdownMenuTrigger asChild disabled={disabled}>
        <button
          type="button"
          id={triggerId}
          data-invalid={dataInvalid}
          aria-invalid={invalid}
          aria-describedby={describedBy}
          className={cn(
            'flex h-10 w-full min-w-0 max-w-full items-center justify-between rounded-md border-2 border-[#d5dff7] dark:border-border bg-[hsl(var(--input-bg-light))] dark:bg-[hsl(var(--soft-card-bg))] px-3 py-2 text-sm text-foreground ring-offset-background focus:outline-none focus:border-[#0051af] dark:focus:border-ring focus:ring-0 disabled:cursor-not-allowed disabled:opacity-50',
            !value.length && 'text-muted-foreground',
            className
          )}
        >
          <span className="min-w-0 flex-1 truncate text-left">{displayText}</span>
          <ChevronDown className="h-4 w-4 opacity-50 shrink-0 ml-2" />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent
        aria-labelledby={triggerId}
        className={cn(
          'w-[var(--radix-dropdown-menu-trigger-width)] min-w-0 max-w-[var(--radix-dropdown-menu-content-available-width)]',
          contentClassName
        )}
        align={align}
        onFocus={(event) => {
          if (searchPlaceholder && event.target === event.currentTarget) {
            event.preventDefault();
            searchRef.current?.focus();
          }
        }}
        onKeyDown={(event) => {
          if (!searchPlaceholder || event.target === searchRef.current) return;
          const firstItem = event.currentTarget.querySelector('[role="menuitemcheckbox"]:not([data-disabled])');
          if ((event.key === 'ArrowUp' && event.target === firstItem) || (event.key === 'Tab' && event.shiftKey)) {
            event.preventDefault();
            searchRef.current?.focus();
          }
        }}
      >
        {searchPlaceholder && (
          <div className="sticky top-0 z-10 bg-card p-1 pb-2">
            <div className="relative flex items-center">
              <Search className="pointer-events-none absolute left-3 h-4 w-4 shrink-0 text-muted-foreground" />
              <Input
                ref={searchRef}
                type="text"
                aria-label={searchPlaceholder.replace(/[….]+$/, '')}
                placeholder={searchPlaceholder}
                className="min-w-0"
                style={{paddingLeft: '2.75rem'}}
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                onKeyDown={(event) => {
                  // Keep text entry out of menu typeahead and the surrounding form.
                  if (event.key === 'Escape') return;
                  event.stopPropagation();
                  if (event.key === 'Enter') event.preventDefault();
                  if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
                    event.preventDefault();
                    const items = event.currentTarget
                      .closest('[role="menu"]')
                      ?.querySelectorAll<HTMLElement>('[role="menuitemcheckbox"]:not([data-disabled])');
                    const item = event.key === 'ArrowDown' ? items?.[0] : items?.[items.length - 1];
                    item?.focus();
                  }
                }}
              />
            </div>
          </div>
        )}
        <TooltipProvider delayDuration={200}>
          {filtered.length === 0 ? (
            <div className="py-2 px-2 text-sm text-muted-foreground">{norm.length ? 'No matching items' : emptyMessage}</div>
          ) : (
            filtered.map((option) => {
              const isSelected = value.includes(option.value);
              const isDisabled = option.disabled ?? false;
              return (
                <DropdownMenuCheckboxItem
                  key={option.value}
                  className={cn(
                    'data-[disabled]:pointer-events-auto data-[disabled]:cursor-not-allowed data-[disabled]:opacity-60',
                    !isDisabled && !disabled && 'hover:bg-accent hover:text-accent-foreground'
                  )}
                  boxed
                  checked={isSelected}
                  disabled={isDisabled || disabled}
                  onPointerMove={(event) => {
                    if (searchPlaceholder && document.activeElement === searchRef.current) event.preventDefault();
                  }}
                  onPointerLeave={(event) => {
                    if (searchPlaceholder && document.activeElement === searchRef.current) event.preventDefault();
                  }}
                  onSelect={(event) => event.preventDefault()}
                  onCheckedChange={() => {
                    if (!isDisabled && !disabled && onChange) {
                      const newValue = isSelected ? value.filter((v) => v !== option.value) : [...value, option.value];
                      onChange(newValue);
                    }
                  }}
                >
                  <span className="min-w-0 flex-1 break-words">{option.label}</span>
                  {isDisabled && (
                    <span className="ml-2 inline-flex items-center gap-1">
                      <span className="px-1.5 py-0.5 rounded text-[10px] font-semibold bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400 leading-none">
                        Auto Attached
                      </span>
                      {option.hint && (
                        <Tooltip>
                          <TooltipTrigger asChild>
                            <span
                              className="inline-flex items-center text-muted-foreground hover:text-foreground cursor-default"
                              onClick={(e) => e.stopPropagation()}
                            >
                              <Info className="w-3.5 h-3.5" />
                            </span>
                          </TooltipTrigger>
                          <TooltipContent side="left" className="max-w-[280px] text-xs bg-popover">
                            {option.hint}
                          </TooltipContent>
                        </Tooltip>
                      )}
                    </span>
                  )}
                </DropdownMenuCheckboxItem>
              );
            })
          )}
        </TooltipProvider>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
