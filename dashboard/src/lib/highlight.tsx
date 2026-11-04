import React from 'react';

/** Dependency-free lightweight syntax highlighter: comment / string / number / keyword / tag / key. Safe: only produces React elements. */
type Family = 'js' | 'py' | 'sh' | 'json' | 'css' | 'html' | 'md' | 'yaml' | 'sql' | 'plain';

const EXT: Record<string, Family> = {
  ts: 'js', tsx: 'js', js: 'js', jsx: 'js', mjs: 'js', cjs: 'js', java: 'js', cs: 'js', go: 'js', rs: 'js', c: 'js', cpp: 'js', h: 'js', kt: 'js', swift: 'js', php: 'js',
  py: 'py', rb: 'py', sh: 'sh', bash: 'sh', ps1: 'sh', json: 'json', css: 'css', scss: 'css', html: 'html', xml: 'html', vue: 'html', svg: 'html',
  md: 'md', markdown: 'md', yml: 'yaml', yaml: 'yaml', toml: 'yaml', ini: 'yaml', sql: 'sql',
};

export const familyOf = (path: string): Family => {
  const name = (path.split('/').pop() || '').toLowerCase();
  if (name === 'dockerfile') return 'sh';
  return EXT[name.includes('.') ? name.split('.').pop() || '' : ''] || 'plain';
};

export const isMarkdown = (path: string): boolean => familyOf(path) === 'md';

const KW: Record<Family, string> = {
  js: 'abstract|as|async|await|break|case|catch|class|const|continue|default|delete|do|else|enum|export|extends|false|finally|for|from|func|function|if|implements|import|in|instanceof|interface|let|new|null|of|package|private|protected|public|return|static|struct|super|switch|this|throw|true|try|type|typeof|undefined|var|void|while|yield|describe|it|test|expect|fn|impl|mut|pub|use|nil|string|number|boolean|int|using|namespace|override|readonly',
  py: 'and|as|assert|async|await|break|class|continue|def|del|elif|else|except|False|finally|for|from|global|if|import|in|is|lambda|None|nonlocal|not|or|pass|raise|return|self|True|try|while|with|yield|end|do|module|require',
  sh: 'if|then|else|elif|fi|for|while|do|done|case|esac|function|in|return|exit|export|local|echo|cd|set|param|foreach|switch|FROM|RUN|CMD|COPY|ENV|EXPOSE|WORKDIR|ENTRYPOINT|ARG',
  sql: 'select|from|where|insert|into|values|update|delete|create|table|alter|drop|join|left|right|inner|on|group|by|order|limit|and|or|not|null|primary|key|index|as|set|distinct|having|union',
  css: 'important|media|import|keyframes|from|to',
  yaml: 'true|false|null|yes|no',
  json: 'true|false|null',
  html: '',
  md: '',
  plain: '',
};

// Capture groups: 1 block comment, 2 line comment, 3 string, 4 number, 5 keyword, 6 tag, 7 key name
const DQ = '"(?:\\\\.|[^"\\\\\\n])*"';
const SQ = "'(?:\\\\.|[^'\\\\\\n])*'";
const BT = '`(?:\\\\.|[^`\\\\])*`';

const buildRx = (f: Family): RegExp => {
  const parts: string[] = [];
  if (f === 'js' || f === 'css') parts.push('(\\/\\*[\\s\\S]*?\\*\\/)', '(\\/\\/[^\\n]*)');
  else if (f === 'html') parts.push('(<!--[\\s\\S]*?-->)', '()');
  else if (f === 'sql') parts.push('(\\/\\*[\\s\\S]*?\\*\\/)', '(--[^\\n]*)');
  else if (f === 'py' || f === 'sh' || f === 'yaml') parts.push('()', '(#[^\\n]*)');
  else parts.push('()', '()');
  if (f === 'py') parts.push(`("""[\\s\\S]*?"""|'''[\\s\\S]*?'''|${DQ}|${SQ})`);
  else parts.push(`(${DQ}|${SQ}|${BT})`);
  parts.push('(\\b\\d+(?:\\.\\d+)?\\b)');
  parts.push(KW[f] ? `\\b(${KW[f]})\\b` : '()');
  parts.push(f === 'html' ? '(<\\/?[A-Za-z][\\w-]*|\\/?>)' : '()');
  parts.push(f === 'json' || f === 'yaml' ? '(^\\s*"?[\\w.-]+"?(?=\\s*:))' : '()');
  return new RegExp(parts.join('|'), f === 'sql' ? 'gim' : f === 'yaml' || f === 'json' ? 'gm' : 'g');
};

const CLS = ['', 'text-ink3 italic', 'text-ink3 italic', 'text-ok', 'text-warn', 'text-ac font-semibold', 'text-info', 'text-info'];

/** Turns text into colored fragments; each item of the returned array is one line. */
export function highlightLines(text: string, path: string): React.ReactNode[][] {
  const fam = familyOf(path);
  const lines: React.ReactNode[][] = [[]];
  const push = (s: string, cls: string) => {
    s.split('\n').forEach((seg, i) => {
      if (i > 0) lines.push([]);
      if (seg) {
        const cur = lines[lines.length - 1];
        cur.push(cls ? <span key={`${lines.length}-${cur.length}`} className={cls}>{seg}</span> : seg);
      }
    });
  };
  if (fam === 'plain' || fam === 'md' || text.length > 300_000) { push(text, ''); return lines; }
  const rx = buildRx(fam);
  let last = 0;
  let m: RegExpExecArray | null;
  while ((m = rx.exec(text)) !== null) {
    if (m[0] === '') { rx.lastIndex++; continue; }
    if (m.index > last) push(text.slice(last, m.index), '');
    let g = 1;
    while (g < m.length && !m[g]) g++;
    push(m[0], CLS[Math.min(g, 7)] || '');
    last = m.index + m[0].length;
  }
  if (last < text.length) push(text.slice(last), '');
  return lines;
}

/** Editor view: with line numbers, fixed spacing, optional highlighted line. */
export const CodeView = React.forwardRef<HTMLDivElement, { text: string; path: string; line?: number }>(({ text, path, line }, ref) => {
  const lines = React.useMemo(() => highlightLines(text, path), [text, path]);
  const w = String(lines.length).length;
  return (
    <div ref={ref} className="flex-1 min-h-0 overflow-auto bg-sunk/50 py-2 text-[12px] leading-[18px] font-mono text-ink">
      <div className="min-w-max">
        {lines.map((l, i) => (
          <div key={i} className={`flex ${line === i + 1 ? 'bg-warnd/50' : 'hover:bg-panel2/60'}`}>
            <span className="select-none shrink-0 text-right text-ink3 px-3 border-r border-line/60 sticky left-0 bg-sunk" style={{ minWidth: `${w + 3}ch` }}>{i + 1}</span>
            <span className="pl-3 pr-4 whitespace-pre">{l.length ? l : ' '}</span>
          </div>
        ))}
      </div>
    </div>
  );
});
CodeView.displayName = 'CodeView';
