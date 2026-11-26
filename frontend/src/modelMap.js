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
  const columnPaths = [];
  const cells = new Map();
  for (const row of rows) {
    const rowPath = rowIndices.map((index) => row[index]);
    const columnPath = columnIndices.map((index) => row[index]);
    rowPaths.push(rowPath);
    columnPaths.push(columnPath);
    const key = JSON.stringify([rowPath, columnPath]);
    if (!cells.has(key)) cells.set(key, []);
    cells.get(key).push({ model: row[modelIndex], value: valueIndex < 0 ? null : row[valueIndex] });
  }
  const rowLeaves = orderedPaths(rowPaths);
  const columnLeaves = orderedPaths(columnPaths);
  return {
    rowLeaves,
    columnLeaves,
    rowHeaders: headers(rowLeaves, rowIndices.length),
    columnHeaders: headers(columnLeaves, columnIndices.length),
    cells,
  };
}
