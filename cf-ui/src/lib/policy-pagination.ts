// Copyright 2026 Cisco Systems, Inc. and its affiliates
//
// SPDX-License-Identifier: Apache-2.0

/** Fetch all options; never publish an incomplete selector list as successful. */
export async function collectPages<T extends {id: string}>(load: (offset: number) => Promise<{items: T[]; total: number}>): Promise<T[]> {
  const rows: T[] = [];
  const ids = new Set<string>();
  let offset = 0;
  let expected: number | undefined;
  while (true) {
    const {items, total} = await load(offset);
    if (!Number.isSafeInteger(total) || total < 0 || (expected !== undefined && expected !== total)) {
      throw new Error('The collection changed while loading. Retry to load all options.');
    }
    expected = total;
    for (const row of items) {
      if (ids.has(row.id)) throw new Error('The collection changed while loading. Retry to load all options.');
      ids.add(row.id);
      rows.push(row);
    }
    offset += items.length;
    if (offset >= total) return rows;
    if (!items.length) throw new Error('Incomplete collection. Retry to load all options.');
  }
}
