// Copyright 2026 Cisco Systems, Inc. and its affiliates
//
// SPDX-License-Identifier: Apache-2.0

import {NextResponse} from 'next/server';

function durationSeconds(value: string | undefined, fallback: number): number {
  const seconds = Number(value?.trim() || String(fallback));
  // Browser timers use a signed 32-bit millisecond delay.
  return Number.isSafeInteger(seconds) && seconds >= 0 && seconds <= Math.floor(2_147_483_647 / 1000) ? seconds : fallback;
}

export const dynamic = 'force-dynamic';

/**
 * Runtime configuration endpoint.
 * Serves the browser-facing Management URL and audit panel timers.
 * apiBaseUrl is NEXT_PUBLIC_CFN_UI_API_BASE_URL only; do not fall back to
 * CFN_UI_API_BASE_URL (in-cluster DNS is unreachable from the browser).
 * force-dynamic reads the value at request time. Do not set
 * NEXT_PUBLIC_CFN_UI_API_BASE_URL when building the image: Next would inline
 * it and ignore Helm mgmt.publicUrl.
 */
export function GET() {
  const apiBaseUrl = process.env['NEXT_PUBLIC_CFN_UI_API_BASE_URL']?.trim() || '';
  const refreshSeconds = durationSeconds(process.env.CFN_UI_AUDIT_REFRESH_INTERVAL_SECONDS, 30);
  const flashSeconds = durationSeconds(process.env.CFN_UI_AUDIT_FLASH_DURATION_SECONDS, 60);

  return NextResponse.json(
    {
      apiBaseUrl,
      auditRefreshIntervalMs: refreshSeconds * 1000,
      auditFlashDurationMs: flashSeconds * 1000
    },
    {headers: {'Cache-Control': 'no-store'}}
  );
}
