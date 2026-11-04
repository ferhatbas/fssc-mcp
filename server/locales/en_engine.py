"""İngilizce katalog: motor/sürücü katmanı (pipeline çekirdeği, MCP istemci motoru, koşu API'si, sürücü, runner, MCP etkinliği)."""
EN = {
    'somut teknoloji adı ve sürümü, ör. «Node.js 22 + Express»':
        'concrete technology name and version, e.g. «Node.js 22 + Express»',
    'başka somut teknoloji, ör. «Python 3.12 + FastAPI»':
        'another concrete technology, e.g. «Python 3.12 + FastAPI»',
    'seçeneklerden birinin AYNISI':
        'EXACTLY one of the options',
    'gerekçe: notlardaki hangi gereksinime dayanıyor':
        'reason: which requirement in the notes it rests on',
    '`decisions_needed` yöneticiye sorulamaz: ':
        '`decisions_needed` cannot be put to the manager: ',
    '## Teknoloji soruları (zorunlu kural)\n- Notlarda ADI GEÇMEYEN her teknoloji kararı için `decisions_needed` içine bir soru yaz: arka uç dili/çatısı, veritabanı, web istemcisi, kimlik doğrulama, barındırma, gerçek zamanlı katman, test araçları.\n- Her sorunun `options[]` alanı en az iki FARKLI, SOMUT teknoloji adlandırmalı (ürün/dil/çatı + sürüm). «Seçenek A», «mevcut yığını izle», «varsayılan yığın» seçenek değildir.\n- `recommended`, seçeneklerden birinin aynısı olsun; `why` notlardaki gereksinime (ölçek, performans, tutarlılık) dayansın.\n- `tech_extraction` yalnızca notlarda AYNEN geçen teknolojiler içindir: `value` içindeki her önemli sözcük `quote` içinde de geçmeli; geçmiyorsa kalemi ekleme, soru olarak sor.':
        '## Technology questions (mandatory rule)\n- For every technology decision whose NAME does not appear in the notes, write a question into `decisions_needed`: backend language/framework, database, web client, authentication, hosting, real-time layer, test tools.\n- The `options[]` of each question must name at least two DIFFERENT, CONCRETE technologies (product/language/framework + version). «Option A», «follow the existing stack», «default stack» are not options.\n- `recommended` must be identical to one of the options; `why` must rest on a requirement in the notes (scale, performance, consistency).\n- `tech_extraction` is only for technologies that appear VERBATIM in the notes: every significant word of `value` must also appear in `quote`; if it does not, do not add the item, ask it as a question.',
    '{id}: en az iki FARKLI seçenek gerekir.':
        '{id}: at least two DIFFERENT options are required.',
    '{id}: seçenekler somut bir teknolojiyi adlandırmalı (ör. «Node.js 22 + Express»); «{bad}» bir yer tutucudur.':
        '{id}: the options must name a concrete technology (e.g. «Node.js 22 + Express»); «{bad}» is a placeholder.',
    '{id}: `recommended` seçeneklerden biri olmalı.':
        '{id}: `recommended` must be one of the options.',
    "## Bu projede daha önce çözülen imaj derleme hataları (aynı hatayı yeniden yapma)":
        "## Image build failures already fixed in this project (do not make the same mistake again)",
    'İmaj derleniyor: #{n} {title}':
        'Building the images: #{n} {title}',
    'İmaj derlenemedi: ':
        'The image build failed: ',
    'docker compose bu servisin imajını derleyemedi: {line}':
        "docker compose could not build this service's image: {line}",
    'Başlatılmadı: docker compose {svc} servisinin imajını derleyemediği için hiçbir servis başlamadı (bu servisin kendi hatası yok).':
        'Not started: no service started because docker compose could not build the image of {svc} (this service has no error of its own).',
    'Hiçbir doğrulama komutu değişen dosyaları kapsamıyor: {files}':
        'No verification command covers the changed files: {files}',
    'projenin doğrulama komutunun TAMAMI (yalnızca kanıt paketinde doğrulama komutları kapsam dışıysa)':
        'the WHOLE verification command of the project (only if the evidence pack shows that the verification commands do not cover the changed files)',
    'doğrulama komutunu şu şekilde genişlet':
        'extend the verification command like this',
    'Kanıt paketinde «hiçbir doğrulama komutu değişen dosyaları kapsamıyor» yazıyorsa sebep geliştirici değil projenin doğrulama ayarıdır: bir `fix` değil, `verification` seçeneği sun (`command_key`: install | lint | build | test; `command`: o anahtarın TAM yeni komutu, kanıt paketindeki sunucunun çıkardığı komutları ve projedeki gerçek betikleri temel al). Sunucu komutu doğrular, uygular ve geliştiriciye yeni komutla yeniden teslim ettirir.':
        "If the evidence pack says «no verification command covers the changed files», the cause is not the developer but the project's verification setting: offer a `verification` option, not a `fix` (`command_key`: install | lint | build | test; `command`: the WHOLE new command for that key, based on the commands the server inferred in the evidence pack and the real scripts in the project). The server validates the command, applies it and has the developer deliver again under the new command.",
    '`verification` seçeneği için `command_key` (install | lint | build | test) ve güvenli, tam bir `command` zorunlu.':
        'A `verification` option needs a `command_key` (install | lint | build | test) and a safe, complete `command`.',
    '- Hiçbir doğrulama komutu şu değişen dosyaları kapsamıyor: {files}. Bu dosyalarda geliştirici testi nasıl yazarsa yazsın hiçbir test koşmaz; sorun geliştiricide değil projenin doğrulama ayarında.':
        "- No verification command covers these changed files: {files}. In these files no test runs however the developer writes it; the fault is not the developer's but the project's verification setting.",
    'Projenin doğrulama komutu ({key}) değiştirildi: {cmd}':
        "The project's verification command ({key}) was changed: {cmd}",
    "[FS-SC] Önizleme: {svc}: {t}":
        "[FS-SC] Preview: {svc}: {t}",
    "## Bu projede daha önce çözülen test çökmeleri (benzer belirti görürsen aynı nedeni ara)":
        "## Test crashes already fixed in this project (if you see a similar symptom, look for the same cause)",
    'Bir testte döngü ya da sızıntı oluşuyorsa hata ya testin kendisindedir ya da test ettiği kodda. İkisini de oku ve hangisi olduğuna karar ver: test yanlış kurulmuşsa (hiç bitmeyen bekleme, temizlenmeyen sahte zamanlayıcı, sonuçsuz kalan söz, yanlış girdi) testi düzelt; test doğruysa ve kod bu girdiyle hiç bitmiyorsa (çıkış koşulu eksik yineleme, büyüyen veri, temizlenmeyen dinleyici) kodu düzelt. Nedeni satırıyla göster, sonra kök nedeni düzelt; testi yalnızca yanlışsa düzelt, geçmesi için silme ya da zayıflatma.':
        'If a loop or a leak occurs in a test, the fault is either in the test itself or in the code it tests. Read both and decide which: if the test is set up wrongly (a wait that never ends, a fake timer that is never cleared, a promise that never settles, a wrong input) fix the test; if the test is right and the code never finishes with this input (a recursion without an exit condition, growing data, a listener that is never removed) fix the code. Show the cause with the line, then fix the root cause; fix the test only when it is wrong, never delete or weaken it to make it pass.',
    'Test koşusu bitmedi ({kind}): `{line}`. Test komutu uzun sürdüğü için durduruldu ya da süre sınırına takıldı; bu bir assert hatası değil, büyük olasılıkla bir döngü, takılma ya da sızıntı.':
        'The test run did not finish ({kind}): `{line}`. The test command was stopped because it ran too long, or hit the time limit; this is not an assertion failure, most likely a loop, a hang or a leak.',
    'Önce kodu yeniden değerlendir: çağrı zinciri hangi koşulda hiç bitmiyor ya da bellek büyümeye devam ediyor (sonsuz döngü, yinelemeli çağrının çıkış koşulu eksik, temizlenmeyen zamanlayıcı/dinleyici, sonuçsuz kalan söz)? Nedeni koddan göster, sonra kök nedeni düzelt; testi silme ya da zayıflatma.':
        'First re-evaluate the code: under which condition does the call chain never end or the memory keep growing (an endless loop, a recursive call without an exit condition, a timer/listener that is never cleared, a promise that never settles)? Show the cause from the code, then fix the root cause; do not delete or weaken the test.',
    'Zaman aşımı: test komutu süre sınırında bitmedi.':
        'Timeout: the test command did not finish within the time limit.',
    "Test {sec} sn'dir sürüyor; model kararı: {decision} ({reason}) bellek: {mem} MB":
        'The test has been running for {sec} s; model decision: {decision} ({reason}); memory: {mem} MB',
    'model kararı':
        'model decision',
    '\n[FS-SC] {sec} sn sonra karar gereği durduruldu: {reason}':
        '\n[FS-SC] Stopped after {sec} s by decision: {reason}',
    'Test koşusu ÇÖKTÜ ({kind}): `{line}`. Çöken işçinin yanında koşan diğer test dosyalarının «Test suite failed to run» hataları bir assert hatası değil, çökmenin yan etkisidir; bunlar başka işin kırığı ya da bu testlerin hatası sayılmamalı.':
        "The test run CRASHED ({kind}): `{line}`. The «Test suite failed to run» errors of the other test files that ran next to the dying worker are a side effect of the crash, not assertion failures; do not treat them as another item's breakage or as faults of those tests.",
    'Sunucu seçili test dosyalarını tek tek koştu (küçük bellek, süre sınırı):':
        'The server ran the selected test files one by one (small heap, time limit):',
    'Çöken ya da takılan dosya(lar): {files}. Nedeni bu dosyada (ya da yüklediği kodda: sonsuz döngü, sızan zamanlayıcı/dinleyici, kontrolsüz büyüyen veri) ara.':
        'File(s) that crash or hang: {files}. Look for the cause in this file (or the code it loads): an infinite loop, a leaking timer/listener, unboundedly growing data.',
    'Tek tek koşuda hiçbir dosya çökmedi: bellek sorunu dosyaların birlikte koşmasından (paylaşılan durum, sızıntı) kaynaklanıyor olabilir.':
        'No file crashed when run alone: the memory problem may come from the files running together (shared state, a leak).',
    'Test koşusu çöktü ({kind}); çöken dosya: {files}':
        'The test run crashed ({kind}); crashing file: {files}',
    "Şimdi teslimi yalnızca tek bir ```json bloğu ile gönder.":
        "Now send the delivery as a single ```json block only.",
    '«{text}» dosyada bulunamadı.':
        "'{text}' was not found in the file.",
    '`edits` bir liste olmalı: [{path, find, replace}].':
        '`edits` must be a list: [{path, find, replace}].',
    'Geçersiz düzenleme: {path} (var olan bir dosya yolu ve boş olmayan `find` gerekir).':
        'Invalid edit: {path} (an existing file path and a non-empty `find` are required).',
    '{path}: `find` metni dosyada {n} kez geçiyor (TAM BİR KEZ geçmeli). Daha çok çevre satırı ekleyerek benzersiz yap ya da bölümü `need_context` ile iste.':
        '{path}: the `find` text occurs {n} times in the file (it must occur EXACTLY ONCE). Make it unique with more surrounding lines, or ask for the section with `need_context`.',
    'DİKKAT: şu dosyalar bağlam sınırı yüzünden KESİK gösterildi: {files}. Görmediğin kodu varsayma ve kesik dosyayı baştan yazma. İhtiyacın olan bölümleri `need_context` ile iste (bu turda `files` ve `edits` vermeden): [{{"path": ..., "from_line": ..., "to_line": ...}}] ya da [{{"path": ..., "around": "işlevAdı", "lines": 120}}]. Kesik dosyada değişikliği `edits` ile ver: [{{"path": ..., "find": "dosyada TAM BİR KEZ geçen metin", "replace": "yeni metin"}}].':
        'WARNING: these files were shown CUT because of the context limit: {files}. Do not assume code you did not see and do not rewrite a cut file from the top. Ask for the parts you need with `need_context` (in this round, without `files` and `edits`): [{{"path": ..., "from_line": ..., "to_line": ...}}] or [{{"path": ..., "around": "functionName", "lines": 120}}]. Deliver changes to a cut file with `edits`: [{{"path": ..., "find": "text that occurs EXACTLY ONCE in the file", "replace": "new text"}}].',
    'Dosya içeriği ({path}, satır no ile): {items}':
        'File contents ({path}, with line numbers): {items}',
    'göreli/dosya/yolu (tam dosya)':
        'relative/file/path (whole file)',
    'işlevAdı':
        'functionName',
    'Kendine sor: önceki turlar neden işe yaramadı? Geliştirici gereken dosyaların hepsini TAMAMEN görebildi mi (KESİK dosya var mı)? Her düzeltme önceden geçen testleri bozuyor mu (YENİ düşenler)? Cevap «görmediği kodu yeniden yazdı» ise geliştiricinin görmesi gereken bölümleri `context_files` içinde ver (dosya yolu, satır aralığı ya da bir işlev adı çevresi; büyük dosyanın hepsini istemek gerekmez); sunucu onları bir sonraki turda gösterir.':
        "Ask yourself: why did the earlier rounds not work? Could the developer see ALL the files it needed in full (is any file CUT)? Does every fix break tests that passed before (NEW failures)? If the answer is 'it rewrote code it never saw', give the parts the developer must see in `context_files` (file path, a line range or the surroundings of a function name; asking for the whole of a big file is not necessary); the server shows them in the next round.",
    '## İstenen bölüm: {label}':
        '## Requested section: {label}',
    '## Bağlam isteme ve küçük düzenleme\n- Bir dosyanın yalnızca bir bölümünü görmen yetiyorsa ya da dosya kesik gösterildiyse, bu turda teslim yerine `need_context` ver: [{"path": ..., "from_line": ..., "to_line": ...}] ya da [{"path": ..., "around": "işlevAdı", "lines": 120}] ya da yalnızca [{"path": ...}] (tam dosya). Sunucu o bölümleri satır numarasıyla geri verir; sonra teslimi ver. Gereksiz yere isteme: gördüklerin yetiyorsa doğrudan teslim et.\n- Büyük bir dosyada küçük değişiklik için dosyanın tamamını yazma: `edits` ver ([{"path": ..., "find": "dosyada TAM BİR KEZ geçen metin", "replace": "yeni metin"}]); sunucu yeni dosyayı kendisi kurar. `find` birden çok yerde geçiyorsa çevre satırlarla benzersiz yap.':
        '## Asking for context and small edits\n- If you only need to see part of a file, or a file was shown cut, give `need_context` instead of a delivery in this round: [{"path": ..., "from_line": ..., "to_line": ...}] or [{"path": ..., "around": "functionName", "lines": 120}] or just [{"path": ...}] (whole file). The server returns those sections with line numbers; then deliver. Do not ask needlessly: if what you saw is enough, deliver directly.\n- For a small change in a big file do not write the whole file: give `edits` ([{"path": ..., "find": "text that occurs EXACTLY ONCE in the file", "replace": "new text"}]); the server builds the new file itself. If `find` occurs in several places, make it unique with surrounding lines.',
    'İstediğin bağlam aşağıda (satır numaralı). Şimdi teslimi bu bölümlere göre ver (`files` ya da `edits`); yeniden bağlam isteme.':
        'The context you asked for is below (with line numbers). Now deliver based on these sections (`files` or `edits`); do not ask for context again.',
    'dosyada TAM BİR KEZ geçen metin':
        'text that occurs EXACTLY ONCE in the file',
    'yerine yazılacak metin':
        'text to put in its place',
    'Teşhis: geliştiriciye şu dosyalar/bölümler gösterilecek: {files}':
        'Diagnosis: the developer will be shown these files/sections: {files}',
    '- {path}: modele {shown} / {size} karakter gösterildi (KESİK)':
        '- {path}: the model was shown {shown} / {size} characters (CUT)',
    '- {path}: {size} karakter, tamamı gösterildi':
        '- {path}: {size} characters, shown whole',
    'DİKKAT: şu dosyalar bağlam sınırı yüzünden KESİK gösterildi: {files}. Kesik dosyayı baştan yazma; eksik kısmı varsayma. Bu dosyalarda yalnızca gösterilen bölümü ve açıkça gerekeni değiştir, değiştiremiyorsan teslimde `questions` alanına hangi dosyanın tamamına ihtiyacın olduğunu yaz.':
        'WARNING: these files were shown CUT because of the context limit: {files}. Do not rewrite a cut file from the top and do not assume the missing part. In these files change only what you can see and what is explicitly needed; if you cannot, write in `questions` which file you need whole.',
    '- tur {n}: düşen test dosyaları: {files}':
        '- round {n}: failing test files: {files}',
    ' · önceki turda geçip bu turda YENİ düşenler: {new}':
        ' · NEW failures (passed in the round before): {new}',
    'geliştiricinin TAMAMINI görmesi gereken, kanıt paketinde KESİK görünen ya da eksik olan proje dosyaları (yoksa boş liste)':
        'project files the developer must see WHOLE: files that look CUT or missing in the evidence pack (empty list if none)',
    '## Kanıt paketi (sunucu doğruladı: kırık testi kim teslim etti, işin durumu, önceki denemeler, geliştiricinin gördüğü dosyalar)':
        "## Evidence pack (verified by the server: who delivered the broken test, the item's state, earlier attempts, the files the developer saw)",
    'Kendine sor: önceki turlar neden işe yaramadı? Geliştirici gereken dosyaların hepsini TAMAMEN görebildi mi (KESİK dosya var mı)? Her düzeltme önceden geçen testleri bozuyor mu (YENİ düşenler)? Cevap «görmediği kodu yeniden yazdı» ise ilgili dosyaları `context_files` içinde ver; sunucu onları bir sonraki turda tam gösterir.':
        "Ask yourself: why did the earlier rounds not work? Could the developer see ALL the files it needed in full (is any file CUT)? Does every fix break tests that passed before (NEW failures)? If the answer is 'it rewrote code it never saw', give those files in `context_files`; the server shows them whole in the next round.",
    '- Turlara göre düşen testler (yeni düşenler = bir önceki düzeltmenin bozduğu testler):':
        '- Failing tests per round (new failures = tests broken by the previous fix):',
    '- Geliştirici son turda şu dosyaları gördü (teslim sözleşmesi dosyanın TAMAMINI ister; kesik görülen dosyada görmediği kodu silmiş ya da yeniden yazmış olabilir):':
        '- In the last round the developer saw these files (the delivery contract asks for the WHOLE file; in a file seen cut it may have dropped or rewritten code it never saw):',
    'Teşhis: geliştiriciye şu dosyalar tam gösterilecek: {files}':
        'Diagnosis: the developer will be shown these files whole: {files}',
    "Teslim mevcut dosyadan kod siliyor ({file}: {names}); dosyanın tamamını verirken mevcut dışa aktarımları koru.":
        "The delivery removes code from an existing file ({file}: {names}); keep the existing exports when giving the whole file.",
    "{file}: şu işlevler/dışa aktarımlar yeni içerikte yok: {names}. Sana verilen kopya kesik olabilir; dosyanın TAMAMINI ver ve mevcut işlevleri koru, yalnızca ekle ya da değiştir.":
        "{file}: these functions/exports are missing from the new content: {names}. The copy you were given may be cut; give the WHOLE file and keep the existing functions, only add or change.",
    "İş zaten geçti; adım atlandı (done is done).": "The item already passed; step skipped (done is done).",
    "İş silindiği için adım atlandı.": "Step skipped because its item was deleted.",
    "Kurumsal Çok Katmanlı Servis ve Modern Arayüz Çözümü":
        "Enterprise Multi-Tier Service and Modern UI Solution",
    "Sır bulundu, hiçbir dosya yazılmadı: {file}:{line} {kind} ({preview}). Değeri ortam değişkeninden oku (os.environ / process.env); koda, belgeye ya da .env'e gerçek değer yazma.":
        "Secret found, no file was written: {file}:{line} {kind} ({preview}). Read the value from an environment variable (os.environ / process.env); never write real values into code, documents or .env.",
    "Teslimde sır (anahtar/parola) var; dosya yazılmadı: ":
        "The delivery contains a secret (key/password); no file was written: ",
    "Teslim package.json'dan mevcut betikleri siliyor ({file}: {names}); doğrulama bunlara dayanır.":
        "The delivery removes existing scripts from package.json ({file}: {names}); verification depends on them.",
    "{file}: '{names}' betikleri korunmalı; dosyanın tamamını verirken mevcut betikleri koru, yalnızca ekle ya da değiştir.":
        "{file}: the '{names}' scripts must be kept; when giving the whole file, keep the existing scripts and only add or change.",
    "Bu iş {n} kez yeniden kapsamlandı ve hâlâ takılıyor; aynı adımı tekrarlamak yerine koşu durduruldu.":
        "This work was rescoped {n} times and is still stuck; the run was stopped instead of repeating the same step.",
    "Bu iş için {n} takılma sorusu cevaplandı ve iş hâlâ takılıyor; yeni soru açılmadı, koşu durduruldu.":
        "{n} stuck-task questions were answered for this work and it is still stuck; no new question was opened and the run was stopped.",
    "[{id}] {text}":
        "[{id}] {text}",
    "Yönetici yönergesiyle düzeltme adımı eklendi ({id}).":
        "A fix step with the manager's instruction was added ({id}).",
    "Doğrulama başka işte ({other}) kırılan testte düştü; bu işin düzeltme turu harcanmadı, iş taşınacak.":
        "Verification failed on a test broken by another task ({other}); this task's fix rounds were not spent and it will be carried over.",
    "Sprint {n}: başka işin kırığı yüzünden doğrulanamadı; sprint kapanışında taşınacak.":
        "Sprint {n}: could not be verified because of another task's breakage; will be carried over at sprint close.",
    "Adım #{n} takıldı: «{title}». Yeniden kapsamlama da sonuç vermedi. {why} Nasıl ilerleyelim? (Kendi yönergenizi 'Diğer' ile yazabilirsiniz; geliştiriciye düzeltme adımı olur.)":
        "Step #{n} is stuck: «{title}». Rescoping did not work either. {why} How should we proceed? (You can write your own instruction with 'Other'; it becomes a fix step for the developer.)",
    "Geçersiz dosya yolu: {path}":
        "Invalid file path: {path}",
    "Korunan yola yazım reddedildi: {rel}":
        "Write to protected path rejected: {rel}",
    "Korunan yol (.fs-workspace/.git yazılamaz): {rel}":
        "Protected path (.fs-workspace/.git cannot be written): {rel}",
    "Proje kökü dışına yazım reddedildi: {rel}":
        "Write outside the project root rejected: {rel}",
    "Kök dışı yol: {rel}":
        "Path outside the root: {rel}",
    "Adım #{n}":
        "Step #{n}",
    "Otonom ajan çalışmaya başladı: {label}":
        "Autonomous agent started working: {label}",
    "Selamlar! '{title}' görevi üzerinde çalışmaya başladım. {thinking}":
        "Hello! I started working on the task '{title}'. {thinking}",
    "\n\n## Önceki rollerden devir notları\n":
        "\n\n## Handoff notes from previous roles\n",
    "- {frm} (adım #{n}): {message}":
        "- {frm} (step #{n}): {message}",
    "Pipeline Tamamlandı":
        "Pipeline Completed",
    "Docker/compose dosyası devops/ dışında: ":
        "Docker/compose file outside devops/: ",
    "Teslim proje klasör düzenine uymuyor: ":
        "The delivery does not comply with the project folder layout: ",
    "Koşu zaten tamamlandı.":
        "The run is already completed.",
    "Kayıtsız bağımlılık: '{dep}' ({file}) onaylı teknolojilerde ve mimarın kütüphane kaydında yok. Kullanma ya da yöneticiden onay iste (TECHNOLOGY sorusu açıldı).":
        "Unregistered dependency: '{dep}' ({file}) is not in the approved technologies or the architect's library registry. Do not use it, or ask the manager for approval (a TECHNOLOGY question was opened).",
    "[{id} · {n} karar, {m} soru]":
        "[{id} · {n} decisions, {m} questions]",
    "✓ {n} test case: {ids}{more}.":
        "✓ {n} test cases: {ids}{more}.",
    "zaten karşılanıyor: yeni dosya yok, kanıt testleri koştu":
        "already satisfied: no new files, evidence tests ran",
    "Ajan görevi mevcut kodla karşılanmış saydı; kanıt testleri: ":
        "The agent considered the task satisfied by existing code; evidence tests: ",
    "⚠ Doğrulama başarısız ({step}); düzeltme turu {n} açıldı.":
        "⚠ Verification failed ({step}); fix round {n} opened.",
    "✗ Doğrulama {step} adımında kaldı; düzeltme hakkı bitti.":
        "✗ Verification stayed at the {step} step; the fix budget is exhausted.",
    "✓ Doğrulama geçti; {n} bekleyen düzeltme adımı kaldırıldı.":
        "✓ Verification passed; {n} pending fix step(s) removed.",
    "Doğrulama geçti; {n} bekleyen düzeltme adımı kaldırıldı.":
        "Verification passed; {n} pending fix step(s) removed.",
    "Sır taraması commit'i durdurdu: ":
        "The secret scan stopped the commit: ",
    "✗ Sıkı DoD: doğrulama kapalı/çalışmadı (auto_verify); iş bitmiş sayılamaz.":
        "✗ Strict DoD: verification is off/did not run (auto_verify); the work cannot count as done.",
    "Sıkı DoD ihlali: ":
        "Strict DoD violation: ",
    "⚠ {reason}; düzeltme turu {n} açıldı.":
        "⚠ {reason}; fix round {n} opened.",
    "✗ {reason}; düzeltme hakkı bitti.":
        "✗ {reason}; the fix budget is exhausted.",
    "Tamamlandı: {title}":
        "Completed: {title}",
    "Düzeltme bekliyor: {title}":
        "Waiting for fix: {title}",
    "UAT reddedildi: {title}":
        "UAT rejected: {title}",
    "Adım #{n} el kaldırdı ('not al ve devam et' modu): {summary}":
        "Step #{n} raised a hand ('take notes and continue' mode): {summary}",
    "Adım #{n} yönetici onayı bekliyor.":
        "Step #{n} is waiting for manager approval.",
    "Kullanıcı onayı bekleniyor.":
        "Waiting for user approval.",
    "Koşu tamamlandı.":
        "The run is completed.",
    "Sonraki adım: #{n}":
        "Next step: #{n}",
    "Jira Task #{n} - Canlı Tarayıcı Doğrulama ve Ekran Yakalama":
        "Jira Task #{n} - Live Browser Verification and Screen Capture",
    "auto_verify kapalı: uygulama sunucu tarafından başlatılamaz":
        "auto_verify is off: the application cannot be started by the server",
    "verification.run ve health_url tanımlı değil (mimar/DevOps teslimi ya da model penceresi 0c)":
        "verification.run and health_url are not defined (architect/DevOps delivery or model window 0c)",
    ". Projede bulunan olası çalıştırma komutları: {hints} (model penceresi 0c → Doğrulama: run + health_url)":
        ". Possible run commands found in the project: {hints} (model window 0c → Verification: run + health_url)",
    "E2E koşamadım: {why}. Hedef uygulama tanımlanmadan 'geçti' demem.":
        "I could not run E2E: {why}. I will not say 'passed' without a defined target application.",
    "Çalıştırma komutu ve sağlık adresi tanımlanmalı (verification.run / health_url); E2E hedefsiz koşmaz.":
        "The run command and health address must be defined (verification.run / health_url); E2E does not run without a target.",
    "Uygulamayı başlatıyorum: `{run}` — sağlık adresi {health}":
        "Starting the application: `{run}` — health address {health}",
    "Uygulama ayağa kalkmadı: {error}":
        "The application did not come up: {error}",
    "Uygulama başlatılamadı; DevOps çalıştırma komutunu ve sağlık ucunu kontrol etmeli.":
        "The application could not be started; DevOps should check the run command and the health endpoint.",
    "[i] {target} kökü 404 döndü, sağlık adresi sağlıklı: arayüz yok (API-only). Genel UI duman testi uygulanamaz.":
        "[i] The root of {target} returned 404 while the health address is healthy: there is no UI (API-only). The generic UI smoke test does not apply.",
    "Uygulamanın kökünde arayüz yok; API kanıtı QA testleridir. Arayüz varsa verification.app_url verin ya da QA e2e/scenarios yazsın.":
        "The application root has no UI; the API evidence is the QA tests. If there is a UI, provide verification.app_url or let QA write e2e/scenarios.",
    "Doğrulama koşuyor: #{n} {title}":
        "Running verification: #{n} {title}",
    "Doğrulama geçti: {summary}":
        "Verification passed: {summary}",
    "Koşacak test/build komutu bulunamadı; yalnızca sözdizimi denetlendi.":
        "No test/build command to run was found; only the syntax was checked.",
    "Doğrulama kaldı ({step}). Çıktıyı inceleyip düzeltir misin?":
        "Verification failed ({step}). Could you review the output and fix it?",
    "Test/build komutlarını koşturdu":
        "Ran the test/build commands",
    "Geçtiyse SCM commit, kaldıysa düzeltme turu":
        "If it passed an SCM commit, if it failed a fix round",
    "Aynı hata imzası ({sig}) art arda iki turda görüldü; kalan düzeltme turları harcanmadı, iş yeniden kapsamlanmak üzere taşınacak.":
        "The same error signature ({sig}) was seen in two consecutive rounds; the remaining fix rounds were not spent and the work will be carried over to be re-scoped.",
    "Sprint {n}: döngü kırıcı; sprint kapanışında FIX_LIMIT ile taşınacak.":
        "Sprint {n}: loop breaker; will be carried over with FIX_LIMIT at sprint close.",
    "{n} düzeltme turu sonrasında doğrulama hâlâ başarısız; görev FAILED olarak işaretlendi.":
        "Verification still fails after {n} fix rounds; the task was marked FAILED.",
    "Sprint {n}: düzeltme limiti doldu; sprint kapanışında FIX_LIMIT ile taşınacak.":
        "Sprint {n}: fix limit reached; will be carried over with FIX_LIMIT at sprint close.",
    "Düzeltme turu {n}/{max} → {role}: {summary}":
        "Fix round {n}/{max} → {role}: {summary}",
    "Testler/build kaldı ({step}). Düzeltme turu {n} senin, kök nedeni çöz lütfen.":
        "Tests/build failed ({step}). Fix round {n} is yours; please resolve the root cause.",
    "Düzeltme bekliyor: #{n} {title}":
        "Waiting for fix: #{n} {title}",
    "Commit durduruldu: sır bulgusu ({note}). Değeri ortam değişkenine taşıyıp tekrar gönder.":
        "Commit stopped: secret finding ({note}). Move the value to an environment variable and resubmit.",
    "Commit atıldı: {hash} · {message}":
        "Commit made: {hash} · {message}",
    " (yeni depo açıldı)":
        " (new repository created)",
    "Değişiklikleri sürümledi":
        "Versioned the changes",
    "Sonraki teslimi bekliyor":
        "Waiting for the next delivery",
    "{origin} tarafından oluşturuldu ({key})":
        "Created by {origin} ({key})",
    "QA notu / önerilen çözüm: {resolution}":
        "QA note / suggested fix: {resolution}",
    "Hata giderilir ve regresyon testi eklenir":
        "The defect is fixed and a regression test is added",
    "{n} hata maddesi açtım: ":
        "I opened {n} bug items: ",
    "Bulguları Jira'ya yazdı":
        "Wrote the findings to Jira",
    "Hatalar sprint planında öncelik alır":
        "Bugs take priority in sprint planning",
    "Geçerli çıktı alınamadı ({n} deneme); adım FAILED. Son hata: {error}":
        "No valid output was obtained ({n} attempts); step FAILED. Last error: {error}",
    "Adım #{n} için geçerli bir teslim üretilemedi; yer tutucu yazmadım, adımı FAILED bıraktım.":
        "Could not produce a valid delivery for step #{n}; I did not write a placeholder and left the step FAILED.",
    "{n} geliştirme görevi çıkardım":
        "I drafted {n} development tasks",
    ", koşuya eklendi; iskeletten sonra sırayla işlenecek.":
        ", added to the run; they will be processed in order after the skeleton.",
    " (Jira backlog'una yazıldı).":
        " (written to the Jira backlog).",
    "Backlog'u Jira'ya yazdı":
        "Wrote the backlog to Jira",
    "Geliştiriciler iskeleti kurup görevleri alacak":
        "Developers will set up the skeleton and pick up the tasks",
    "{n} görev: ":
        "{n} tasks: ",
    "{n} iyileştirme sonraki sprintin adayı olarak backlog'a yazıldı.":
        "{n} improvements were written to the backlog as candidates for the next sprint.",
    "PO {n} iyileştirme istedi ama iyileştirme turu hakkı doldu ({max}); liste Jira'ya yazıldı.":
        "PO requested {n} improvements but the improvement round budget is exhausted ({max}); the list was written to Jira.",
    "UAT'de {n} eksik buldum; iyileştirme turu {round} açıldı, ardından QA ve UAT yeniden koşacak.":
        "I found {n} gaps in UAT; improvement round {round} is open, then QA and UAT will run again.",
    "İyileştirme görevlerini açtı":
        "Opened the improvement tasks",
    "Geliştiriciler eksikleri tamamlayacak":
        "Developers will complete the gaps",
    "Tur {n}/{max}: ":
        "Round {n}/{max}: ",
    "Teknoloji ve mimari kararları":
        "Technology and architecture decisions",
    "Sistem (karar kapısı)":
        "System (decision gate)",
    "Adım #{n} başlamadan önce yönetici onayı gerekiyor: {items} teknoloji kalemi ({pending} onay bekliyor, {open} açık engelleyici soru). Dosya: {file}":
        "Manager approval is required before step #{n} can start: {items} technology items ({pending} awaiting approval, {open} open blocking questions). File: {file}",
    "Not boş olamaz.":
        "The note cannot be empty.",
    "Koşu sonlanmış ({status}); not eklenemez.":
        "The run has ended ({status}); a note cannot be added.",
    "Yönetici revize istedi":
        "Manager requested a revision",
    "Yönetici müdahale etti":
        "Manager intervened",
    "Not bir sonraki adımın bağlamına eklenecek":
        "The note will be added to the next step's context",
    "Aynı adım geri bildirimle yeniden üretilecek":
        "The same step will be regenerated with the feedback",
    "REVİZE İSTEĞİ":
        "REVISION REQUEST",
    "NOT":
        "NOTE",
    "\n\n## Yönetici notları (öncelikli — bunlara uy)\n":
        "\n\n## Manager notes (priority — follow them)\n",
    "Bu adımın önceki teslimi yönetici tarafından revize için geri çevrildi. Aşağıdaki geri bildirime göre adımı yeniden üret; değişen dosyaların TAMAMINI ver.\n":
        "The previous delivery of this step was sent back by the manager for revision. Regenerate the step according to the feedback below; provide the COMPLETE content of every changed file.\n",
    "\n\n**Cevap zorunlu ({ids}):** teslim zarfının `payload.manager_replies` listesine her NOT için ":
        "\n\n**Reply required ({ids}):** for each NOTE, add ",
    "`{\"note_id\": \"N-1\", \"answer\": \"...\"}` ekle. Not bir soruysa doğrudan ve somut cevapla (bilmiyorsan ya da yapamıyorsan bunu açıkça yaz; uydurma). Talimatsa nasıl uyguladığını ya da neden uygulamadığını bir-iki cümleyle yaz. Cevap yöneticiye panoda notun altında gösterilir.":
        "`{\"note_id\": \"N-1\", \"answer\": \"...\"}` to the `payload.manager_replies` list of the delivery envelope. If the note is a question, answer directly and concretely (if you do not know or cannot do it, say so explicitly; do not make things up). If it is an instruction, say in a sentence or two how you applied it or why you did not. The reply is shown to the manager under the note on the dashboard.",
    "Revize edilecek adım yok.":
        "There is no step to revise.",
    "Revize yalnızca MCP istemcisi (Claude) koşularında vardır; şablon motoru içeriği yeniden üretmez.":
        "Revision exists only in MCP client (Claude) runs; the template engine does not regenerate content.",
    "Revize yalnızca bir adım teslimi onay beklerken istenebilir.":
        "A revision can only be requested while a step delivery is awaiting approval.",
    "'{kind}' adımları için revize desteklenmiyor; bir not bırakın ya da soruları cevaplayın.":
        "Revision is not supported for '{kind}' steps; leave a note or answer the questions.",
    "Sunucu tarafı adımlar için revize yoktur (içeriği ajan üretmedi).":
        "There is no revision for server-side steps (the agent did not produce the content).",
    "Yönetici revize istedi (adım #{n})":
        "Manager requested a revision (step #{n})",
    "; {n} backlog görevi geri alındı":
        "; {n} backlog task(s) rolled back",
    "Adım #{n} yönetici tarafından onaylandı.":
        "Step #{n} was approved by the manager.",
    "Adım #{n} için kullanıcı onayı alınamadı ({decision}); koşu durduruldu.":
        "User approval for step #{n} could not be obtained ({decision}); the run was stopped.",
    "{as_a} olarak {i_want} — {so_that}":
        "{as_a}: {i_want} — {so_that}",
    "PM notlardan üretti":
        "Produced by PM from the notes",
    " ({id} yerini alır)":
        " (replaces {id})",
    "Notları değerlendirdim: {n} yeni epik/hikâye maddesi açıldı.":
        "I evaluated the notes: {n} new epic/story item(s) opened.",
    "Görev kırılımı (devam: {n} hikâye kaldı)":
        "Task breakdown (continued: {n} stories left)",
    "ARCHITECT bu hikâye için görev üretmedi.":
        "ARCHITECT did not produce tasks for this story.",
    "{n} görev çıkardım":
        "I drafted {n} tasks",
    "; {n} hikâye sonraki adıma kaldı.":
        "; {n} stories are left for the next step.",
    "; tüm hikâyeler görevlere bölündü.":
        "; all stories have been split into tasks.",
    "Yönetici kararından türeyen görev: geçerli adımdan sonra çalışır.":
        "Task derived from a manager decision: runs after the current step.",
    "Yönetici kararını {n} göreve böldüm; geçerli adımdan sonra sırayla çalışacak.":
        "I split the manager decision into {n} tasks; they will run in order after the current step.",
    "{id} notuna cevap verdi":
        "Answered note {id}",
    "Cevap panoda notun altında görünür":
        "The reply appears under the note on the dashboard",
    "{ids} notuna adım #{n} içinde cevap verilmedi.":
        "Note(s) {ids} were not answered within step #{n}.",
    "Devir notu bıraktı":
        "Left a handoff note",
    "{target} sonraki adımda notu okuyacak":
        "{target} will read the note in the next step",
    "`{key}` komutu izin listesinde değil: `{cmd}`. Çalıştırılmasına izin verilsin mi?":
        "The command `{key}` is not on the allowlist: `{cmd}`. Should it be allowed to run?",
    "İzin ver; '{prefix}' önekini izin listesine ekle":
        "Allow; add the '{prefix}' prefix to the allowlist",
    "Reddet; komut koşmasın":
        "Reject; do not run the command",
    "Komut yalıtımı izin listesiyle çalışır (§12 madde 1); liste dışı komut yönetici kararı gerektirir. ":
        "Command isolation works with the allowlist (§12 item 1); a command outside the list requires a manager decision. ",
    "{id}: izin listesi dışı komut ({key})":
        "{id}: command outside the allowlist ({key})",
    "Teslim reddedildi: sır bulgusu ({note}). Dosya yazılmadı; değeri ortam değişkenine taşıyıp aynı adımı tekrar gönder.":
        "Delivery rejected: secret finding ({note}). No file was written; move the value to an environment variable and resubmit the same step.",
    "sır bulgusu {n}. kez tekrarlandı":
        "secret finding repeated {n} times",
    "Önerilen parça: ":
        "Suggested part: ",
    "Bu adımda `system_prompt` içindeki rolü üstlen, `user_context`'i oku ve YALNIZCA `output_contract`'ta tanımlanan JSON zarfını üret. Ardından `submit_step_result(run_id, order, result_json)` çağır. Sonuç 'WAITING_APPROVAL' ise kullanıcı dashboard'dan onaylayana kadar `wait_for_approval(run_id)` ile (gerekirse tekrar tekrar) bekle; 'NEXT' ise `get_next_step(run_id)` ile devam et; 'RUN_COMPLETE' ise bitir. Adıma başlamadan önce ne yapacağını anlatan 1-2 cümlelik kısa plan notunu `report_thinking(run_id, agent_id, text)` ile gönder. Dosyaları kendin yazma. 'PAUSED' gelirse kullanıcı duraklatmıştır: `wait_for_approval(run_id)` ile bekle, 'RESUMED' gelince `get_next_step` çağır. Koşu dinamiktir: mimari adımından sonra sunucu backlog görevlerini (kind='task'), doğrulama (test/build) kalınca düzeltme adımlarını (kind='fix', aynı order) ve PO reddinde iyileştirme turunu koşuya ekler; `submit_step_result` yanıtındaki `verification` ve `inserted_steps` alanlarına bak, toplam adım sayısı (`total_steps`) artabilir. Görev listesi: bir görev/todo aracın varsa (Claude Code: TodoWrite) koşunun her adımı için `todo_title` ile birer madde tut (yeni eklenen adımlar için de madde aç); bu adımı in_progress, submit sonrası completed işaretle — kullanıcı ilerlemeyi soldaki iş listesinden izler. Yönetici müdahalesi: `user_context` sonundaki 'Yönetici notları' bölümü öncelikli talimattır, ona uy. `wait_for_approval` 'REVISE' dönerse yönetici revize istemiştir: aynı adımı `get_next_step` ile yeniden al ve geri bildirime göre yeniden üret. KULLANICIYA SORU SORMA: sohbette 'devam edeyim mi / sürdüreyim mi / onaylıyor musun / böyle mi yapayım' diye sorma ve onay bekleme; belirsizlikte en makul varsayımla ilerle, varsayımı ve açık noktayı teslimdeki `summary` / `questions` alanına yaz (yönetici soruyu panodan cevaplar). Bir iş zaten yapılmış görünüyorsa bile adımı yine teslim et (kısa bir özetle) ve `get_next_step` ile devam et. Yalnızca `RUN_COMPLETE`, `CANCELLED`, `BLOCKED`, `WAITING_APPROVAL`, `SESSION_BOUNDARY` ya da kullanıcı duraklatması döngüyü bitirir. KRİTER METNİ: bir kabul kriterinin (AC-n) metni bağlamda yoksa kullanıcıdan isteme ve kapsam dışı bırakmayı önermeden önce `get_acceptance_criteria(ac_ids)` aracıyla sunucudan al (sunucu hikâyelerden geri kurar); araç da yoksa `get_next_step(run_id)` ile adımı yeniden çek: bağlam güncellenmiş olabilir. YENİ KÜTÜPHANE/TEKNOLOJİ: onaylı listede olmayan bir kütüphane gerekiyorsa adımı kendin durdurma ve sohbette onay isteme; işi yap ve manifesti teslime koy: sunucu bağımlılığı denetler, gerekirse yöneticiye panodan teknoloji sorusu (D-n) açar ve onay gelene kadar bekletir (sohbetteki onay FS-SC'ye işlemez, yalnızca pano onayı geçerlidir).":
        "In this step take on the role in `system_prompt`, read `user_context` and produce ONLY the JSON envelope defined in `output_contract`. Then call `submit_step_result(run_id, order, result_json)`. If the result is 'WAITING_APPROVAL', wait with `wait_for_approval(run_id)` (repeatedly if needed) until the user approves on the dashboard; if 'NEXT', continue with `get_next_step(run_id)`; if 'RUN_COMPLETE', finish. Before starting the step, send a short 1-2 sentence plan note describing what you will do with `report_thinking(run_id, agent_id, text)`. Do not write the files yourself. If 'PAUSED' arrives, the user paused the run: wait with `wait_for_approval(run_id)` and call `get_next_step` when 'RESUMED' arrives. The run is dynamic: after the architecture step the server adds backlog tasks (kind='task'), fix steps when verification (test/build) fails (kind='fix', same order) and an improvement round when PO rejects; look at the `verification` and `inserted_steps` fields of the `submit_step_result` response, the total step count (`total_steps`) may grow. Task list: if you have a task/todo tool (Claude Code: TodoWrite), keep one item per run step with `todo_title` (open items for newly added steps too); mark this step in_progress and completed after submit — the user follows progress from the task list on the left. Manager intervention: the 'Manager notes' section at the end of `user_context` is a priority instruction, follow it. If `wait_for_approval` returns 'REVISE', the manager asked for a revision: get the same step again with `get_next_step` and regenerate it according to the feedback. DO NOT ASK THE USER QUESTIONS: do not ask in the chat things like 'shall I continue / shall I proceed / do you approve / shall I do it this way' and do not wait for approval; when in doubt proceed with the most reasonable assumption and write the assumption and the open point into the `summary` / `questions` field of the delivery (the manager answers the question from the dashboard). Even if a job seems to be already done, still deliver the step (with a short summary) and continue with `get_next_step`. Only `RUN_COMPLETE`, `CANCELLED`, `BLOCKED`, `WAITING_APPROVAL`, `SESSION_BOUNDARY` or a user pause ends the loop. CRITERION TEXT: if the text of an acceptance criterion (AC-n) is missing from the context, before asking the user or suggesting to leave it out of scope, fetch it from the server with the `get_acceptance_criteria(ac_ids)` tool (the server rebuilds it from the stories); if the tool is missing too, re-fetch the step with `get_next_step(run_id)`: the context may have been updated. NEW LIBRARY/TECHNOLOGY: if you need a library that is not on the approved list, do not stop the step yourself and do not ask for approval in the chat; do the work and put the manifest in the delivery: the server audits the dependency, opens a technology question (D-n) for the manager on the dashboard if needed and holds the step until approval arrives (approval given in the chat does not reach FS-SC, only the dashboard approval is valid).",
    "koşu tamamlandı":
        "run completed",
    "yönetici onayı/cevabı bekleniyor":
        "waiting for manager approval/answer",
    "koşu duraklatıldı":
        "run paused",
    "koşu iptal edildi":
        "run cancelled",
    "Sprint durdu ({reason}): {detail}. Yönetici çözene kadar iş yok; oturumu bitir.":
        "Sprint stopped ({reason}): {detail}. There is no work until the manager resolves it; end the session.",
    "dashboard'dan sınırı artırıp sprinti sürdürmek ya da kapatmak":
        "raise the limit on the dashboard and resume or close the sprint",
    "Oturum sınırı: bu oturumu bitir; sonraki zamanlanmış çalıştırma claim_work ile taze oturumda sürdürür.":
        "Session boundary: end this session; the next scheduled run continues in a fresh session with claim_work.",
    "oturum sınırı":
        "session boundary",
    "bağımsız değerlendirme / oturum adım sınırı":
        "independent evaluation / session step limit",
    "bir şey yapmana gerek yok; sonraki çalıştırma sürdürür":
        "nothing for you to do; the next run continues",
    "Koşu iptal edildi ({reason}).":
        "The run was cancelled ({reason}).",
    "kullanıcı":
        "user",
    "Adım kullanıcı onayı bekliyor. `wait_for_approval(run_id)` çağır.":
        "The step is waiting for user approval. Call `wait_for_approval(run_id)`.",
    "Sunucu adımı #{n} tamamlandı; kullanıcı onayı bekleniyor.":
        "Server step #{n} completed; waiting for user approval.",
    "Kullanıcının teknoloji kararları bekleniyor; `wait_for_approval(run_id)` ile bekle, APPROVED gelince `get_next_step` çağır.":
        "Waiting for the user's technology decisions; wait with `wait_for_approval(run_id)` and call `get_next_step` when APPROVED arrives.",
    "Adım {n}{suffix}: {agent} — {title}":
        "Step {n}{suffix}: {agent} — {title}",
    "Koşu zaten sonlandı.":
        "The run has already ended.",
    "Önce bekleyen onay çözülmeli (`wait_for_approval`).":
        "The pending approval must be resolved first (`wait_for_approval`).",
    "Beklenen adım #{n}, gönderilen #{got}.":
        "Expected step #{n}, submitted #{got}.",
    "Sıra uyuşmuyor: şu an #{n} bekleniyor.":
        "Order mismatch: step #{n} is expected now.",
    "{n} denemede geçerli JSON alınamadı; şablon çıktısı kullanıldı. Son hata: {error}":
        "No valid JSON was obtained in {n} attempts; the template output was used. Last error: {error}",
    "Adım #{n} FAILED: {a} denemede geçerli JSON alınamadı; yer tutucu üretilmedi.":
        "Step #{n} FAILED: no valid JSON was obtained in {a} attempts; no placeholder was produced.",
    "adım #{n} FAILED":
        "step #{n} FAILED",
    "geçerli çıktı alınamadı":
        "no valid output was obtained",
    "bir şey yapmana gerek yok; koşu sonraki adımla sürer, iş sprint kapanışında taşınır":
        "nothing for you to do; the run continues with the next step, the work is carried over at sprint close",
    "Çıktı doğrulanamadı; yalnızca tek bir ```json bloğu ile tekrar gönder.":
        "The output could not be validated; resubmit with only a single ```json block.",
    "Düzeltme adımı eklendi: aynı order ile get_next_step çağır.":
        "A fix step was added: call get_next_step with the same order.",
    "Adım FAILED: {summary}":
        "Step FAILED: {summary}",
    "Koşuya {n} yeni adım eklendi (toplam {total}).":
        "{n} new step(s) were added to the run (total {total}).",
    "Sprint durdu ({reason}); yönetici çözene kadar iş yok.":
        "Sprint stopped ({reason}); there is no work until the manager resolves it.",
    "Oturum sınırı ({reason}): bu oturumu bitir; sonraki çalıştırma taze oturumla sürdürür.":
        "Session boundary ({reason}): end this session; the next run continues with a fresh session.",
    "Koşu SÜRÜYOR (sıradaki adım #{n}): kullanıcıya sormadan ve durum özeti beklemeden hemen get_next_step çağır.":
        "The run CONTINUES (next step #{n}): call get_next_step right away without asking the user and without waiting for a status summary.",
    "bir şey yapmana gerek yok":
        "nothing for you to do",
    "sınırı artırıp sprinti sürdür ya da kapat":
        "raise the limit and resume or close the sprint",
    "Koşu kullanıcı tarafından duraklatıldı; `wait_for_approval(run_id)` ile devam edilmesini bekle, RESUMED gelince `get_next_step` çağır.":
        "The run was paused by the user; wait with `wait_for_approval(run_id)` for it to continue and call `get_next_step` when RESUMED arrives.",
    "Koşu sonlandı.":
        "The run has ended.",
    "Devam edildi; `get_next_step` ile sürdür.":
        "Resumed; continue with `get_next_step`.",
    "Onay henüz verilmedi; tekrar `wait_for_approval` çağır.":
        "Approval has not been given yet; call `wait_for_approval` again.",
    "Yönetici revize istedi: aynı adımı `get_next_step` ile yeniden al ve 'Yönetici notları' bölümündeki geri bildirime göre yeniden üret.":
        "The manager requested a revision: get the same step again with `get_next_step` and regenerate it according to the feedback in the 'Manager notes' section.",
    "Koşu iptal edildi.":
        "The run was cancelled.",
    "Onaylandı; koşu tamamlandı.":
        "Approved; the run is completed.",
    "Onay alınamadı; koşu durdu.":
        "Approval could not be obtained; the run stopped.",
    "Onaylandı; `get_next_step` ile devam et.":
        "Approved; continue with `get_next_step`.",
    "Koşu bulunamadı: {id}":
        "Run not found: {id}",
    "Proje bulunamadı: {id}":
        "Project not found: {id}",
    "Bu proje için zaten bekleyen/aktif bir koşu var; aynı koşu döndürüldü.":
        "There is already a pending/active run for this project; the same run was returned.",
    "Bilinmeyen motor: {engine}":
        "Unknown engine: {engine}",
    "Seçime uyan Jira maddesi bulunamadı.":
        "No Jira item matching the selection was found.",
    "Şablon motoru koşuyu başlattı.":
        "The template engine started the run.",
    "Koşu kuyruğa alındı; MCP istemcisi (Claude Desktop) `get_next_step` çağırınca başlar.":
        "The run was queued; it starts when the MCP client (Claude Desktop) calls `get_next_step`.",
    "UYARI: sprint kipi açık; sabit adım listesiyle başlatılan bu koşu sprint akışını (yükleme → plan → taahhüt) atlar.":
        "WARNING: sprint mode is on; this run started with a fixed step list skips the sprint flow (intake → plan → commitment).",
    "Bu proje için zaten bekleyen/aktif bir koşu var; yeni yükleme bekleyen değerlendirmeye eklendi.":
        "There is already a pending/active run for this project; the new upload was added to the pending evaluation.",
    "Şablon motoru sprint koşusunu başlattı.":
        "The template engine started the sprint run.",
    "Sprint koşusu kuyruğa alındı; MCP istemcisi `get_next_step` çağırınca başlar.":
        "The sprint run was queued; it starts when the MCP client calls `get_next_step`.",
    "Engelleyici soru (TECHNOLOGY/EXTERNAL_ACTION) MCP aracıyla cevaplanamaz; yönetici dashboard'dan cevaplar.":
        "A blocking question (TECHNOLOGY/EXTERNAL_ACTION) cannot be answered with an MCP tool; the manager answers it on the dashboard.",
    "Not kasaya eklendi (sprint kipi kapalı: iş otomatik başlamaz).":
        "The note was added to the vault (sprint mode is off: work does not start automatically).",
    "Not kasaya eklendi; süren sprintte acil girdi (adhoc) toplantısı açıldı: başlamamış işler yer değiştirebilir.":
        "The note was added to the vault; an urgent input (adhoc) meeting was opened in the running sprint: unstarted work may be swapped.",
    "Not kasaya eklendi; değerlendirme kuyruğa alındı.":
        "The note was added to the vault; the evaluation was queued.",
    " Backlog'a iş açıldı: {key} ({title}) → {mode}.":
        " A backlog item was opened: {key} ({title}) → {mode}.",
    "sıradaki planlama":
        "next planning",
    " Benzer açık iş zaten var: {key}.":
        " A similar open item already exists: {key}.",
    "Bu koşu şablon motoru tarafından yürütülüyor; adım çekilemez.":
        "This run is executed by the template engine; steps cannot be pulled.",
    "Bu koşu şablon motoru tarafından yürütülüyor.":
        "This run is executed by the template engine.",
    "doğrulama {v}":
        "verification {v}",
    "Şablon motoru koşusu.":
        "Template engine run.",
    "Müzakere oturumu bulunamadı: {id}":
        "Deliberation session not found: {id}",
    "Yönetici revize istedi: geri bildirimi oku, aynı oturumda `deliberation_turn` ile yeni turlar ekle ve `close_deliberation` ile yeniden öneri sun.":
        "The manager requested a revision: read the feedback, add new turns in the same session with `deliberation_turn` and submit a new proposal with `close_deliberation`.",
    "Müzakere henüz kapatılmadı.":
        "The deliberation has not been closed yet.",
    "Yönetici henüz karar vermedi (onay / revize); tekrar `wait_for_approval` çağır.":
        "The manager has not decided yet (approve / revise); call `wait_for_approval` again.",
    "Yönetici onayladı: {plan}. Adım 2'de bu planı kullan.":
        "The manager approved: {plan}. Use this plan in step 2.",
    "Koşu zaten sonlanmış: {status}":
        "The run has already ended: {status}",
    "Koşu {run} canlandırıldı (adım {done}/{total}); yeni koşu kurulmadı. Sunucu iş itmez: adımları bir Claude oturumu çekene kadar ilerlemez. ":
        "Run {run} was revived (step {done}/{total}); no new run was created. The server does not push work: steps do not advance until a Claude session pulls them. ",
    "Claude'a şunu yaz: \"{p} projesi için pipeline'ı çalıştır (kaldığı yerden: {r})\". Baştan başlamak için force_new=true.":
        "Tell Claude: \"Run the pipeline for project {p} (resume from: {r})\". Use force_new=true to start over.",
    "Baştan başlatma {run} koşusunun ilerlemesini ({done}/{total} adım) çöpe atar. Bu yalnızca panoda, proje adı yazılarak onaylanır; kaldığı yerden sürdürmek için force_new kullanmayın.":
        "Starting over would discard the progress of run {run} ({done}/{total} steps). This is confirmed only on the dashboard by typing the project name; do not use force_new to resume.",
    "Onay için proje adını aynen yazın.":
        "Type the project name exactly to confirm.",
    "Koşu zaten sonlanmış.":
        "The run has already ended.",
    "Her katılımcı için sırayla `deliberation_turn(session_id, agent_id, message, sentiment)` çağır (sentiment: PROPOSAL | CRITIQUE | AGREE | CONSENSUS). ARCHITECT turunda 2-3 alternatif mimari planı kısaca karşılaştır. Son PM turunda konsensüsü açıkla ve `close_deliberation(session_id, consensus_json)` çağır; consensus_json: {\"chosen_plan\": str, \"decision\": \"APPROVED_BY_CONSENSUS\", \"agreed_stack\": [..]}.":
        "For each participant, call `deliberation_turn(session_id, agent_id, message, sentiment)` in order (sentiment: PROPOSAL | CRITIQUE | AGREE | CONSENSUS). In the ARCHITECT turn, briefly compare 2-3 alternative architecture plans. In the last PM turn, explain the consensus and call `close_deliberation(session_id, consensus_json)`; consensus_json: {\"chosen_plan\": str, \"decision\": \"APPROVED_BY_CONSENSUS\", \"agreed_stack\": [..]}.",
    "Kararı rol bazlı görevlere böl ({ref}): {plan}":
        "Split the decision into role-based tasks ({ref}): {plan}",
    "Yönetici onaylı karar {ref}: {plan}.":
        "Manager-approved decision {ref}: {plan}.",
    " Yığın: {stack}.":
        " Stack: {stack}.",
    " Özet: {summary}":
        " Summary: {summary}",
    " Bu kararı uygulanabilir backlog görevlerine böl: her görev tek bir role (BACKEND_DEV, FRONTEND_DEV, DEVOPS, QA) ait, kabul kriterli ve bağımlılığı belirtilmiş olsun; arayüz gerektiren her iş FRONTEND_DEV'e verilsin. Yığına ve onaylı teknoloji kararlarına uy, yeni kütüphane önerme. Tutanak: müzakere belgeleri.":
        " Split this decision into actionable backlog tasks: each task belongs to a single role (BACKEND_DEV, FRONTEND_DEV, DEVOPS, QA), has acceptance criteria and states its dependencies; every job that needs a UI goes to FRONTEND_DEV. Follow the stack and the approved technology decisions, do not propose new libraries. Minutes: deliberation documents.",
    "Karar, rol bazlı backlog görevlerine bölünür (backend, frontend, devops, test)":
        "The decision is split into role-based backlog tasks (backend, frontend, devops, test)",
    "Her görevin rolü, kabul kriterleri ve bağımlılığı vardır":
        "Every task has a role, acceptance criteria and dependencies",
    "Görevler onaylı yığına uygundur":
        "Tasks conform to the approved stack",
    "Yalnızca yönetici onaylı karar bölünebilir.":
        "Only a manager-approved decision can be split.",
    "Görev açılamadı (sprint kipi kapalı ya da metin geçersiz).":
        "The task could not be opened (sprint mode is off or the text is invalid).",
    "Öneri yöneticiye sunuldu: nihai karar yöneticinindir. `wait_for_approval(run_id=<session_id>)` ile bekle; 'REVISE' gelirse geri bildirimle yeni turlar ekleyip yeniden kapat, 'APPROVED' gelirse onaylanan planla devam et.":
        "The proposal was presented to the manager: the final decision is the manager's. Wait with `wait_for_approval(run_id=<session_id>)`; if 'REVISE' arrives, add new turns with the feedback and close again, if 'APPROVED' arrives, continue with the approved plan.",
    "Pipeline beklenmedik bir hatayla durdu: {error}":
        "The pipeline stopped with an unexpected error: {error}",
    "Koşu kopunca ilerletecek zamanlanmış görev görünmüyor: get_runner_schedule çağır; zamanlanmış görev araçların varsa task_prompt metniyle `{task}` görevini {minutes} dk aralıkla (cron {cron}) kur.":
        "No scheduled task that would advance the run when it drops is visible: call get_runner_schedule; if you have scheduled-task tools, create the task `{task}` with the task_prompt text at an interval of {minutes} min (cron {cron}).",
    "Görev {used} token harcadı (sınır {limit}); sprint kapanışında TOKEN_LIMIT ile yeniden kapsamlanmak üzere taşınacak.":
        "The task spent {used} tokens (limit {limit}); it will be carried over at sprint close with TOKEN_LIMIT to be re-scoped.",
    "Sprint {n} durdu ({reason}): {detail}":
        "Sprint {n} stopped ({reason}): {detail}",
    "Bütçe uyarısı: {key} {used}/{limit} (%{pct}). İş sürüyor.":
        "Budget warning: {key} {used}/{limit} (%{pct}). Work continues.",
    "token {used}/{limit}":
        "tokens {used}/{limit}",
    "etkin süre {used}/{limit} dk":
        "active time {used}/{limit} min",
    "adım {used}/{limit}":
        "steps {used}/{limit}",
    "art arda başarısız adım {used}/{limit}":
        "consecutive failed steps {used}/{limit}",
    "art arda {n} adımda ilerleme yok (sınır {limit})":
        "no progress in {n} consecutive steps (limit {limit})",
    "Sprint {n} BLOCKED değil.":
        "Sprint {n} is not BLOCKED.",
    "Engelleyici soru açık: önce soruyu cevaplayın (POST /api/questions/{id}/answer).":
        "A blocking question is open: answer it first (POST /api/questions/{id}/answer).",
    "Sınır hâlâ aşılıyor: önce autonomy.budget değerini artırın.":
        "The limit is still exceeded: raise autonomy.budget first.",
    "Sprint {n} zaten {status}.":
        "Sprint {n} is already {status}.",
    "Sprint {n} yönetici tarafından kapatıldı.":
        "Sprint {n} was closed by the manager.",
    "`verification.test` tanımlı (yoksa doğrulama SKIPPED olur ve hiçbir şey denetlenmez)":
        "`verification.test` is defined (otherwise verification is SKIPPED and nothing is checked)",
    "Model penceresi 0c → Doğrulama komutları → Test (ya da mimar adım 2'de önerir)":
        "Model window 0c → Verification commands → Test (or the architect proposes it in step 2)",
    "Sürücü hazır: Claude Desktop runner görevi güncel (§9.3) ya da otomatik runner açık ve Claude Code CLI kurulu (G3)":
        "Driver ready: the Claude Desktop runner task is up to date (§9.3) or the automatic runner is on and the Claude Code CLI is installed (G3)",
    "Claude paneli → Başlat & Bağlan → Otomatik runner (CLI gerekir) ya da Desktop zamanlanmış görevi (scripts\\fssc.ps1 runner prompt)":
        "Claude panel → Start & Connect → Automatic runner (requires the CLI) or the Desktop scheduled task (scripts\\fssc.ps1 runner prompt)",
    "Komut yalıtımı açık: sandbox.mode=container, sandbox.command_policy=allowlist ve Docker kullanılabilir (§12 madde 1)":
        "Command isolation is on: sandbox.mode=container, sandbox.command_policy=allowlist and Docker is available (§12 item 1)",
    "Model penceresi 0d → kip = container, politika = izin listesi":
        "Model window 0d → mode = container, policy = allowlist",
    "Docker Desktop'ı başlat; ":
        "Start Docker Desktop; ",
    "Bütçeler tanımlı (§3.5)":
        "Budgets are defined (§3.5)",
    "POST /api/settings/autonomy {budget: {max_sprints, max_tokens_per_sprint, ...}} (hepsi > 0)":
        "POST /api/settings/autonomy {budget: {max_sprints, max_tokens_per_sprint, ...}} (all > 0)",
    "Hedef proje kendi git deposunda, başka bir deponun altında değil":
        "The target project is in its own git repository, not under another repository",
    "Proje klasöründe `git init` (SCM ajanı ilk commit'te kendisi açar); üst klasörlerde başka bir .git olmamalı":
        "Run `git init` in the project folder (the SCM agent opens it on the first commit); there must be no other .git in the parent folders",
    "Bilinmeyen seviye: {level}":
        "Unknown level: {level}",
    "L3 reddedildi; eksik ön koşullar: ":
        "L3 rejected; missing preconditions: ",
    "Ürün tamamlandı; yapılacak iş yok.":
        "The product is complete; there is nothing to do.",
    "Zamanlanmış görevi duraklatabilirsin; kasaya yeni not yüklenirse proje yeniden başlar.":
        "You can pause the scheduled task; the project restarts when a new note is uploaded to the vault.",
    "Proje bütçe sınırı nedeniyle duraklatıldı (özet rapor hazır).":
        "The project was paused because of the budget limit (summary report is ready).",
    "Yönetici sınırı artırıp projeyi sürdürene kadar zamanlanmış görevi duraklatabilirsin.":
        "You can pause the scheduled task until the manager raises the limit and resumes the project.",
    "Yönetici dashboard'dan çözmeli (soruyu cevaplamak, sınırı artırıp sprinti sürdürmek ya da sprinti kapatmak).":
        "The manager must resolve it on the dashboard (answer the question, raise the limit and resume the sprint, or close the sprint).",
    "Bekleyen iş yok.":
        "There is no pending work.",
    "Kasaya not yüklenince ya da yönetici sıradaki sprinti başlatınca iş oluşur.":
        "Work appears when a note is uploaded to the vault or the manager starts the next sprint.",
    "Etkin koşu ({id}) şablon motoruyla yürüyor; çekilemez.":
        "The active run ({id}) is executed by the template engine; it cannot be pulled.",
    "Koşu duraklatıldı ({reason}).":
        "The run was paused ({reason}).",
    "Dashboard'dan devam ettir.":
        "Resume it from the dashboard.",
    "Yönetici onayı/cevabı bekleniyor ({gate}).":
        "Waiting for manager approval/answer ({gate}).",
    "Dashboard'dan onayla ya da soruyu cevapla.":
        "Approve or answer the question on the dashboard.",
    "Bu proje için başka bir runner oturumu çalışıyor (kira geçerli).":
        "Another runner session is working for this project (the lease is valid).",
    "Koşu {id} üstlenildi; get_next_step ile sürdür.":
        "Run {id} was claimed; continue with get_next_step.",
    "# QA Standalone Test Raporu":
        "# QA Standalone Test Report",
    "- **Tarih**: {date}":
        "- **Date**: {date}",
    "- **Hedef URL**: {url}":
        "- **Target URL**: {url}",
    "- **Test Profili**: {user} (Rol: {role})":
        "- **Test profile**: {user} (Role: {role})",
    "- **Doğrulama paketi**: {status} — {summary}":
        "- **Verification suite**: {status} — {summary}",
    "| Adım | Komut | Durum | Çıkış kodu | Süre |":
        "| Step | Command | Status | Exit code | Duration |",
    "| {name} | `{cmd}` | {status} | {code} | {dur} sn |":
        "| {name} | `{cmd}` | {status} | {code} | {dur} s |",
    "| — | (doğrulama komutu tanımlı değil; model penceresi 0c'den girin) | SKIPPED | — | — |":
        "| — | (no verification command defined; enter it in model window 0c) | SKIPPED | — | — |",
    "## Başarısız adım: {step}":
        "## Failed step: {step}",
    "- **E2E Durumu**: Playwright Chromium testine devredildi (sonuç ayrı raporda, uydurulmaz)":
        "- **E2E status**: Delegated to the Playwright Chromium test (result in a separate report, not made up)",
    "Standart Kullanıcı":
        "Standard User",
    "Bağımsız QA ve Canlı Tarayıcı E2E Test Koşusu":
        "Standalone QA and Live Browser E2E Test Run",
    "Test Süiti Koşusu: {user} ({role})":
        "Test Suite Run: {user} ({role})",
    "Hedef: {url} | Senaryo: {scenario}":
        "Target: {url} | Scenario: {scenario}",
    "Lead QA doğrulama paketi geçti ({summary}). Gerçek tarayıcı testi başlatılıyor ({user}).":
        "The Lead QA verification suite passed ({summary}). Starting the real browser test ({user}).",
    "Lead QA doğrulama paketi {status}: {summary}. E2E yine koşar; madde DONE sayılmaz.":
        "The Lead QA verification suite {status}: {summary}. E2E still runs; the item does not count as DONE.",
    "Test Süiti Tamamlandı: {user}":
        "Test Suite Completed: {user}",
    "Test Süiti Başarısız: {user}":
        "Test Suite Failed: {user}",
    "QA doğrulama paketi ve E2E tarayıcı testi geçti. Rapor: {id}":
        "The QA verification suite and the E2E browser test passed. Report: {id}",
    "QA doğrulama: {qa} · E2E: {e2e}. Rapor: {id}":
        "QA verification: {qa} · E2E: {e2e}. Report: {id}",
    "FS-SC yazılım şirketi pipeline'ını çalıştır. Proje: {project} — Adımlar: {steps}.\n\nDöngü:\n0. Bir görev/todo aracın varsa (Claude Code: TodoWrite) koşunun adımları için birer madde aç (\"Adım N: AJAN — başlık\"); her adımı başlarken in_progress, submit sonrası completed yap.\n   Koşu dinamiktir: sunucu mimari adımından sonra backlog görevlerini, doğrulama kalınca düzeltme adımlarını ve PO reddinde iyileştirme turunu ekler —\n   `submit_step_result` yanıtındaki `inserted_steps`/`total_steps` artınca yeni maddeler aç.\n1. `start_pipeline_run(project_id=\"{project_id}\", steps=[{steps_list}])` çağır (boş liste = 1-10 tamamı). run_id'yi sakla.\n2. `get_next_step(run_id)` çağır (`progress`, `kind`, `todo_title` alanları görev listesi içindir).\n   - status == \"STEP\": `system_prompt` içindeki rolü üstlen, `user_context`'i oku; önce `report_thinking(run_id, agent_id, \"<ne yapacağını anlatan 1-2 cümlelik plan notu>\")` gönder;\n     sonra YALNIZCA `output_contract`'taki JSON zarfını üret ve `submit_step_result(run_id, order, result_json)` çağır.\n     kind == \"task\": mimarın backlog görevi — kabul kriterlerini karşılayan kodu ve testlerini yaz. kind == \"fix\": aynı görevin düzeltme turu —\n     `user_context`'teki başarısız test/build çıktısını kök nedeninden çöz, testleri zayıflatma.\n   - status == \"WAITING_APPROVAL\": kullanıcı dashboard'dan onaylayana kadar `wait_for_approval(run_id)` çağır (STILL_WAITING geldikçe tekrar).\n   - status == \"RUN_COMPLETE\" veya \"CANCELLED\": döngüyü bitir ve kısa bir özet ver.\n3. `submit_step_result` sonucu:\n   - \"REJECTED\": `validation_errors`'a göre JSON'u düzelt ve aynı order ile tekrar gönder.\n   - \"NEXT\": 2. adıma dön (`verification` alanı sunucunun test/build sonucudur; `fix_requested` true ise sıradaki adım aynı order'ın düzeltmesidir).\n     \"WAITING_APPROVAL\": onay bekle. \"RUN_COMPLETE\": bitir.\nKurallar: Dosyaları kendin yazma (içerikleri payload.files içinde TAM ver, parça değil); zarf dışında metin üretme; her adımda ajanın rolüne sadık kal;\nteknoloji kararlarına uy; kullanıcıya yalnızca adım geçişlerinde tek satırlık durum bildir (doğrulama sonucu ve commit varsa onu da söyle).":
        "Run the FS-SC software company pipeline. Project: {project} — Steps: {steps}.\n\nLoop:\n0. If you have a task/todo tool (Claude Code: TodoWrite), open one item per run step (\"Step N: AGENT — title\"); mark each step in_progress when it starts and completed after submit.\n   The run is dynamic: after the architecture step the server adds backlog tasks, fix steps when verification fails and an improvement round when PO rejects —\n   open new items when `inserted_steps`/`total_steps` in the `submit_step_result` response grow.\n1. Call `start_pipeline_run(project_id=\"{project_id}\", steps=[{steps_list}])` (empty list = all of 1-10). Keep the run_id.\n2. Call `get_next_step(run_id)` (the `progress`, `kind`, `todo_title` fields are for the task list).\n   - status == \"STEP\": take on the role in `system_prompt`, read `user_context`; first send `report_thinking(run_id, agent_id, \"<1-2 sentence plan note describing what you will do>\")`;\n     then produce ONLY the JSON envelope in `output_contract` and call `submit_step_result(run_id, order, result_json)`.\n     kind == \"task\": the architect's backlog task — write the code that meets the acceptance criteria and its tests. kind == \"fix\": the fix round of the same task —\n     resolve the failing test/build output in `user_context` at its root cause, do not weaken the tests.\n   - status == \"WAITING_APPROVAL\": call `wait_for_approval(run_id)` until the user approves on the dashboard (repeat while STILL_WAITING arrives).\n   - status == \"RUN_COMPLETE\" or \"CANCELLED\": end the loop and give a short summary.\n3. Result of `submit_step_result`:\n   - \"REJECTED\": fix the JSON according to `validation_errors` and resubmit with the same order.\n   - \"NEXT\": go back to step 2 (the `verification` field is the server's test/build result; if `fix_requested` is true the next step is the fix of the same order).\n     \"WAITING_APPROVAL\": wait for approval. \"RUN_COMPLETE\": finish.\nRules: Do not write the files yourself (give the contents FULLY in payload.files, not fragments); do not produce text outside the envelope; stay faithful to the agent's role in every step;\nfollow the technology decisions; report status to the user in a single line only at step transitions (also mention the verification result and the commit if any).",
    "(dashboard'daki aktif proje)":
        "(the active project on the dashboard)",
    "Etkin koşu yok":
        "No active run",
    "Claude'da 'pipeline'ı çalıştır' dersen ya da dashboard'dan koşu başlatırsan iş başlar.":
        "If you tell Claude 'run the pipeline' or start a run from the dashboard, work starts.",
    "Claude bekleniyor (koşu terk edilmiş görünüyor)":
        "Waiting for Claude (the run looks abandoned)",
    "Sunucu yeniden başladı ya da Claude uzun süredir çağrı yapmadı. Claude bir sonraki çağrısında koşu kaldığı yerden sürer.":
        "The server restarted or Claude has not made a call for a long time. On Claude's next call the run continues where it left off.",
    "Koşu {status}":
        "Run {status}",
    "Şablon motoru çalışıyor (Claude devrede değil)":
        "The template engine is running (Claude is not involved)",
    "Bu koşu sunucudaki şablon motoruyla yürüyor.":
        "This run is executed by the template engine on the server.",
    "Sıra sende: adım #{n} onayı bekliyor":
        "Your turn: step #{n} is awaiting approval",
    "Dashboard'da adımı incele; onayla ya da revize iste.":
        "Review the step on the dashboard; approve it or request a revision.",
    "Sıra sende: engelleyici soru bekliyor":
        "Your turn: a blocking question is waiting",
    "Sprint {n} durdu: {reason}. Sorular panelinden cevapla.":
        "Sprint {n} stopped: {reason}. Answer from the Questions panel.",
    "Sıra sende: Sprint {n} engelde":
        "Your turn: Sprint {n} is blocked",
    "{reason}. Cevaplanacak açık soru yok; engeli kaldırmak yönetici kararıdır.":
        "{reason}. There is no open question to answer; removing the block is a manager decision.",
    "Koşu duraklatıldı":
        "Run paused",
    "Devam ettirene kadar Claude'a yeni adım verilmez.":
        "No new step is given to Claude until you resume it.",
    "Claude bekleniyor":
        "Waiting for Claude",
    "Koşu kuyrukta; Claude get_next_step çağırınca başlar.":
        "The run is queued; it starts when Claude calls get_next_step.",
    "Sunucu adımı #{n} yürütülüyor":
        "Server step #{n} is running",
    "Claude üretiyor: {role} · adım #{n}":
        "Claude is producing: {role} · step #{n}",
    "Bekleniyor":
        "Waiting",
    "Koşu kuyruğa alındı; API sürücüsü (model API'si) adımları üretiyor.":
        'Run queued; the API driver (model API) is producing the steps.',
    "Sprint koşusu kuyruğa alındı; API sürücüsü (model API'si) adımları üretiyor.":
        'Sprint run queued; the API driver (model API) is producing the steps.',
    "Bu adımda `system_prompt` içindeki rolü üstlen, kullanıcı bağlamını oku ve YALNIZCA çıktı sözleşmesinde tanımlanan JSON zarfını üret (tek bir ```json bloğu, zarf dışında metin yok). Dosyaları sen yazmazsın: içeriği `payload.files[].content` içinde TAM olarak ver. Kullanıcıya soru sorma; belirsizlikte makul varsayımla ilerle ve varsayımı `summary` / `questions` alanına yaz. 'Yönetici notları' bölümü öncelikli talimattır.":
        "In this step take on the role in `system_prompt`, read the user context and produce ONLY the JSON envelope defined in the output contract (a single ```json block, no text outside the envelope). You do not write files: give the content IN FULL in `payload.files[].content`. Do not ask the user questions; proceed with a reasonable assumption and write it in the `summary` / `questions` field. The 'Manager notes' section takes priority.",
    '## Çıktı sözleşmesi':
        '## Output contract',
    'Token bütçesi doldu ({used}/{budget}); model penceresinden bütçeyi artırıp koşuyu sürdürün.':
        'Token budget exhausted ({used}/{budget}); raise the budget in the model window and resume the run.',
    'Adım #{n} {m} denemede kabul edilmedi: {err}':
        'Step #{n} was not accepted after {m} attempts: {err}',
    'bilinmeyen neden':
        'unknown reason',
    'model çağrılıyor (adım #{n}, deneme {k}/{m})':
        'calling model (step #{n}, attempt {k}/{m})',
    'sonuç gönderiliyor (adım #{n})':
        'submitting result (step #{n})',
    'adım #{n} kabul edildi':
        'step #{n} accepted',
    'Çıktı token sınırında kesildi; daha kısa ve eksiksiz ver.':
        'The output was cut off at the token limit; give a shorter but complete answer.',
    'Çıktın reddedildi:':
        'Your output was rejected:',
    'Düzeltip yalnızca tek bir ```json bloğu ile yeniden gönder.':
        'Fix it and resend as a single ```json block only.',
    'API sürücüsü ({model}) adımı üretiyor.':
        'API driver ({model}) is producing the step.',
    'durdu: {err}':
        'stopped: {err}',
    'bitti':
        'finished',
    'bekliyor':
        'waiting',
    'başlıyor':
        'starting',
    'API anahtarı yok: MODEL_API_KEY ortam değişkenini ayarla (sunucuyu yeniden başlat).':
        'No API key: set the MODEL_API_KEY environment variable (restart the server).',
    'ağ hatası: {err}':
        'network error: {err}',
    'Model API yanıt vermedi ({n} deneme): {err}':
        'The model API did not respond ({n} attempts): {err}',
    'Model API yanıtı beklenen biçimde değil (choices[0].message).':
        'The model API response is not in the expected format (choices[0].message).',
    'Çıktı {n} token sınırında kesildi':
        'Output was cut off at the {n}-token limit',
    'Çıktı {n} token sınırında kesildi; görevi küçültün (daha az dosya) ya da farklı bir model seçin.':
        'Output was cut off at the {n}-token limit; make the task smaller (fewer files) or choose a different model.',
    'Önceki yanıt token sınırında kesildi. Dosyaları kısa tut (gereksiz yorum, tekrar ve uzun örnek verme) ve tüm teslimi tek yanıtta tamamla.':
        'The previous answer was cut off at the token limit. Keep the files short (no needless comments, repetition or long examples) and complete the whole delivery in a single answer.',
    'Aynı hata art arda tekrarlandı ({err}); aynı isteği yinelemek yerine koşu duraklatıldı. Görevi ya da modeli değiştirip sürdürün.':
        'The same error repeated back to back ({err}); the run was paused instead of repeating the same request. Change the task or the model and resume.',
    'Geçerli çıktı alınamadı: {detail}':
        'No valid output could be obtained: {detail}',
    'Model yanıtı token sınırında kesildi: iş tek yanıta sığmayacak kadar büyük.':
        'The model answer was cut off at the token limit: the work is too big for a single answer.',
    'Aynı hata art arda tekrarlandı: {detail}':
        'The same error repeated back to back: {detail}',
    'Çıktı birkaç denemede kabul edilmedi: {detail}':
        'The output was not accepted after several attempts: {detail}',
    'Mimar işi daha küçük alt görevlere bölsün ya da yaklaşımı değiştirsin; bölünenler hemen koşuya eklensin':
        'Let the architect split the work into smaller subtasks or change the approach; the split parts are added to the run right away',
    'Atla: iş sonraya taşınsın (adım FAILED, sprint kapanışında taşınır)':
        'Skip: carry the work over (step FAILED, carried over at sprint close)',
    'Dur: elle müdahale edeceğim (koşu duraklı kalır)':
        'Stop: I will intervene manually (the run stays paused)',
    "Adım #{n} takıldı: «{title}». {why} Nasıl ilerleyelim? (Kendi yönergenizi 'Diğer' ile yazabilirsiniz; mimara iletilir.)":
        "Step #{n} is stuck: «{title}». {why} How should we proceed? (You can write your own instruction with 'Other'; it is passed to the architect.)",
    'Aynı işi tekrar denemek aynı sonucu verir ve token harcar. Küçültmek ya da yaklaşımı değiştirmek çıkışı açar; karar yöneticinindir.':
        "Retrying the same work gives the same result and spends tokens. Making it smaller or changing the approach opens a way out; the decision is the manager's.",
    'Yönetici yeniden kapsamlamayı seçti ({id}).':
        'The manager chose to rescope ({id}).',
    'Yeniden kapsamlanan iş Sprint {n} koşusuna hemen eklendi (adım #{order}).':
        'The rescoped work was added to the Sprint {n} run right away (step #{order}).',
    'İş tek yanıta sığmıyor: `split` boş olamaz; işi daha küçük alt görevlere böl.':
        'The work does not fit in a single answer: `split` cannot be empty; split the work into smaller subtasks.',
    'Bu iş tek model yanıtına sığmıyor: `split` ZORUNLUDUR. İşi birbirinden bağımsız, her biri küçük (en çok 3-4 dosya) ve ayrı doğrulanabilir alt görevlere böl.':
        'This work does not fit in a single model answer: `split` is REQUIRED. Split the work into independent subtasks, each small (at most 3-4 files) and verifiable on its own.',
    'split[] boş (çıktı kesilmişti)':
        'split[] is empty (the output had been cut off)',
    '## Takılma nedeni (sunucu)':
        '## Why it got stuck (server)',
    '## Yönetici yönergesi (öncelikli)':
        '## Manager instruction (takes priority)',
    'Sorular bölümünde seçenekli bir soru açıldı.':
        'A question with options was opened in the Questions section.',
    'Düzeltme turları doldu, doğrulama hâlâ başarısız: {detail}':
        'The fix rounds are used up and verification still fails: {detail}',
    'Sınırı artırmak yerine takılan iş için Sorular bölümünde seçenekli soru açıldı ({id}): cevaplayınca sprint kendiliğinden sürer.':
        'Instead of raising the limit, a question with options was opened in the Questions section for the stuck work ({id}): once you answer it, the sprint resumes by itself.',
    "(bunun {r} token'ı görünmeyen akıl yürütme)":
        '({r} of these tokens were hidden reasoning)',
    'toplam süre sınırı doldu':
        'overall deadline reached',
    'Model API 200 döndü ama gövde JSON değil (yeniden denenmedi: yanıt ücretlenmiş olabilir).':
        'The Model API returned 200 but the body is not JSON (not retried: the response may already be billed).',
    'Model API 200 içinde hata döndürdü: {err}':
        'The Model API returned an error inside a 200 response: {err}',
    'Token bütçesi bu çağrıya yetmiyor (kullanılan {used}, bütçe {budget}, gereken en az {need}); model penceresinden bütçeyi artırıp koşuyu sürdürün.':
        'The token budget does not cover this call (used {used}, budget {budget}, at least {need} needed); raise the budget in the model window and resume the run.',
    'Çıktı, bütçeye sığdırılan {n} token sınırında kesildi; bütçeyi artırıp koşuyu sürdürün.':
        'The output was cut at the {n}-token limit that fits the budget; raise the budget and resume the run.',
}
