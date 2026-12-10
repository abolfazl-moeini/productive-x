// Minimal YAML-subset parser for source profiles (mappings, block/inline
// lists, scalars). Duplicate keys rejected. No code execution, no anchors.
function scalar(raw) {
  const s = raw.trim();
  if (s.startsWith("[") && s.endsWith("]")) {
    const inner = s.slice(1, -1).trim();
    if (!inner) return [];
    return inner.split(",").map((part) => scalar(part));
  }
  if ((s.startsWith('"') && s.endsWith('"')) || (s.startsWith("'") && s.endsWith("'"))) {
    return s.slice(1, -1);
  }
  if (s === "true") return true;
  if (s === "false") return false;
  if (/^-?\d+$/.test(s)) return Number.parseInt(s, 10);
  return s;
}

export function parseProfileYaml(text) {
  if (/\t/.test(text)) throw new Error("tabs are not allowed in profile YAML");
  const lines = text.split(/\r?\n/).filter((l) => l.trim() && !l.trim().startsWith("#"));
  let pos = 0;
  function parseBlock(indent) {
    const out = {};
    while (pos < lines.length) {
      const line = lines[pos];
      const currentIndent = line.length - line.trimStart().length;
      if (currentIndent < indent) break;
      if (currentIndent > indent) throw new Error(`bad indentation: ${line}`);
      const trimmed = line.trim();
      if (trimmed.startsWith("-")) throw new Error("unexpected list item in mapping");
      const colon = trimmed.indexOf(":");
      if (colon < 0) throw new Error(`expected key: value, got: ${trimmed}`);
      const key = trimmed.slice(0, colon).trim();
      if (Object.hasOwn(out, key)) throw new Error(`duplicate key: ${key}`);
      const rest = trimmed.slice(colon + 1).trim();
      pos += 1;
      if (rest) { out[key] = scalar(rest); continue; }
      out[key] = parseValue(indent);
    }
    return out;
  }
  function parseValue(parentIndent) {
    if (pos >= lines.length) return {};
    const next = lines[pos];
    const nextIndent = next.length - next.trimStart().length;
    const trimmed = next.trim();
    if (nextIndent <= parentIndent) return {};
    if (trimmed.startsWith("-")) {
      const list = [];
      while (pos < lines.length) {
        const line = lines[pos];
        const ind = line.length - line.trimStart().length;
        if (ind !== nextIndent || !line.trim().startsWith("-")) break;
        const itemText = line.trim().slice(1).trim();
        pos += 1;
        if (itemText) list.push(scalar(itemText));
        else list.push(parseBlock(nextIndent + 2));
      }
      return list;
    }
    return parseBlock(nextIndent);
  }
  return parseBlock(0);
}

export function parseProfile(text) {
  const trimmed = text.trim();
  if (trimmed.startsWith("{")) return JSON.parse(trimmed);
  return parseProfileYaml(trimmed);
}
