/** SQLite LIKE with an explicit backslash escape and ASCII case folding. */
export function sqliteLike(value: string, pattern: string): boolean {
  const fold = (s: string) => s.replace(/[A-Z]/g, c => c.toLowerCase());
  const text = Array.from(fold(value));
  const chars = Array.from(fold(pattern));
  let previous = Array(text.length + 1).fill(false) as boolean[];
  previous[0] = true;
  for (let i = 0; i < chars.length; i++) {
    let token = chars[i];
    const escaped = token === "\\";
    if (escaped) {
      if (++i === chars.length) return false;
      token = chars[i];
    }
    const next = Array(text.length + 1).fill(false) as boolean[];
    if (!escaped && token === "%") next[0] = previous[0] ?? false;
    for (let j = 1; j <= text.length; j++) {
      next[j] = !escaped && token === "%"
        ? Boolean(previous[j] || next[j - 1])
        : Boolean(previous[j - 1] && ((!escaped && token === "_") || text[j - 1] === token));
    }
    previous = next;
  }
  return previous[text.length] ?? false;
}
