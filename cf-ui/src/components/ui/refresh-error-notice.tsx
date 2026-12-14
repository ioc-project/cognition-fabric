// Copyright 2026 Cisco Systems, Inc. and its affiliates
//
// SPDX-License-Identifier: Apache-2.0

import {Button} from '@/components/ui/button';

export function RefreshErrorNotice({message, onRetry}: {message: string; onRetry: () => void}) {
  return (
    <div role="status" className="flex flex-wrap items-center justify-between gap-2 rounded border border-border bg-card p-3 text-sm">
      <p>{message}</p>
      <Button type="button" variant="outline" size="sm" onClick={onRetry}>
        Retry
      </Button>
    </div>
  );
}
