// Python json.dumps(ensure_ascii=False, sort_keys=True, separators=(',', ':'),
// allow_nan=False). Parse the *wire JSON* so 1 (int) and 1.0 (float) stay distinct.
export function canonicalConfiguration(value, rawJSON = false) {
  const source = rawJSON ? value : JSON.stringify(value);
  const tokens = source.match(/"(?:[^"\\]|\\.)*"|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|true|false|null|[{}\[\]:,]/g) || [];
  let pos = 0;
  const compare = (a, b) => {
    const x = Array.from(a, c => c.codePointAt(0)), y = Array.from(b, c => c.codePointAt(0));
    for (let i = 0; i < Math.min(x.length, y.length); i++) if (x[i] !== y[i]) return x[i] - y[i];
    return x.length - y.length;
  };
  JSON.parse(source); // Reject malformed JSON before tokenizing.
  function encode() {
    const token = tokens[pos++];
    if (token === '{') {
      const entries = [];
      while (tokens[pos] !== '}') {
        const key = JSON.parse(tokens[pos++]); pos++; // colon
        entries.push([key, encode()]);
        if (tokens[pos] === ',') pos++;
      }
      pos++;
      return `{${entries.sort((a,b) => compare(a[0],b[0])).map(([k,v]) => `${JSON.stringify(k)}:${v}`).join(',')}}`;
    }
    if (token === '[') {
      const items = [];
      while (tokens[pos] !== ']') { items.push(encode()); if (tokens[pos] === ',') pos++; }
      pos++;
      return `[${items.join(',')}]`;
    }
    if (token.startsWith('"')) return JSON.stringify(JSON.parse(token));
    if (!/^-?\d/.test(token)) return token;
    if (!/[.e]/i.test(token)) return token === '-0' ? '0' : token;
    const n = Number(token);
    if (!Number.isFinite(n)) throw new Error('ค่าตัวเลขต้องเป็นจำนวนจำกัด');
    if (n === 0) return token.startsWith('-') ? '-0.0' : '0.0';
    let text = Math.abs(n) < 0.0001 || Math.abs(n) >= 1e16 ? n.toExponential() : String(n);
    if (!/[.e]/i.test(text)) text += '.0';
    return text.replace(/e([+-]?)(\d+)$/, (_, sign, digits) => `e${sign || '+'}${digits.padStart(2, '0')}`);
  }
  return encode();
}
export async function configurationHash(config, rawJSON = false) {
  const bytes = new TextEncoder().encode(canonicalConfiguration(config, rawJSON));
  const digest = await globalThis.crypto.subtle.digest('SHA-256', bytes);
  return Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, '0')).join('');
}
