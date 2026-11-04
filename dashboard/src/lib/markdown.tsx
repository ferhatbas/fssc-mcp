import React from 'react';
import { highlightLines } from './highlight';

/** Dependency-free Markdown parser (heading, list, task list, table, quote, code block, inline formatting, link). Does not execute raw HTML. */
const safeHref = (h: string): string | undefined => (/^(https?:|mailto:|#)/i.test(h) ? h : undefined);

function inline(text: string, keyPrefix: string): React.ReactNode[] {
  const out: React.ReactNode[] = [];
  const rx = /(`[^`]+`)|(\*\*[^*]+\*\*|__[^_]+__)|(\*[^*\s][^*]*\*)|(~~[^~]+~~)|(\[[^\]]+\]\([^)\s]+\))|(https?:\/\/[^\s<)]+)/g;
  let last = 0;
  let m: RegExpExecArray | null;
  let n = 0;
  while ((m = rx.exec(text)) !== null) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const t = m[0];
    const k = `${keyPrefix}-${n++}`;
    if (m[1]) out.push(<code key={k} className="px-1 py-0.5 rounded bg-sunk border border-line font-mono text-[0.9em] text-ac">{t.slice(1, -1)}</code>);
    else if (m[2]) out.push(<strong key={k} className="font-bold text-ink">{inline(t.slice(2, -2), k)}</strong>);
    else if (m[3]) out.push(<em key={k}>{inline(t.slice(1, -1), k)}</em>);
    else if (m[4]) out.push(<del key={k} className="text-ink3">{t.slice(2, -2)}</del>);
    else if (m[5]) {
      const mm = /\[([^\]]+)\]\(([^)\s]+)\)/.exec(t)!;
      const href = safeHref(mm[2]);
      out.push(href ? <a key={k} href={href} target="_blank" rel="noreferrer noopener" className="text-ac underline">{mm[1]}</a> : <span key={k}>{mm[1]}</span>);
    } else out.push(<a key={k} href={t} target="_blank" rel="noreferrer noopener" className="text-ac underline break-all">{t}</a>);
    last = m.index + t.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

const splitRow = (r: string): string[] => r.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(c => c.trim());
const isTableSep = (r: string): boolean => /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(r) && r.includes('-');
const LI = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/;
const HEADING_CLS = [
  'text-2xl font-bold border-b border-line pb-2 mt-6 mb-3', 'text-xl font-bold border-b border-line pb-1.5 mt-6 mb-3', 'text-lg font-bold mt-5 mb-2',
  'text-base font-bold mt-4 mb-2', 'text-sm font-bold mt-3 mb-1', 'text-xs font-bold uppercase text-ink3 mt-3 mb-1',
];

export const MarkdownView: React.FC<{ text: string }> = ({ text }) => {
  const lines = text.replace(/\r\n/g, '\n').split('\n');
  const blocks: React.ReactNode[] = [];
  let i = 0;
  let k = 0;
  while (i < lines.length) {
    const ln = lines[i];
    const key = `b${k++}`;
    if (!ln.trim()) { i++; continue; }

    const fence = /^\s*(```|~~~)\s*([\w+-]*)/.exec(ln);
    if (fence) {
      const buf: string[] = [];
      i++;
      while (i < lines.length && !lines[i].trim().startsWith(fence[1])) buf.push(lines[i++]);
      i++;
      const hl = highlightLines(buf.join('\n'), `x.${fence[2] || 'txt'}`);
      blocks.push(
        <div key={key} className="my-3 rounded-lg border border-line bg-sunk overflow-hidden">
          {fence[2] && <div className="px-3 py-1 text-[10px] font-mono uppercase tracking-wider text-ink3 border-b border-line bg-panel2/60">{fence[2]}</div>}
          <pre className="m-0 p-3 overflow-x-auto text-[12px] leading-[18px] font-mono text-ink">{hl.map((l, j) => <div key={j}>{l.length ? l : ' '}</div>)}</pre>
        </div>,
      );
      continue;
    }

    const h = /^(#{1,6})\s+(.*?)\s*#*\s*$/.exec(ln);
    if (h) {
      blocks.push(React.createElement(`h${h[1].length}`, { key, className: `${HEADING_CLS[h[1].length - 1]} text-ink` }, inline(h[2], key)));
      i++;
      continue;
    }

    if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(ln)) { blocks.push(<hr key={key} className="my-4 border-line" />); i++; continue; }

    if (/^\s*>/.test(ln)) {
      const buf: string[] = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) buf.push(lines[i++].replace(/^\s*>\s?/, ''));
      blocks.push(<blockquote key={key} className="my-3 pl-4 border-l-4 border-ac/50 text-ink2 bg-acd/20 rounded-r py-1"><MarkdownView text={buf.join('\n')} /></blockquote>);
      continue;
    }

    if (ln.includes('|') && i + 1 < lines.length && isTableSep(lines[i + 1])) {
      const head = splitRow(ln);
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length && lines[i].includes('|') && lines[i].trim()) rows.push(splitRow(lines[i++]));
      blocks.push(
        <div key={key} className="my-3 overflow-x-auto">
          <table className="min-w-full text-[12.5px] border border-line">
            <thead className="bg-panel2"><tr>{head.map((c, j) => <th key={j} className="text-left font-bold text-ink px-3 py-1.5 border-b border-line">{inline(c, `${key}h${j}`)}</th>)}</tr></thead>
            <tbody>{rows.map((r, ri) => <tr key={ri} className="odd:bg-sunk/40">{r.map((c, j) => <td key={j} className="px-3 py-1.5 border-t border-line/60 align-top text-ink2">{inline(c, `${key}r${ri}c${j}`)}</td>)}</tr>)}</tbody>
          </table>
        </div>,
      );
      continue;
    }

    const li = LI.exec(ln);
    if (li) {
      const ordered = /\d/.test(li[2]);
      const items: { indent: number; text: string }[] = [];
      while (i < lines.length) {
        const m = LI.exec(lines[i]);
        if (m) { items.push({ indent: m[1].replace(/\t/g, '  ').length, text: m[3] }); i++; }
        else if (lines[i].trim() && /^\s{2,}\S/.test(lines[i]) && items.length) { items[items.length - 1].text += ` ${lines[i].trim()}`; i++; }
        else break;
      }
      const Tag = ordered ? 'ol' : 'ul';
      blocks.push(
        <Tag key={key} className={`my-2 space-y-1 text-ink2 ${ordered ? 'list-decimal' : 'list-disc'} pl-6`}>
          {items.map((it, j) => {
            const task = /^\[( |x|X)\]\s+(.*)$/.exec(it.text);
            return (
              <li key={j} style={{ marginLeft: Math.min(it.indent, 12) * 8 }} className={task ? 'list-none -ml-5' : ''}>
                {task
                  ? <><span className={`inline-block w-4 mr-1.5 text-center rounded border text-[10px] ${task[1] === ' ' ? 'border-line text-transparent' : 'border-ok/60 bg-okd text-ok'}`}>✓</span>{inline(task[2], `${key}i${j}`)}</>
                  : inline(it.text, `${key}i${j}`)}
              </li>
            );
          })}
        </Tag>,
      );
      continue;
    }

    const buf: string[] = [];
    while (
      i < lines.length && lines[i].trim() && !/^\s*(```|~~~|#{1,6}\s|>)/.test(lines[i]) && !LI.test(lines[i]) && !/^\s*([-*_])(\s*\1){2,}\s*$/.test(lines[i])
      && !(lines[i].includes('|') && i + 1 < lines.length && isTableSep(lines[i + 1]))
    ) buf.push(lines[i++]);
    if (!buf.length) buf.push(lines[i++]);
    blocks.push(<p key={key} className="my-2 text-ink2 leading-relaxed">{inline(buf.join(' '), key)}</p>);
  }
  return <>{blocks}</>;
};
