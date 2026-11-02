import React, { useCallback, useEffect, useState } from 'react';
import { MonitorPlay, Play, Square, RefreshCw, ExternalLink, FileText } from 'lucide-react';
import { api } from '../config';
import { useI18n } from '../i18n';

interface PvService {
  name: string; label: string; port: number; url: string; health: number | null; state: string; step?: string | null; error: string;
  started_at?: number | null; pid?: number | null; last_build?: { step: string; cmd: string; ok: boolean; output: string; seconds: number } | null;
}
interface PvConfig { services: { name: string; run: string; port: number; cwd: string; install: string; build: string; health_path: string }[]; test_user: Record<string, string>; mode: string; auto_refresh: boolean; notes: string }
interface PvStatus { configured: boolean; source: string; config: PvConfig; services: PvService[]; docker: boolean; suggestion: PvConfig | null; last_action?: { action?: string; at?: number } }

const STATE_CLS: Record<string, string> = {
  running: 'bg-okd text-ok border-ok/40', starting: 'bg-warnd text-warn border-warn/40', building: 'bg-warnd text-warn border-warn/40',
  failed: 'bg-errd text-err border-err/40', unhealthy: 'bg-errd text-err border-err/40', stopped: 'bg-sunk text-ink3 border-line',
};

/** Önizleme ortamı: o ana kadar geliştirilen uygulamayı yönetici elle deneyebilsin (Başlat / Durdur / Yeniden derle, adresler, durum, günlük). */
export const PreviewPanel: React.FC = () => {
  const { t } = useI18n();
  const [st, setSt] = useState<PvStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');
  const [logName, setLogName] = useState<string | null>(null);
  const [logText, setLogText] = useState('');

  const load = useCallback(async () => {
    try { setSt(await fetch(api('/api/preview')).then(r => r.json())); } catch { /* sunucu yoksa bekler */ }
  }, []);
  useEffect(() => { load(); const iv = setInterval(load, 3000); return () => clearInterval(iv); }, [load]);
  useEffect(() => {
    if (!logName) return undefined;
    const get = () => fetch(api(`/api/preview-logs/${encodeURIComponent(logName)}`)).then(r => r.json()).then(j => setLogText(j.log || '')).catch(() => undefined);
    get();
    const iv = setInterval(get, 3000);
    return () => clearInterval(iv);
  }, [logName]);

  const act = async (action: string) => {
    setBusy(true); setMsg('');
    try {
      const r = await fetch(api(`/api/preview/${action}`), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) setMsg(j.error || j.message || t('pv.failed', undefined, 'İşlem yapılamadı.'));
      else if (action === 'ask-devops') setMsg(t('pv.askDevopsDone', { id: j.issue_id || '' }, `DevOps görevi açıldı (${j.issue_id || ''}); çalışan sprintte hemen sonraki adım olarak yapılacak.`));
      await load();
    } catch { setMsg(t('pv.failed', undefined, 'İşlem yapılamadı.')); } finally { setBusy(false); }
  };

  if (!st) return <div className="p-8 text-center text-ink3 text-sm">{t('pv.loading', undefined, 'Yükleniyor…')}</div>;
  const anyRunning = st.services.some(s => ['running', 'starting', 'building'].includes(s.state));
  const btn = 'px-3 py-1.5 rounded-lg border text-xs font-semibold flex items-center gap-1.5 disabled:opacity-50';
  const askDevops = (
    <button disabled={busy} onClick={() => act('ask-devops')} className={`${btn} border-ac/40 text-ac bg-acd/40`} title={t('pv.askDevopsHint', undefined, 'DevOps görevi açılır ve çalışan sprintte geçerli adımdan hemen sonra yapılır; sprint kapanışını beklemezsin')}>
      {t('pv.askDevops', undefined, 'DevOps şimdi tanımlasın')}
    </button>
  );
  return (
    <div className="flex-1 overflow-y-auto space-y-4 p-1" data-testid="preview-panel">
      <div className="rounded-xl border border-line bg-panel p-4 flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <div className="flex items-center gap-2 text-sm font-bold text-ink"><MonitorPlay className="w-4 h-4 text-ac" />{t('pv.title', undefined, 'Önizleme ortamı')}</div>
          <p className="text-xs text-ink2 mt-1 max-w-2xl">{t('pv.intro', undefined, 'O ana kadar geliştirilen uygulamayı elle deneyebileceğin, senin denetimindeki ortam. Sprint kapanışında son değişikliklerle otomatik yeniden derlenir; istediğin an "Yeniden derle" ile sprint beklemeden güncelleyebilirsin.')}</p>
          {st.configured && <p className="text-[11px] text-ink3 mt-1">{t('pv.source', { s: st.source }, `Tanım kaynağı: ${st.source}`)}{st.docker ? ` · ${t('pv.docker', undefined, 'docker compose bulundu')}` : ''}</p>}
        </div>
        {st.configured && (
          <div className="flex items-center gap-2">
            <button disabled={busy} onClick={() => act('start')} className={`${btn} border-ok/40 text-ok bg-okd/40`}><Play className="w-3.5 h-3.5" />{t('pv.start', undefined, 'Başlat')}</button>
            <button disabled={busy || !anyRunning} onClick={() => act('stop')} className={`${btn} border-err/40 text-err bg-errd/40`}><Square className="w-3.5 h-3.5" />{t('pv.stop', undefined, 'Durdur')}</button>
            {askDevops}
            <button disabled={busy} onClick={() => act('rebuild')} className={`${btn} border-ac/40 text-ac bg-acd/40`} title={t('pv.rebuildHint', undefined, 'Durdurur, kurulum/derleme adımlarını yeniden koşar ve başlatır: son değişiklikleri sprint beklemeden görürsün')}><RefreshCw className="w-3.5 h-3.5" />{t('pv.rebuild', undefined, 'Yeniden derle')}</button>
          </div>
        )}
      </div>
      {msg && <div className="text-xs text-err" role="alert">{msg}</div>}

      {!st.configured && (
        <div className="rounded-xl border border-warn/50 bg-warnd/30 p-4 space-y-2">
          <div className="text-sm font-bold text-ink">{t('pv.noConfig', undefined, 'Önizleme tanımı yok')}</div>
          <p className="text-xs text-ink2">{t('pv.noConfigHint', undefined, 'DevOps ajanı sprint kapanışında tanımı yazar. İstersen şimdi projedeki betiklerden algılanan öneriyi kaydedip hemen başlatabilirsin.')}</p>
          {st.suggestion && st.suggestion.services.length > 0 ? (
            <>
              <ul className="text-xs font-mono text-ink2 space-y-0.5">{st.suggestion.services.map(s => <li key={s.name}>{s.name} → <span className="text-ink">{s.run}</span> · :{s.port}</li>)}</ul>
              <div className="flex flex-wrap gap-2"><button disabled={busy} onClick={() => act('detect-save')} className={`${btn} border-ok/40 text-ok bg-okd/40`}>{t('pv.saveSuggestion', undefined, 'Öneriyi kaydet')}</button>{askDevops}</div>
            </>
          ) : <div className="space-y-2"><p className="text-xs text-ink3">{t('pv.nothingDetected', undefined, 'Projede çalıştırılabilir betik bulunamadı; DevOps tanımlayacak.')}</p>{askDevops}</div>}
        </div>
      )}

      {st.services.map(s => (
        <div key={s.name} className="rounded-xl border border-line bg-panel p-4 space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 min-w-0">
              <span className={`px-2 py-0.5 rounded border text-[10px] font-bold ${STATE_CLS[s.state] || STATE_CLS.stopped}`}>{t(`pv.state.${s.state}`, undefined, s.state)}</span>
              <span className="text-sm font-bold text-ink">{s.label}</span>
              <span className="text-xs font-mono text-ink3">:{s.port}</span>
              {s.step && ['building', 'starting'].includes(s.state) && <span className="text-[11px] text-ink3">({s.step})</span>}
            </div>
            <div className="flex items-center gap-3 text-xs">
              {s.state === 'running' && <a href={s.url} target="_blank" rel="noreferrer" className="text-ac flex items-center gap-1 hover:underline"><ExternalLink className="w-3 h-3" />{s.url}</a>}
              <button onClick={() => setLogName(logName === s.name ? null : s.name)} className="text-ink2 hover:text-ink flex items-center gap-1"><FileText className="w-3 h-3" />{t('pv.logs', undefined, 'Günlük')}</button>
            </div>
          </div>
          {s.error && <div className="text-xs text-err font-mono whitespace-pre-wrap">{s.error}</div>}
          {logName === s.name && <pre className="text-[11px] font-mono bg-sunk border border-line rounded-lg p-2 max-h-64 overflow-auto whitespace-pre-wrap">{logText || t('pv.noLog', undefined, 'Henüz günlük yok.')}</pre>}
        </div>
      ))}

      {st.configured && st.config.test_user && Object.keys(st.config.test_user).length > 0 && (
        <div className="rounded-xl border border-line bg-panel p-4 text-xs space-y-1">
          <div className="text-[10px] font-mono font-bold uppercase tracking-wider text-ink3">{t('pv.testUser', undefined, 'Test kullanıcısı')}</div>
          {Object.entries(st.config.test_user).map(([k, v]) => <div key={k}><span className="text-ink3">{k}: </span><span className="font-mono text-ink">{v}</span></div>)}
        </div>
      )}
    </div>
  );
};
