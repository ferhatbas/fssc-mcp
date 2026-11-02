import React, { useCallback, useEffect, useState } from 'react';
import { Info, Play, HelpCircle } from 'lucide-react';
import { api } from '../config';
import { useI18n } from '../i18n';

interface IdleNotice { code: string; title: string; detail: string; action: 'plan_next' | 'questions' | null }

/** Çalışan koşu yokken pano boş kalmaz: ne oldu, neden, ne yapılabilir ve tek tıkla başlatma. Sunucu metni (`idle_notice`) üretir. */
export const IdleRunBanner: React.FC<{ visible: boolean; onOpenQuestions: () => void }> = ({ visible, onOpenQuestions }) => {
  const { t } = useI18n();
  const [notice, setNotice] = useState<IdleNotice | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');

  const load = useCallback(async () => {
    try {
      const j = await fetch(api('/api/sprints/board')).then(r => r.json());
      setNotice(j?.idle_notice || null);
    } catch { /* sunucu yoksa şerit gösterilmez */ }
  }, []);

  useEffect(() => {
    if (!visible) return undefined;
    load();
    const iv = setInterval(load, 5000);
    return () => clearInterval(iv);
  }, [visible, load]);

  if (!visible || !notice) return null;
  const start = async () => {
    setBusy(true);
    setErr('');
    try {
      const r = await fetch(api('/api/sprints/plan-next'), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) setErr(j?.error || t('idle.failed', undefined, 'Başlatılamadı.'));
      await load();
    } catch {
      setErr(t('idle.failed', undefined, 'Başlatılamadı.'));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="rounded-xl border border-ac/40 bg-acd/30 px-4 py-3 flex flex-wrap items-center justify-between gap-3 shrink-0" role="status" data-testid="idle-run-banner">
      <div className="flex items-start gap-2 min-w-0">
        <Info className="w-4 h-4 text-ac mt-0.5 shrink-0" />
        <div className="min-w-0">
          <div className="text-sm font-bold text-ink">{notice.title}</div>
          {notice.detail && <div className="text-xs text-ink2 mt-0.5">{notice.detail}</div>}
          {err && <div className="text-xs text-err mt-1" role="alert">{err}</div>}
        </div>
      </div>
      {notice.action === 'plan_next' && (
        <button disabled={busy} onClick={start} className="px-4 py-2 rounded-lg bg-ok text-onac font-bold text-xs flex items-center gap-1.5 disabled:opacity-50 shrink-0">
          <Play className="w-3.5 h-3.5" />{busy ? t('idle.starting', undefined, 'Başlatılıyor…') : t('idle.start', undefined, 'Sonraki sprinti başlat')}
        </button>
      )}
      {notice.action === 'questions' && (
        <button onClick={onOpenQuestions} className="px-4 py-2 rounded-lg bg-warn text-onac font-bold text-xs flex items-center gap-1.5 shrink-0">
          <HelpCircle className="w-3.5 h-3.5" />{t('idle.openQuestions', undefined, 'Soruları aç')}
        </button>
      )}
    </div>
  );
};
