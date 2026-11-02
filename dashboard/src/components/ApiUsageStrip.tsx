import React, { useEffect, useState } from 'react';
import { useI18n } from '../i18n';

interface Usage {
  calls: number; tokens_in: number; tokens_out: number; reasoning?: number; rejected: number; state: string; step_order: number | null;
  last_reject?: { order: number; errors: string; output_chars: number; finish_reason?: string } | null;
}

/** Live usage during an API driver run: what it is doing, how many calls, how many tokens (against the budget), last rejection reason. Polled every 3 s. */
export const ApiUsageStrip: React.FC<{ runId: string }> = ({ runId }) => {
  const { t } = useI18n();
  const [u, setU] = useState<Usage | null>(null);
  const [budget, setBudget] = useState(0);
  const [model, setModel] = useState('');

  useEffect(() => {
    let alive = true;
    const load = () => fetch('/api/api-driver/status').then(r => r.json()).then(j => {
      if (!alive) return;
      setU(j?.usage?.[runId] || null);
      setBudget(Number(j?.token_budget) || 0);
      setModel(j?.model || '');
    }).catch(() => {});
    load();
    const id = window.setInterval(load, 3000);
    return () => { alive = false; window.clearInterval(id); };
  }, [runId]);

  if (!u) return null;
  const total = u.tokens_in + u.tokens_out;
  const pct = budget ? Math.min(100, Math.round((total / budget) * 100)) : 0;
  const fmt = (n: number) => (n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n));
  return (
    <div className="w-full basis-full text-[11px] font-mono text-ink2 border-t border-line pt-1.5 mt-1.5 space-y-1" data-testid="api-usage">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5">
        <b className="text-ink">{t('apiu.title', undefined, 'API kullanımı')}{model ? ` · ${model}` : ''}</b>
        <span>{u.state}</span>
        <span>{u.calls} {t('apiu.calls', undefined, 'çağrı')}</span>
        <span>{fmt(u.tokens_in)} {t('apiu.in', undefined, 'giriş')} / {fmt(u.tokens_out)} {t('apiu.out', undefined, 'çıkış')}</span>
        {(u.reasoning ?? 0) > 0 && <span title={t('apiu.reasoningHint', undefined, 'Görünmeyen akıl yürütme: çıkış bütçesinden yer ve ücretlenir')}>{fmt(u.reasoning!)} {t('apiu.reasoning', undefined, 'akıl yürütme')} (%{Math.round(((u.reasoning ?? 0) / Math.max(1, u.tokens_out)) * 100)})</span>}
        {u.rejected > 0 && <span className="text-warn">{u.rejected} {t('apiu.rejected', undefined, 'reddedilen')}</span>}
        {budget > 0 && <span className={pct >= 80 ? 'text-warn' : ''}>{t('apiu.budget', undefined, 'bütçe')} {fmt(total)}/{fmt(budget)} (%{pct})</span>}
      </div>
      {u.last_reject && (
        <div className="text-warn break-words">{t('apiu.lastReject', undefined, 'Son red')} (#{u.last_reject.order}, {u.last_reject.output_chars} {t('apiu.chars', undefined, 'karakter')}{u.last_reject.finish_reason === 'length' ? ', ' + t('apiu.truncated', undefined, 'çıktı kesildi') : ''}): {u.last_reject.errors}</div>
      )}
    </div>
  );
};
