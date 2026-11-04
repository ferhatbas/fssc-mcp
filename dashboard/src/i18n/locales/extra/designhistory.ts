import type { ExtraPart } from './index';

// Tasarım geçmişi penceresi: components/DesignHistoryModal.tsx (anahtar öneki design.)
const part: ExtraPart = {
  tr: {
    'pv.hostViaClient': 'Bağlı bir Claude oturumu varsa komutu sizin yerinize o çalıştırır ve sonucu bildirir; yoksa komutları kendiniz çalıştırın.',
    'pv.hostRun': 'Önizleme senin bilgisayarında çalışır (projenin kendi Docker ortamı)', 'pv.hostRunNote': 'FS-SC bir konteynerde çalıştığı için Docker komutunu o başlatamaz. Komutu bilgisayarında (ya da bağlı Claude oturumunda) çalıştır; servisler hazır olunca bu sayfada görünür.', 'pv.hostUp': 'Başlat / derle', 'pv.hostLogs': 'Günlük', 'pv.hostDown': 'Durdur', 'pv.copy': 'Kopyala',
    'design.title': 'Tasarım geçmişi', 'design.newRound': 'Yeni tasarım turu', 'design.runQueued': 'Sıradaki tasarım turunu şimdi çalıştır', 'design.running': '{key} sürüyor',
    'design.queuedNote': '{key} sırada bekliyor; yeni tur açılmaz, bu tur çalıştırılır.', 'design.waitNote': '{key} henüz bitmedi (durum: {status}); bitmesini bekle, sonra yeni tur aç.',
    'design.current': 'Güncel tasarım', 'design.fileCount': '{n} dosya', 'design.history': 'Önceki turlar', 'design.noRounds': 'Henüz tasarım turu yok.', 'design.round': 'Tur {n}',
    'design.noSnapshot': 'Henüz teslim edilmedi', 'design.noFiles': 'Bu turda açılacak dosya yok.',
  },
  en: {
    'pv.hostViaClient': 'If a Claude session is connected it runs the command for you and reports the result; otherwise run the commands yourself.',
    'pv.hostRun': 'The preview runs on your computer (the project\'s own Docker environment)', 'pv.hostRunNote': 'FS-SC runs in a container, so it cannot start Docker itself. Run the command on your computer (or in the connected Claude session); the services show up here when they are ready.', 'pv.hostUp': 'Start / build', 'pv.hostLogs': 'Logs', 'pv.hostDown': 'Stop', 'pv.copy': 'Copy',
    'design.title': 'Design history', 'design.newRound': 'New design round', 'design.runQueued': 'Run the queued design round now', 'design.running': '{key} is running',
    'design.queuedNote': '{key} is queued; no new round is opened, this one is run.', 'design.waitNote': '{key} is not finished yet (status: {status}); wait for it, then start a new round.',
    'design.current': 'Current design', 'design.fileCount': '{n} files', 'design.history': 'Earlier rounds', 'design.noRounds': 'No design round yet.', 'design.round': 'Round {n}',
    'design.noSnapshot': 'Not delivered yet', 'design.noFiles': 'No file to open in this round.',
  },
};
export default part;
