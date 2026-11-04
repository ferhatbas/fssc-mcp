import React, { useCallback, useEffect, useState } from 'react';
import { Palette, X, Plus, History, Loader2 } from 'lucide-react';
import { api } from '../config';
import { useI18n } from '../i18n';
import { notify, promptDialog } from '../lib/dialog';

interface Round { issue_id: string; key: string; title: string; status: string; round: number; brief: string; snapshot_at: string | null; files: string[] }
interface RoundsData { rounds: Round[]; current_files: string[]; unfinished: Round | null; running: Round | null; can_start: boolean }

/** Design history: the live design and every earlier round (snapshotted at delivery) can be opened; a new round is blocked while one is still open. */
export const DesignHistoryModal: React.FC<{ isOpen: boolean; onClose: () => void }> = ({ isOpen, onClose }) => {
  const { t } = useI18n();
  const [data, setData] = useState<RoundsData | null>(null);
  const [sel, setSel] = useState<string>('current');
  const [file, setFile] = useState<string>('');
  const [content, setContent] = useState<string>('');
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    fetch(api('/api/design/rounds')).then(r => r.json()).then(setData).catch(() => undefined);
  }, []);
  useEffect(() => {
    if (!isOpen) return;
    load();
    const i = setInterval(load, 6000);
    return () => clearInterval(i);
  }, [isOpen, load]);

  const files = sel === 'current' ? (data?.current_files || []) : (data?.rounds.find(r => r.issue_id === sel)?.files || []);
  useEffect(() => { setFile(files.find(f => f === 'design-system.html') || files[0] || ''); }, [sel, data?.current_files.length, data?.rounds.length]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!isOpen || !file) { setContent(''); return; }
    let live = true;
    fetch(api(`/api/design/file?round=${encodeURIComponent(sel)}&path=${encodeURIComponent(file)}`)).then(r => r.json()).then(j => { if (live) setContent(j.content || ''); }).catch(() => { if (live) setContent(''); });
    return () => { live = false; };
  }, [isOpen, sel, file]);

  const startRound = async () => {
    const brief = await promptDialog(t('banners.designBriefPrompt', undefined, 'Tasarımdan ne bekliyorsun? (örn. tüm ekranlar için profesyonel mockup ve ekran akışları). Boş bırakırsan genel yenileme istenir.'), '', { title: t('menu.designStart'), multiline: true });
    if (brief === null) return;
    setBusy(true);
    try {
      const r = await fetch(api('/api/design/start'), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ brief }) });
      const j = await r.json().catch(() => ({}));
      notify(r.ok ? t('banners.designQueued', { key: j.key || j.issue_id }) : (j.error || 'Error'), r.ok ? 'success' : 'error');
    } catch { notify(t('banners.serverUnreachable'), 'error'); }
    setBusy(false);
    load();
  };

  if (!isOpen) return null;
  const rounds = [...(data?.rounds || [])].reverse();
  const open = data?.unfinished || null;
  const isHtml = /\.html?$/i.test(file);

  return (
    <div className="fixed inset-0 z-[70] flex items-center justify-center p-4 bg-black/55 backdrop-blur-sm animate-fadeIn" onMouseDown={onClose}>
      <div className="bg-panel border border-line rounded-panel shadow-panel w-full max-w-5xl h-[85vh] flex flex-col overflow-hidden" onMouseDown={e => e.stopPropagation()}>
        <div className="px-4 py-3 bg-panel2 border-b border-line flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-xs font-bold text-ink font-mono uppercase tracking-wider"><Palette className="w-4 h-4 text-ac" />{t('design.title', undefined, 'Tasarım geçmişi')}</div>
          <button onClick={onClose} className="text-ink3 hover:text-ink p-1 rounded-md hover:bg-sunk transition" aria-label={t('board.close', undefined, 'Kapat')}><X className="w-4 h-4" /></button>
        </div>

        <div className="px-4 py-2 border-b border-line flex flex-wrap items-center gap-3 text-[12px]">
          {data?.can_start ? (
            <button onClick={startRound} disabled={busy} className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md bg-ac text-onac font-semibold disabled:opacity-50"><Plus className="w-3.5 h-3.5" />{t('design.newRound', undefined, 'Yeni tasarım turu')}</button>
          ) : open ? (
            <>
              <button onClick={open.status === 'BACKLOG' ? startRound : undefined} disabled={busy || open.status !== 'BACKLOG'} className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md border border-line bg-panel2 text-ink2 disabled:opacity-60">
                {open.status !== 'BACKLOG' && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                {open.status === 'BACKLOG' ? t('design.runQueued', undefined, 'Sıradaki tasarım turunu şimdi çalıştır') : t('design.running', { key: open.key }, '{key} sürüyor')}
              </button>
              <span className="text-ink3">{open.status === 'BACKLOG'
                ? t('design.queuedNote', { key: open.key }, '{key} sırada bekliyor; yeni tur açılmaz, bu tur çalıştırılır.')
                : t('design.waitNote', { key: open.key, status: open.status }, '{key} henüz bitmedi (durum: {status}); bitmesini bekle, sonra yeni tur aç.')}</span>
            </>
          ) : null}
        </div>

        <div className="flex-1 min-h-0 flex">
          <div className="w-64 shrink-0 border-r border-line overflow-y-auto p-2 space-y-1.5">
            <button onClick={() => setSel('current')} className={`w-full text-left rounded-md border px-2.5 py-2 text-[12px] ${sel === 'current' ? 'border-ac bg-sunk' : 'border-line bg-panel2 hover:border-line2'}`}>
              <div className="font-semibold text-ink">{t('design.current', undefined, 'Güncel tasarım')}</div>
              <div className="text-ink3">{t('design.fileCount', { n: data?.current_files.length || 0 }, '{n} dosya')}</div>
            </button>
            <div className="flex items-center gap-1.5 px-1 pt-2 text-[10px] font-mono uppercase tracking-wider text-ink3"><History className="w-3 h-3" />{t('design.history', undefined, 'Önceki turlar')}</div>
            {rounds.length === 0 && <div className="px-1 text-[12px] text-ink3">{t('design.noRounds', undefined, 'Henüz tasarım turu yok.')}</div>}
            {rounds.map(r => (
              <button key={r.issue_id} onClick={() => setSel(r.issue_id)} disabled={!r.files.length} title={r.title}
                className={`w-full text-left rounded-md border px-2.5 py-2 text-[12px] disabled:opacity-50 ${sel === r.issue_id ? 'border-ac bg-sunk' : 'border-line bg-panel2 hover:border-line2'}`}>
                <div className="flex items-center justify-between gap-2"><span className="font-semibold text-ink">{t('design.round', { n: r.round }, 'Tur {n}')} · {r.key}</span><span className="text-[10px] font-mono text-ink3">{r.status}</span></div>
                <div className="text-ink3 truncate">{r.brief || r.title}</div>
                <div className="text-ink3 text-[10px]">{r.snapshot_at ? new Date(r.snapshot_at).toLocaleString() : t('design.noSnapshot', undefined, 'Henüz teslim edilmedi')}</div>
              </button>
            ))}
          </div>

          <div className="flex-1 min-w-0 flex flex-col">
            <div className="px-3 py-2 border-b border-line flex flex-wrap gap-1.5">
              {files.length === 0 && <span className="text-[12px] text-ink3">{t('design.noFiles', undefined, 'Bu turda açılacak dosya yok.')}</span>}
              {files.map(f => (
                <button key={f} onClick={() => setFile(f)} className={`text-[11px] font-mono px-2 py-1 rounded-md border ${f === file ? 'border-ac bg-sunk text-ink' : 'border-line bg-panel2 text-ink2 hover:text-ink'}`}>{f}</button>
              ))}
            </div>
            <div className="flex-1 min-h-0 overflow-auto">
              {isHtml && content
                ? <iframe title={file} sandbox="" srcDoc={content} className="w-full h-full bg-white border-0" />
                : <pre className="p-4 text-xs font-mono text-ink whitespace-pre-wrap select-text">{content}</pre>}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
