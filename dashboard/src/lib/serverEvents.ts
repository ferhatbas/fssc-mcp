/**\n * G8: UI counterpart of the WebSocket events the server publishes.\n * - `eventGroup`: which screen an event should refresh (work plan, meetings/ADR, learning, test management).\n * - `describeEvent`: a human-readable summary to show in the notification center (or `null` = not a notification).\n * When a new event is added on the server, `tests/test_dashboard_coverage.py` checks that it is handled here or in `useTelemetryWS.ts`.\n */
import { translate } from '../i18n';
export type Severity = 'info' | 'success' | 'warn' | 'error';

export interface AppNotification {
  id: string;
  type: string;
  severity: Severity;
  title: string;
  detail?: string;
  at: string;
  read: boolean;
}

export type EventGroup = 'plan' | 'meetings' | 'learning' | 'testing';

const GROUPS: Record<string, EventGroup> = {
  BACKLOG_EXPANDED: 'plan', PLAN_GENERATED: 'plan', TASK_RESCOPED: 'plan', INTAKE_EVALUATED: 'plan', INTAKE_STARTED: 'plan', SCOPE_CHANGED: 'plan',
  ADHOC_SCHEDULED: 'plan', IMPROVEMENT_ROUND: 'plan', CARRY_OVER: 'plan', SPEC_UPLOADED: 'plan', PROJECT_DONE: 'plan', LAYOUT_MIGRATED: 'plan',
  MEETING_CLOSED: 'meetings', ADR_RECORDED: 'meetings',
  PROMPT_CHANGED: 'learning', PROMPT_ROLLED_BACK: 'learning',
  TESTING_UPDATED: 'testing',
};

/** Which screen group it refreshes (`null` if none). `SPRINT_*` and `QUESTION_*` are handled in `useTelemetryWS` via prefix handlers. */
export function eventGroup(type: string): EventGroup | null {
  return GROUPS[type] ?? null;
}

type Describe = (d: any) => { severity: Severity; title: string; detail?: string } | null;

const n = (v: unknown, fallback = '') => (v === undefined || v === null ? fallback : String(v));

const T = (key: string, params?: Record<string, string | number>, fallback?: string) => translate(`misc.ev.${key}`, params, fallback);

const DESCRIBE: Record<string, Describe> = {
  SPRINT_BLOCKED: d => ({ severity: 'error', title: T('sprintBlocked', { sprint: n(d.sprint) }, 'Sprint {sprint} durdu'), detail: n(d.detail) || n(d.reason) }),
  SPRINT_UNBLOCKED: d => ({ severity: 'success', title: T('sprintUnblocked', { sprint: n(d.sprint) }, 'Sprint {sprint} engeli kalktı') }),
  SPRINT_CLOSED: d => ({ severity: d.cancelled ? 'warn' : 'success', title: d.cancelled ? T('sprintCancelled', { sprint: n(d.sprint) }, 'Sprint {sprint} iptal edildi') : T('sprintClosed', { sprint: n(d.sprint) }, 'Sprint {sprint} kapandı') }),
  SPRINT_COMMITTED: d => ({ severity: 'info', title: T('sprintCommitted', { sprint: n(d.sprint) }, 'Sprint {sprint} taahhüt edildi'), detail: T('itemsCount', { n: (d.items || []).length }, '{n} iş') }),
  SPRINT_COMMIT_DEFAULTED: d => ({ severity: 'warn', title: T('sprintCommitDefaulted', { sprint: n(d.sprint) }, 'Sprint {sprint} taahhüdü süre dolunca varsayılanla kesinleşti'), detail: T('seconds', { n: n(d.timeout_s) }, '{n} sn') }),
  SPRINT_REVIEW_STARTED: d => ({ severity: 'info', title: T('sprintReview', { sprint: n(d.sprint) }, 'Sprint {sprint} incelemeye girdi') }),
  QUESTION_RAISED: d => ({ severity: 'warn', title: T('questionRaised', undefined, 'Yönetici sorusu bekliyor'), detail: n(d.question?.text).slice(0, 140) }),
  QUESTION_DEFAULTED: d => ({ severity: 'info', title: T('questionDefaulted', undefined, 'Soru süre dolunca önerilen cevapla kapandı'), detail: n(d.question?.text).slice(0, 140) }),
  BUDGET_WARNING: d => ({ severity: 'warn', title: T('budgetWarning', { sprint: n(d.sprint) }, 'Bütçe uyarısı (sprint {sprint})'), detail: `${n(d.metric)}: ${n(d.used)} / ${n(d.limit)}` }),
  BUDGET_EXCEEDED: d => ({ severity: 'error', title: T('budgetExceeded', undefined, 'Bütçe aşıldı'), detail: n(d.detail) || n(d.limit) }),
  STALLED: d => ({ severity: 'warn', title: T('stalled', { sprint: n(d.sprint) }, 'Sprint {sprint} ilerlemiyor'), detail: n(d.detail) }),
  AUTONOMY_STOPPED: () => ({ severity: 'error', title: T('autonomyStopped', undefined, 'Otonomi durduruldu'), detail: T('autonomyStoppedDetail', undefined, 'Otomatik çalıştırıcı ve zamanlamalar kapatıldı') }),
  PROJECT_DONE: () => ({ severity: 'success', title: T('projectDone', undefined, 'Proje tamamlandı'), detail: T('projectDoneDetail', undefined, 'Bekleyen iş kalmadı') }),
  CARRY_OVER: d => ({ severity: 'warn', title: T('carryOver', { sprint: n(d.sprint) }, 'Sprint {sprint}: iş sonraki sprinte taşındı'), detail: n(d.count ?? d.issues?.length, '') }),
  TASK_RESCOPED: d => ({ severity: 'info', title: T('taskRescoped', undefined, 'Başarısız iş yeniden kapsamlandı'), detail: T('rescopedDetail', { id: n(d.issue_id), n: n(d.split) }, '{id} → {n} parça') }),
  SCOPE_CHANGED: d => ({ severity: 'info', title: T('scopeChanged', { sprint: n(d.sprint) }, 'Sprint {sprint} kapsamı değişti') }),
  ADHOC_SCHEDULED: d => ({ severity: 'warn', title: T('adhoc', undefined, 'Acil iş sprint içine alındı'), detail: T('sprintN', { sprint: n(d.sprint) }, 'Sprint {sprint}') }),
  IMPROVEMENT_ROUND: d => ({ severity: 'warn', title: T('improvementRound', { round: n(d.round) }, 'UAT iyileştirme turu {round}'), detail: T('tasksAdded', { n: n(d.count) }, '{n} görev eklendi') }),
  MEETING_CLOSED: d => ({ severity: 'info', title: T('meetingClosed', { name: n(d.meeting?.type ?? d.meeting?.id) }, 'Toplantı kapandı: {name}'), detail: n(d.meeting?.id) }),
  ADR_RECORDED: d => ({ severity: 'info', title: T('adrRecorded', undefined, 'Karar kaydı (ADR) yazıldı'), detail: n(d.adr?.id ?? d.decision) }),
  PROMPT_CHANGED: d => ({ severity: 'info', title: T('promptChanged', { agent: n(d.change?.agent) }, 'Ajan istemi değişti: {agent}'), detail: `${n(d.change?.prev_version)} → ${n(d.change?.new_version)}` }),
  PROMPT_ROLLED_BACK: d => ({ severity: 'warn', title: T('promptRolledBack', { agent: n(d.change?.agent) }, 'Ajan istemi geri alındı: {agent}'), detail: n(d.change?.id) }),
  TECH_REQUIREMENTS_UPDATED: () => ({ severity: 'info', title: T('techUpdated', undefined, 'Teknoloji gereksinimleri güncellendi') }),
  INTAKE_STARTED: () => ({ severity: 'info', title: T('intakeStarted', undefined, 'Şartname değerlendirmesi başladı') }),
  INTAKE_EVALUATED: d => ({ severity: 'success', title: T('intakeEvaluated', undefined, 'Şartname değerlendirildi'), detail: T('newEpics', { n: n(d.created) }, '{n} yeni epik/hikâye') }),
  SPEC_UPLOADED: () => ({ severity: 'info', title: T('specUploaded', undefined, 'Şartname yüklendi') }),
  BACKLOG_EXPANDED: d => ({ severity: 'info', title: T('backlogExpanded', undefined, 'Backlog genişledi'), detail: T('tasksCount', { n: n(d.count) }, '{n} görev') }),
  PLAN_GENERATED: d => ({ severity: 'info', title: T('planGenerated', undefined, 'İş planı üretildi'), detail: T('planDetail', { tasks: n(d.tasks), stories: n(d.stories_remaining) }, '{tasks} görev, {stories} hikâye sırada') }),
  LAYOUT_MIGRATED: d => ({ severity: 'success', title: T('layoutMigrated', undefined, 'Klasör düzeni taşındı'), detail: T('movedCount', { n: n(d.moved) }, '{n} öğe') }),
};

/** Is this an event that drops into the notification center? (`null` if not) */
export function describeEvent(data: any): Omit<AppNotification, 'id' | 'at' | 'read'> | null {
  const type = String(data?.type ?? '');
  const fn = DESCRIBE[type];
  if (!fn) return null;
  const d = fn(data);
  return d ? { type, ...d } : null;
}

/** Events with no notification that intentionally only refresh the screen. */
export const REFRESH_ONLY_EVENTS = ['TESTING_UPDATED'];
