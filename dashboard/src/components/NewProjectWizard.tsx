import React, { useEffect, useState } from 'react';
import { FolderSearch, X, Check } from 'lucide-react';
import { FolderBrowser } from './FolderBrowser';
import { useI18n } from '../i18n';
import type { EngineSettings, LLMModelConfig } from '../types/telemetry';

type Provider = 'claude' | 'gemini' | 'meta';
type Driver = 'client' | 'api';

const PROVIDERS: { id: Provider; label: string; models: string[] }[] = [
  { id: 'claude', label: 'Claude', models: ['claude-sonnet-5-5', 'claude-fable-5-1', 'claude-opus-5-5', 'claude-haiku-5-5'] },
  { id: 'gemini', label: 'Gemini', models: ['gemini-2.5-pro', 'gemini-2.5-flash'] },
  { id: 'meta', label: 'Meta Muse', models: ['muse-spark-1.3', 'muse-wonder-1.0'] },
];

interface ApiStatus { key_present?: boolean; base_url?: string }

interface NewProjectWizardProps {
  onClose: () => void;
  onAddProject: (path: string, name?: string, layoutMode?: 'apps' | 'flat', projectLanguage?: 'tr' | 'en') =>
    Promise<{ id?: string; layout_note?: string; claude_files?: string[] } | void>;
  onUpdateModelConfig: (cfg: Partial<LLMModelConfig>, projectId?: string) => Promise<any>;
  onUpdateSettings: (updates: Partial<EngineSettings>) => Promise<any>;
  /** Note to show in the menu when creation finishes (the user clicks "Kapat") */
  onFinished: (layoutNote: string) => void;
}

/** New project wizard: 1 Project (required) → 2 AI (required) → 3 Connection summary and creation. Calls the existing endpoints in order. */
export const NewProjectWizard: React.FC<NewProjectWizardProps> = ({ onClose, onAddProject, onUpdateModelConfig, onUpdateSettings, onFinished }) => {
  const { t } = useI18n();
  const [step, setStep] = useState<1 | 2 | 3>(1);
  const [path, setPath] = useState('');
  const [name, setName] = useState('');
  const [lang, setLang] = useState<'tr' | 'en'>('en');
  const [layout, setLayout] = useState<'apps' | 'flat'>('apps');
  const [provider, setProvider] = useState<Provider>('claude');
  const [model, setModel] = useState(PROVIDERS[0].models[0]);
  const [driver, setDriver] = useState<Driver>('client');
  const [browsing, setBrowsing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [apiStatus, setApiStatus] = useState<ApiStatus | null>(null);
  const [result, setResult] = useState<{ files: string[]; note: string } | null>(null);

  useEffect(() => {
    if (driver !== 'api') return;
    let alive = true;
    fetch('/api/api-driver/status').then(r => r.json()).then(j => { if (alive) setApiStatus(j); }).catch(() => { if (alive) setApiStatus(null); });
    return () => { alive = false; };
  }, [driver]);

  const pickProvider = (p: Provider) => {
    setProvider(p);
    setModel(PROVIDERS.find(x => x.id === p)!.models[0]);
  };

  const create = async () => {
    setBusy(true);
    setError('');
    try {
      const added = await onAddProject(path.trim(), name.trim() || undefined, layout, lang);
      const pid = added && 'id' in added ? added.id : undefined;
      await onUpdateModelConfig({ provider, model_id: model }, pid);
      await onUpdateSettings({ execution_driver: driver });
      setResult({ files: (added && 'claude_files' in added && added.claude_files) || [], note: (added && 'layout_note' in added && added.layout_note) || '' });
    } catch (e: any) {
      setError(e?.message || String(e));
    } finally {
      setBusy(false);
    }
  };

  const clientNote = provider === 'meta'
    ? t('wiz.metaNote', undefined, 'Muse Code MCP sunucularını kullanıcı düzeyinde tutar: bir kez "python scripts/register_muse.py" çalıştırın, projeyi "muse --trust-workspace" ile açın (AGENTS.md okunur).')
    : provider === 'gemini'
      ? t('wiz.geminiNote', undefined, 'Gemini istemcisini bu sunucuya MCP olarak kaydedin; GEMINI.md yönergeleri okunur.')
      : t('wiz.claudeNote', undefined, 'Claude Code bu klasörde .mcp.json ile otomatik bağlanır (ilk kullanımda onay ister); Claude Desktop için scripts/register_claude_desktop.py.');

  const stepNames = [t('wiz.s1', undefined, 'Proje'), t('wiz.s2', undefined, 'Yapay zekâ'), t('wiz.s3', undefined, 'Bağlantı')];
  const radio = (on: boolean) => `flex gap-2 p-2 rounded-md border cursor-pointer ${on ? 'border-ac bg-acd/40' : 'border-line'}`;
  const input = 'w-full bg-sunk border border-line rounded-md px-2.5 py-1.5 text-ink placeholder-ink3 text-[11px] focus:outline-none focus:border-ac';

  return (
    <div className="fixed inset-0 z-[65] flex items-center justify-center p-4 bg-black/55 backdrop-blur-sm" role="dialog" aria-modal="true">
      <div className="w-full max-w-lg max-h-[90vh] overflow-y-auto rounded-panel bg-panel border border-line shadow-panel font-mono text-xs">
        <div className="px-4 py-3 border-b border-line bg-panel2 flex items-center gap-2">
          <b className="text-sm text-ink">{t('wiz.title', undefined, 'Yeni proje sihirbazı')}</b>
          <span className="ml-auto text-[10px] text-ink3">{t('wiz.step', { a: step, b: 3 }, 'Adım {a}/3')}</span>
          {!busy && <button onClick={() => (result ? onFinished(result.note) : onClose())} className="text-ink3 hover:text-ink p-1" aria-label="close"><X className="w-4 h-4" /></button>}
        </div>
        <div className="px-4 pt-3 flex gap-2 text-[10px]">
          {stepNames.map((n, i) => (
            <span key={n} className={`px-2 py-0.5 rounded-full border ${step === i + 1 ? 'border-ac text-ac bg-acd/40 font-bold' : 'border-line text-ink3'}`}>{i + 1}. {n}</span>
          ))}
        </div>

        <div className="p-4 space-y-3">
          {result ? (
            <>
              <div className="flex items-center gap-2 text-ok font-bold"><Check className="w-4 h-4" /> {t('wiz.done', undefined, 'Proje oluşturuldu')}</div>
              <div className="text-ink2">{t('wiz.doneFiles', { files: result.files.join(', ') || '—' }, 'Yazılan dosyalar: {files}')}</div>
              {result.note && <div className="p-2 rounded-md bg-warnd text-warn">{result.note}</div>}
              <div className="text-ink3">{clientNote}</div>
              <div className="flex justify-end"><button className="px-3.5 py-1.5 bg-ink text-bg font-bold rounded-md" onClick={() => onFinished(result.note)}>{t('wiz.close', undefined, 'Kapat')}</button></div>
            </>
          ) : step === 1 ? (
            <>
              <div className="flex items-center gap-2">
                <input className={input} value={path} onChange={e => setPath(e.target.value)} autoFocus
                  placeholder={t('project.switcher.pathPlaceholder', undefined, 'Dizin yolu (örn: D:\\Personal\\projects\\my_app)')} />
                <button type="button" onClick={() => setBrowsing(true)} className="px-2.5 py-1.5 rounded-md border border-line bg-panel2 text-ink2 hover:text-ink inline-flex items-center gap-1 text-[11px] shrink-0">
                  <FolderSearch className="w-3.5 h-3.5 text-ac" /> {t('config.browse', undefined, 'Gözat')}
                </button>
              </div>
              <input className={input} value={name} onChange={e => setName(e.target.value)}
                placeholder={t('project.switcher.namePlaceholder', undefined, 'Proje adı (isteğe bağlı; yoksa klasör adı)')} />
              <div className="font-bold text-ink2">{t('project.switcher.projectLanguage', undefined, 'Proje dili')}</div>
              <div className="flex gap-2">
                {(['en', 'tr'] as const).map(code => (
                  <label key={code} className={`${radio(lang === code)} items-center px-3`}>
                    <input type="radio" name="wiz-lang" checked={lang === code} onChange={() => setLang(code)} />
                    <span className="text-ink">{code === 'en' ? 'English' : 'Türkçe'}</span>
                  </label>
                ))}
              </div>
              <div className="font-bold text-ink2">{t('project.switcher.layout', undefined, 'Klasör düzeni')}</div>
              <label className={radio(layout === 'apps')}>
                <input type="radio" name="wiz-layout" checked={layout === 'apps'} onChange={() => setLayout('apps')} />
                <span><b className="text-ink">apps/ devops/ docs/ <span className="text-ac">({t('project.recommended', undefined, 'önerilir')})</span></b><br />
                  <span className="text-ink3">{t('project.switcher.appsDesc', undefined, 'Her uygulama apps/ altında ayrı klasörde (apps/backend, apps/web, apps/mobile…); Dockerfile ve CI devops/, belgeler docs/ altında. Kökte yalnızca README, CLAUDE.md gibi depo dosyaları kalır.')}</span></span>
              </label>
              <label className={radio(layout === 'flat')}>
                <input type="radio" name="wiz-layout" checked={layout === 'flat'} onChange={() => setLayout('flat')} />
                <span><b className="text-ink">{t('project.flatLayout', undefined, 'Düz düzen')}</b><br />
                  <span className="text-ink3">{t('project.switcher.flatDesc', undefined, 'Ürün kodu proje kökünde (src/, package.json…). Mevcut projeler için uygundur.')}</span></span>
              </label>
              <div className="text-[10px] text-ink3">{t('project.switcher.folderNote', undefined, 'Klasör yoksa oluşturulur; varsa içindeki kod "mevcut proje" olarak ele alınır. İçinde ürün dosyası olan klasörde apps düzeni dayatılmaz; sonradan göç planıyla geçilir.')}</div>
            </>
          ) : step === 2 ? (
            <>
              <div className="font-bold text-ink2">{t('wiz.provider', undefined, 'Sağlayıcı')}</div>
              <div className="grid grid-cols-3 gap-2">
                {PROVIDERS.map(p => (
                  <label key={p.id} className={`${radio(provider === p.id)} items-center justify-center`}>
                    <input type="radio" name="wiz-provider" checked={provider === p.id} onChange={() => pickProvider(p.id)} />
                    <b className="text-ink">{p.label}</b>
                  </label>
                ))}
              </div>
              <div className="font-bold text-ink2">{t('wiz.model', undefined, 'Model')}</div>
              <select className={input} value={model} onChange={e => setModel(e.target.value)}>
                {PROVIDERS.find(p => p.id === provider)!.models.map(m => <option key={m} value={m}>{m}</option>)}
              </select>
              <div className="font-bold text-ink2">{t('run.ms.driverHead', undefined, 'Yürütme yöntemi')}</div>
              <label className={radio(driver === 'client')}>
                <input type="radio" name="wiz-driver" checked={driver === 'client'} onChange={() => setDriver('client')} />
                <span><b className="text-ink">{t('run.ms.driver.client', undefined, 'İstemci (MCP)')}</b><br /><span className="text-ink3">{t('run.ms.driver.clientHint', undefined, 'Claude Desktop, Claude Code veya Muse Code koşuyu MCP üzerinden sürer.')}</span></span>
              </label>
              <label className={radio(driver === 'api')}>
                <input type="radio" name="wiz-driver" checked={driver === 'api'} onChange={() => setDriver('api')} />
                <span><b className="text-ink">{t('run.ms.driver.api', undefined, 'API')}</b><br /><span className="text-ink3">{t('run.ms.driver.apiHint', undefined, 'Sunucu modeli API ile kendisi çağırır; istemci gerekmez.')}</span></span>
              </label>
              {driver === 'api' && apiStatus && (
                <div className={`p-2 rounded-md ${apiStatus.key_present ? 'bg-okd text-ok' : 'bg-warnd text-warn'}`}>
                  {apiStatus.key_present ? t('run.ms.driver.keyOk', undefined, 'API anahtarı tanımlı') : t('run.ms.driver.keyMissing', undefined, 'MODEL_API_KEY tanımlı değil: koşu duraklar')}
                </div>
              )}
            </>
          ) : (
            <>
              <div className="font-bold text-ink2">{t('wiz.summary', undefined, 'Oluşturulacaklar')}</div>
              <div className="p-2 rounded-md border border-line space-y-1">
                <div><span className="text-ink3">{t('wiz.s1', undefined, 'Proje')}:</span> <b className="text-ink break-all">{name.trim() || path.trim()}</b> · {lang === 'tr' ? 'Türkçe' : 'English'} · {layout === 'apps' ? 'apps/devops/docs' : t('project.flatLayout', undefined, 'Düz düzen')}</div>
                <div><span className="text-ink3">{t('wiz.s2', undefined, 'Yapay zekâ')}:</span> <b className="text-ink">{PROVIDERS.find(p => p.id === provider)!.label} · {model}</b> · {driver === 'api' ? 'API' : t('run.ms.driver.client', undefined, 'İstemci (MCP)')}</div>
              </div>
              <div className="text-ink3">{t('wiz.willWrite', undefined, 'Proje klasörüne yazılacak: CLAUDE.md, GEMINI.md, AGENTS.md ve .mcp.json (her istemci kendi dosyasını okur).')}</div>
              <div className="text-ink2">{driver === 'api' ? t('wiz.apiNote', undefined, 'API yöntemi: istemci kurmanız gerekmez; koşuyu başlatınca sunucu adımları üretir.') : clientNote}</div>
            </>
          )}
          {error && <div className="p-2 rounded-md bg-errd text-err" role="alert">{error}</div>}
        </div>

        {!result && (
          <div className="px-4 py-3 border-t border-line flex justify-between">
            <button className="px-3 py-1.5 rounded-md border border-line text-ink2" disabled={busy} onClick={() => (step === 1 ? onClose() : setStep((step - 1) as 1 | 2))}>
              {step === 1 ? t('common.cancel', undefined, 'Vazgeç') : t('common.back', undefined, 'Geri')}
            </button>
            {step < 3 ? (
              <button className="px-3.5 py-1.5 bg-ink text-bg font-bold rounded-md disabled:opacity-40" disabled={step === 1 && !path.trim()} onClick={() => setStep((step + 1) as 2 | 3)}>
                {t('project.switcher.next', undefined, 'Devam')}
              </button>
            ) : (
              <button className="px-3.5 py-1.5 bg-ink text-bg font-bold rounded-md disabled:opacity-40" disabled={busy} onClick={create}>
                {busy ? t('wiz.creating', undefined, 'Oluşturuluyor…') : t('wiz.create', undefined, 'Projeyi oluştur')}
              </button>
            )}
          </div>
        )}
      </div>

      <FolderBrowser isOpen={browsing} initialPath={path} onClose={() => setBrowsing(false)} onSelect={p => { setPath(p); setBrowsing(false); }} />
    </div>
  );
};
