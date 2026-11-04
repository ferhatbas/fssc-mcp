import React, { useCallback, useEffect, useRef, useState } from 'react';
import { MonitorPlay, Play, Square, RefreshCw, ExternalLink, FileText, PanelTop } from 'lucide-react';
import { api } from '../config';
import { promptDialog, confirmDialog } from '../lib/dialog';
import { useI18n } from '../i18n';

interface PvService {
  name: string; label: string; port: number; url: string; health: number | null; state: string; step?: string | null; error: string;
  ui?: { status: number; content_type: string; html: boolean; title: string; bytes: number } | null;
  started_at?: number | null; pid?: number | null; last_build?: { step: string; cmd: string; ok: boolean; output: string; seconds: number } | null;
}
interface PvConfig { services: { name: string; run: string; port: number; cwd: string; install: string; build: string; health_path: string }[]; test_user: Record<string, string>; mode: string; auto_refresh: boolean; notes: string }
interface HostRun { via?: string; instructions?: string; project_dir: string; up: string; down: string; logs: string; ps: string }
interface PvStatus { host_run?: HostRun | null; gaps?: string[]; configured: boolean; source: string; config: PvConfig; services: PvService[]; docker: boolean; suggestion: PvConfig | null; last_action?: { action?: string; at?: number } }

const STATE_CLS: Record<string, string> = {
  running: 'bg-okd text-ok border-ok/40', starting: 'bg-warnd text-warn border-warn/40', building: 'bg-warnd text-warn border-warn/40',
  failed: 'bg-errd text-err border-err/40', unhealthy: 'bg-errd text-err border-err/40', stopped: 'bg-sunk text-ink3 border-line',
};

/** The console of one service (polls its own log, follows the newest line like a terminal). Several of them can be open at once. */
const ServiceLog: React.FC<{ name: string }> = ({ name }) => {
  const { t } = useI18n();
  const [text, setText] = useState('');
  const ref = useRef<HTMLPreElement | null>(null);
  useEffect(() => {
    const get = () => fetch(api(`/api/preview-logs/${encodeURIComponent(name)}`)).then(r => r.json()).then(j => setText(j.log || '')).catch(() => undefined);
    get();
    const iv = setInterval(get, 1500);
    return () => clearInterval(iv);
  }, [name]);
  useEffect(() => { if (ref.current) ref.current.scrollTop = ref.current.scrollHeight; }, [text]);
  return <pre ref={ref} className="text-[11px] font-mono bg-ink text-bg rounded-lg p-3 h-72 overflow-auto whitespace-pre-wrap" aria-label={`${t('pv.console', undefined, 'Konsol')} ${name}`}>{text || t('pv.noLog', undefined, 'Henüz günlük yok.')}</pre>;
};

/** Preview environment: lets the manager try the app developed so far by hand (Start / Stop / Rebuild, addresses, status, log). */
export const PreviewPanel: React.FC = () => {
  const { t } = useI18n();
  const [st, setSt] = useState<PvStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');
  const [openLogs, setOpenLogs] = useState<string[]>([]);          // several service logs can be open at the same time
  const autoOpened = useRef<Set<string>>(new Set());
  const [portEdits, setPortEdits] = useState<Record<string, string>>({});
  const [innerName, setInnerName] = useState<string | null>(null);

  const load = useCallback(async () => {
    try { setSt(await fetch(api('/api/preview')).then(r => r.json())); } catch { /* waits if there is no server */ }
  }, []);
  useEffect(() => { load(); const iv = setInterval(load, 3000); return () => clearInterval(iv); }, [load]);
  // open the log of every service that is building/starting (once; closing it by hand keeps it closed)
  useEffect(() => {
    const busy = (st?.services || []).filter(s => (s.state === 'building' || s.state === 'starting') && !autoOpened.current.has(s.name)).map(s => s.name);
    if (busy.length) {
      busy.forEach(n => autoOpened.current.add(n));
      setOpenLogs(prev => Array.from(new Set([...prev, ...busy])));
    }
  }, [st]);
  const toggleLog = (name: string) => setOpenLogs(prev => (prev.includes(name) ? prev.filter(n => n !== name) : [...prev, name]));

  const act = async (action: string, body: Record<string, unknown> = {}) => {
    setBusy(true); setMsg('');
    try {
      const r = await fetch(api(`/api/preview/${action}`), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) setMsg(j.error || j.message || t('pv.failed', undefined, 'İşlem yapılamadı.'));
      else if (action === 'ports') setMsg(t('pv.portsDone', { n: (j.changes || []).length, id: j.devops_issue || '' }, `${(j.changes || []).length} port güncellendi; DevOps görevi: ${j.devops_issue || '-'}.`) + ((j.warnings || []).length ? ' ' + (j.warnings || []).join(' ') : ''));
      else if (j.status === 'RUN_ON_HOST' || j.status === 'NO_COMPOSE') setMsg(j.message || '');
      else if (action === 'ask-devops') setMsg(t('pv.askDevopsDone', { id: j.issue_id || '' }, `DevOps görevi açıldı (${j.issue_id || ''}); çalışan sprintte hemen sonraki adım olarak yapılacak.`));
      await load();
    } catch { setMsg(t('pv.failed', undefined, 'İşlem yapılamadı.')); } finally { setBusy(false); }
  };

  const changedPorts = st ? st.services.filter(s => portEdits[s.name] !== undefined && portEdits[s.name] !== '' && Number(portEdits[s.name]) !== s.port) : [];
  const applyPorts = async () => {
    if (!changedPorts.length) return;
    const list = changedPorts.map(s => `${s.name}: ${s.port} -> ${portEdits[s.name]}`).join(', ');
    if (!await confirmDialog(t('pv.portsConfirm', { list }, `Port değişikliği tüm projeyi etkiler (${list}). Önizleme tanımı, doğrulama/E2E adresleri güncellenir, ajanlara bağlayıcı karar olarak iletilir ve DevOps'a compose/yapılandırma görevi açılır. Devam edilsin mi?`))) return;
    await act('ports', { ports: Object.fromEntries(changedPorts.map(s => [s.name, Number(portEdits[s.name])])) });
    setPortEdits({});
  };
  if (!st) return <div className="p-8 text-center text-ink3 text-sm">{t('pv.loading', undefined, 'Yükleniyor…')}</div>;
  const anyRunning = st.services.some(s => ['running', 'starting', 'building'].includes(s.state));
  const btn = 'px-3 py-1.5 rounded-lg border text-xs font-semibold flex items-center gap-1.5 disabled:opacity-50';
  const askDevops = (
    <button disabled={busy} onClick={async () => { const note = await promptDialog(t('pv.askDevopsPrompt', undefined, 'DevOps için not (isteğe bağlı): ne eklensin ya da neye dikkat etsin? Örn. web arayüzünü de kapsa.'), ''); if (note !== null) act('ask-devops', { note }); }} className={`${btn} border-ac/40 text-ac bg-acd/40`} title={t('pv.askDevopsHint', undefined, 'DevOps görevi açılır ve çalışan sprintte geçerli adımdan hemen sonra yapılır; sprint kapanışını beklemezsin')}>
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
      {msg && <div className="text-xs text-ink2" role="alert">{msg}</div>}
      {st.host_run && (
        <div className="rounded-xl border border-line bg-panel p-3 space-y-1.5 text-xs">
          <div className="font-semibold text-ink">{t('pv.hostRun', undefined, 'Önizleme senin bilgisayarında çalışır (projenin kendi Docker ortamı)')}</div>
          <div className="text-ink3 whitespace-pre-line">{st.host_run.instructions}</div>
          {st.host_run.via === 'client' && <div className="text-ink3">{t('pv.hostViaClient', undefined, 'Bağlı bir Claude oturumu varsa komutu sizin yerinize o çalıştırır ve sonucu bildirir; yoksa komutları kendiniz çalıştırın.')}</div>}
          {([['up', t('pv.hostUp', undefined, 'Başlat / derle')], ['logs', t('pv.hostLogs', undefined, 'Günlük')], ['down', t('pv.hostDown', undefined, 'Durdur')]] as ['up' | 'logs' | 'down', string][]).map(([k, label]) => (
            <div key={k} className="flex items-center gap-2">
              <span className="w-24 shrink-0 text-ink3">{label}</span>
              <code className="flex-1 min-w-0 truncate bg-sunk rounded px-2 py-1 font-mono text-[11px] text-ink select-all" title={st.host_run![k]}>{st.host_run![k]}</code>
              <button onClick={() => { try { navigator.clipboard.writeText(st.host_run![k]); } catch { /* clipboard unavailable */ } }} className="px-2 py-1 rounded-md border border-line bg-panel2 text-ink2 hover:text-ink">{t('pv.copy', undefined, 'Kopyala')}</button>
            </div>
          ))}
        </div>
      )}
      {changedPorts.length > 0 && (
        <div className="rounded-xl border border-ac/40 bg-acd/30 p-3 flex flex-wrap items-center justify-between gap-2">
          <span className="text-xs text-ink">{t('pv.portsPending', undefined, 'Port değişikliği bekliyor: tüm projeye uygulanacak.')}</span>
          <button disabled={busy} onClick={applyPorts} className={`${btn} border-ok/40 text-ok bg-okd/40`}>{t('pv.portsApply', undefined, 'Portları uygula')}</button>
        </div>
      )}
      {st.configured && (st.gaps || []).length > 0 && (
        <div className="rounded-xl border border-warn/50 bg-warnd/30 p-4 space-y-2">
          <div className="text-sm font-bold text-ink">{t('pv.gapsTitle', undefined, 'Önizleme tanımı bazı uygulamaları kapsamıyor')}</div>
          <p className="text-xs text-ink2">{t('pv.gapsText', { apps: (st.gaps || []).join(', ') }, `Kapsanmayan: ${(st.gaps || []).join(', ')}. Bu uygulamalar önizlemede açılamaz; DevOps'tan eklemesini iste ya da not yaz.`)}</p>
          {askDevops}
        </div>
      )}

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
              <label className="text-xs font-mono text-ink3 flex items-center gap-1">:<input type="number" min={1024} max={65535} value={portEdits[s.name] ?? String(s.port)} onChange={(e) => setPortEdits(p => ({ ...p, [s.name]: e.target.value }))} className="w-20 bg-sunk border border-line rounded px-1 py-0.5 text-ink" aria-label={t('pv.port', undefined, 'Port')} /></label>
              {s.step && ['building', 'starting'].includes(s.state) && <span className="text-[11px] text-ink3">({s.step})</span>}
            </div>
            <div className="flex items-center gap-3 text-xs">
              {s.state === 'running' && <button onClick={() => setInnerName(innerName === s.name ? null : s.name)} className="text-ac flex items-center gap-1 hover:underline"><PanelTop className="w-3 h-3" />{innerName === s.name ? t('pv.innerHide', undefined, 'İç önizlemeyi kapat') : t('pv.inner', undefined, 'İç önizleme')}</button>}
              {s.state === 'running' && <a href={s.url} target="_blank" rel="noreferrer" className="text-ac flex items-center gap-1 hover:underline"><ExternalLink className="w-3 h-3" />{t('pv.newWindow', undefined, 'Yeni pencere')} · {s.url}</a>}
              <button onClick={() => toggleLog(s.name)} aria-pressed={openLogs.includes(s.name)} className={`flex items-center gap-1 ${openLogs.includes(s.name) ? 'text-ink font-semibold' : 'text-ink2 hover:text-ink'}`}><FileText className="w-3 h-3" />{t('pv.logs', undefined, 'Günlük')}</button>
            </div>
          </div>
          {s.state === 'running' && s.ui && (s.ui.html
            ? <div className="text-[11px] text-ok">{t('pv.uiOk', { title: s.ui.title || '-', code: s.ui.status }, `Web arayüzü yanıt veriyor: sayfa başlığı «${s.ui.title || '-'}» (HTTP ${s.ui.status})`)}</div>
            : <div className="text-[11px] text-warn">{t('pv.uiNone', { code: s.ui.status, type: s.ui.content_type || '-' }, `Kökte web arayüzü yok: yalnızca API/JSON yanıtı (HTTP ${s.ui.status}, ${s.ui.content_type || '-'}). Bu servis bir arayüz değil.`)}</div>)}
          {s.error && <div className="text-xs text-err font-mono whitespace-pre-wrap">{s.error}</div>}
          {innerName === s.name && s.state === 'running' && <iframe title={`${s.name}-inner`} src={s.url} className="w-full h-[480px] bg-white border border-line rounded-lg" />}
          {openLogs.includes(s.name) && <ServiceLog name={s.name} />}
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
