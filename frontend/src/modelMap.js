function orderedPaths(paths) {
  const root = new Map();
  for (const path of paths) {
    let node = root;
    for (const value of path) {
      const key = JSON.stringify(value);
      if (!node.has(key)) node.set(key, { value, children: new Map() });
      node = node.get(key).children;
    }
  }
  const result = [];
  function visit(node, path) {
    if (!node.size) {
      result.push(path);
      return;
    }
    for (const { value, children } of node.values()) visit(children, [...path, value]);
  }
  visit(root, []);
  return result;
}

// SQL results are sorted by the row dimensions first, so a column value can first appear in a later row group.
// Merge the column order observed inside each row group, falling back to first appearance for ties or conflicts.
function mergeOrders(sequences) {
  const first = new Map();
  const after = new Map();
  const incoming = new Map();
  for (const sequence of sequences) {
    sequence.forEach((key, index) => {
      if (!first.has(key)) {
        first.set(key, first.size);
        after.set(key, new Set());
        incoming.set(key, 0);
      }
      if (index > 0 && !after.get(sequence[index - 1]).has(key)) {
        after.get(sequence[index - 1]).add(key);
        incoming.set(key, incoming.get(key) + 1);
      }
    });
  }
  const result = [];
  const remaining = new Set(first.keys());
  while (remaining.size) {
    const ready = [...remaining].filter((key) => incoming.get(key) === 0);
    const next = (ready.length ? ready : [...remaining]).reduce((a, b) => (first.get(a) <= first.get(b) ? a : b));
    remaining.delete(next);
    result.push(next);
    for (const key of after.get(next)) incoming.set(key, incoming.get(key) - 1);
  }
  return result;
}

function orderedColumnPaths(entries, level = 0) {
  if (!entries.length || level >= entries[0].path.length) return entries.length ? [entries[0].path.slice(0, level)] : [];
  const sequences = new Map();
  for (const { group, path } of entries) {
    const key = JSON.stringify(path[level]);
    if (!sequences.has(group)) sequences.set(group, []);
    const sequence = sequences.get(group);
    if (!sequence.includes(key)) sequence.push(key);
  }
  return mergeOrders([...sequences.values()]).flatMap((key) =>
    orderedColumnPaths(entries.filter(({ path }) => JSON.stringify(path[level]) === key), level + 1));
}

function headers(paths, levels) {
  const groups = Array.from({ length: levels }, () => []);
  for (let level = 0; level < levels; level++) {
    for (let index = 0; index < paths.length;) {
      const prefix = JSON.stringify(paths[index].slice(0, level + 1));
      let end = index + 1;
      while (end < paths.length && JSON.stringify(paths[end].slice(0, level + 1)) === prefix) end++;
      groups[level].push({ key: prefix, value: paths[index][level], start: index, span: end - index });
      index = end;
    }
  }
  return groups;
}

export function buildModelMap(analysis) {
  const { columns, rows, chart } = analysis;
  const rowIndices = chart.row_dimensions.map((name) => columns.indexOf(name));
  const columnIndices = chart.column_dimensions.map((name) => columns.indexOf(name));
  const modelIndex = columns.indexOf(chart.model);
  const valueIndex = chart.y === null ? -1 : columns.indexOf(chart.y);
  const rowPaths = [];
  const columnEntries = [];
  const cells = new Map();
  for (const row of rows) {
    const rowPath = rowIndices.map((index) => row[index]);
    const columnPath = columnIndices.map((index) => row[index]);
    rowPaths.push(rowPath);
    columnEntries.push({ group: JSON.stringify(rowPath), path: columnPath });
    const key = JSON.stringify([rowPath, columnPath]);
    if (!cells.has(key)) cells.set(key, []);
    cells.get(key).push({ model: row[modelIndex], value: valueIndex < 0 ? null : row[valueIndex] });
  }
  const rowLeaves = orderedPaths(rowPaths);
  const columnLeaves = orderedColumnPaths(columnEntries);
  return {
    rowLeaves,
    columnLeaves,
    rowHeaders: headers(rowLeaves, rowIndices.length),
    columnHeaders: headers(columnLeaves, columnIndices.length),
    cells,
  };
}
