"""İngilizce katalog: adım temel sınıfları, görev/akış işleyicileri, ekran sözleşmesi, canlı görünüm (display) ve belge eşitleme metinleri."""
EN = {
    'Yanıtını YALNIZCA tek bir ```json bloğu olarak ver; blok dışında hiçbir metin yazma.\nZarf (A2A):\n{\n  "trace_id": "<verilen trace_id>",\n  "from_agent": "<AJAN_ID>",\n  "to_agent": "<SONRAKİ_AJAN_ID>",\n  "intent": "<AKSİYON>",\n  "status": "SUCCESS" | "FAILED",\n  "payload": {\n    "summary": "1-3 cümlelik, teknik olmayan Türkçe özet",\n    "friendly_dialogue": "Sonraki ajana samimi, insansı bir el sıkışma cümlesi",\n    "thinking": "Bu adımda ne yapacağının (amaç ve yaklaşım) 1-2 cümlelik kısa plan notu",\n    "what_doing": "Şu an ne yapıyor (kısa)",\n    "what_next": "Sonraki ajanın ne yapması bekleniyor (kısa)",\n    "files": [ { "path": "proje köküne göreli yol", "content": "dosyanın TAM içeriği" } ],\n    ... (rol için istenen ek alanlar aşağıda)\n  },\n  "metadata": { "tokens_used": <tahmini toplam token>, "current_file": "<ana dosya yolu>" }\n}\nKurallar: `files[].path` yalnızca proje kökü altında göreli olmalı (\'..\' yasak; `.git/` ve `.fs-workspace/` altına yazılamaz). Dosyaları KENDİN yazma; içeriği `files` içinde ver, sunucu diske yazar.':
        'Reply ONLY with a single ```json block; write no text outside the block.\nEnvelope (A2A):\n{\n  "trace_id": "<given trace_id>",\n  "from_agent": "<AGENT_ID>",\n  "to_agent": "<NEXT_AGENT_ID>",\n  "intent": "<ACTION>",\n  "status": "SUCCESS" | "FAILED",\n  "payload": {\n    "summary": "1-3 sentence, non-technical English summary",\n    "friendly_dialogue": "A warm, human handshake sentence to the next agent",\n    "thinking": "A short plan note (goal and approach) of 1-2 sentences for what you will do in this step",\n    "what_doing": "What you are doing right now (short)",\n    "what_next": "What the next agent is expected to do (short)",\n    "files": [ { "path": "path relative to the project root", "content": "FULL content of the file" } ],\n    ... (additional fields requested for the role are below)\n  },\n  "metadata": { "tokens_used": <estimated total tokens>, "current_file": "<main file path>" }\n}\nRules: `files[].path` must be relative and stay under the project root (\'..\' is forbidden; nothing may be written under `.git/` or `.fs-workspace/`). Do NOT write the files yourself; give the content in `files` and the server writes it to disk.',
    '…(şartname {n:,} karakter; aşağıda bu görevle en ilgili bölümler)…':
        '...(spec is {n:,} characters; the sections most relevant to this task follow)...',
    '[Tam metin projede ve panoda; gerekirse görev açıklamasındaki kriterlere ve ilgili artefaktlara dayan.]':
        '[Full text is in the project and on the dashboard; if needed, rely on the criteria in the task description and the related artifacts.]',
    'Görevi analiz ediyorum.':
        'Analyzing the task.',
    'Görev üzerinde çalışıyor':
        'Working on the task',
    'Sonraki adıma devredecek':
        'Will hand over to the next step',
    'OpenAPI özeti: {title} v{version} (tam sözleşme proje klasöründeki dosyadadır)':
        'OpenAPI summary: {title} v{version} (the full contract is in the file in the project folder)',
    '## Proje klasörü ({n} dosya) — var olan dosyaları dikkate al, üzerine yazacaksan TAM içerik ver':
        '## Project folder ({n} files) — take existing files into account; if you overwrite one, give its FULL content',
    '## Koşu özeti (bu ana kadar: {done} adım bitti, {failed} başarısız/reddedildi)':
        '## Run summary (so far: {done} steps finished, {failed} failed/rejected)',
    '| Adım | Ajan | Tür | Durum | Doğrulama | Commit | Özet |':
        '| Step | Agent | Kind | Status | Verification | Commit | Summary |',
    '# Görev: {title} (Jira {issue}, adım #{n})':
        '# Task: {title} (Jira {issue}, step #{n})',
    'Proje: {name}  |  Hedef klasör: {dir}':
        'Project: {name}  |  Target folder: {dir}',
    'Talep / özellik: {prompt}':
        'Request / feature: {prompt}',
    '[Şartnamenin diğer bölümleri (başlıklar): {titles}]':
        '[Other sections of the spec (headings): {titles}]',
    'payload içinde ayrıca şu alanları doldur:':
        'Also fill in the following fields inside payload:',
    'Şemalar: ':
        'Schemas: ',
    '\n... (kısaltıldı)':
        '\n... (truncated)',
    '; {commits} commit. Başarısız/reddedilenler ve son {tail} adım aşağıda.':
        '; {commits} commits. Failed/rejected steps and the last {tail} steps are below.',
    'Not: `files` listesindeki yollar örnektir; kullanıcının teknoloji kararlarına uygun dosya adları ve dizin yapısı kullan (ör. PHP seçildiyse src/*.php ve composer.json, Node seçildiyse src/*.ts ve package.json).':
        "Note: the paths in the `files` list are examples; use file names and a directory layout that match the user's technology decisions (e.g. src/*.php and composer.json if PHP was chosen, src/*.ts and package.json if Node was chosen).",
    'Gerekli belge teslimde yok: {want} (payload.files içinde tam içeriğiyle ver).':
        'Required document missing from the delivery: {want} (provide it with its full content in payload.files).',
    '{agent} adımı tamamlandı.':
        '{agent} step completed.',
    ' [yetki]':
        ' [auth]',
    '... (liste {n} girdide kesildi)':
        '... (list truncated at {n} entries)',
    '### {rel} (özet)':
        '### {rel} (summary)',
    ' (düzeltme {n})':
        ' (fix {n})',
    'Önceki {n} adım (#{first}–#{last}): ':
        'Previous {n} steps (#{first}–#{last}): ',
    '## Görev açıklaması':
        '## Task description',
    '## Müşteri toplantı notları ve şartname':
        '## Customer meeting notes and specification',
    '## Önceki artefakt: {rel}':
        '## Previous artifact: {rel}',
    'Bu adım için: from_agent="{agent}", to_agent="{to}", intent="{intent}".':
        'For this step: from_agent="{agent}", to_agent="{to}", intent="{intent}".',
    '## Kabul kriterleri':
        '## Acceptance criteria',
    '{want} boş: dosyanın tam içeriğini ver.':
        '{want} is empty: give the full content of the file.',
    '{want} çok kısa (en az {n} karakter beklenir).':
        '{want} is too short (at least {n} characters expected).',
    '{want} geçerli JSON değil.':
        '{want} is not valid JSON.',
    'Sunucu tarafı kod, veri modelleri, servisler, birim testleri.':
        'Server-side code, data models, services, unit tests.',
    "Arayüz bileşenleri, API istemcisi, form/doğrulama, bileşen testleri. Onaylı tasarım sistemine ve mockup'lara uyar.":
        'UI components, API client, forms/validation, component tests. Follows the approved design system and mockups.',
    "Tasarım sistemi (renk/tipografi/boşluk/bileşen) ve ekran mockup'ları: kodsuz, tek dosyalık HTML+CSS; yönetici onayına sunulur.":
        'Design system (color/typography/spacing/components) and screen mockups: no code, single-file HTML+CSS; submitted for manager approval.',
    'Yapılandırma, konteyner, CI, betikler, ortam değişkenleri.':
        'Configuration, containers, CI, scripts, environment variables.',
    'Test senaryoları ve otomasyon kodu; hata bulursan bugs[] ile bildir.':
        'Test scenarios and automation code; report any bugs you find in bugs[].',
    'Tasarım dokümanı ve sözleşmeler.':
        'Design document and contracts.',
    'Dokümantasyon.':
        'Documentation.',
    "'{title}' üzerinde çalışıyor":
        "Working on '{title}'",
    'Sunucu doğrulaması (test/build) koşacak, ardından SCM commit atılacak':
        'The server will run verification (test/build), then an SCM commit will be made',
    'QA için kısa not (nasıl test edilir, bilinen sınırlar)':
        'short note for QA (how to test, known limits)',
    '(yalnızca düzeltme turunda) hatanın kök nedeni':
        '(fix round only) root cause of the defect',
    'Proje: {name}  |  Hedef klasör: {dir}  |  Rolün: {agent} — {hint}':
        'Project: {name}  |  Target folder: {dir}  |  Your role: {agent} — {hint}',
    'düzeltme turu {n}':
        'fix round {n}',
    'backlog görevi':
        'backlog task',
    'Görev {n}':
        'Task {n}',
    "'{title}' için başarısız doğrulama çıktısını inceliyor, kök nedeni düzeltiyorum.":
        "Reviewing the failed verification output for '{title}' and fixing the root cause.",
    "'{title}' görevinin kabul kriterlerini ve mevcut kodu inceliyor, dosya planını çıkarıyorum.":
        "Reviewing the acceptance criteria and existing code of '{title}' and drafting the file plan.",
    'eklenen/güncellenen test dosyaları':
        'added/updated test files',
    "tasarım kararları ve frontend'e notlar":
        'design decisions and notes for the frontend',
    "CLAUDE DESIGN KAYNAĞI: {url} — Artifact aracın varsa `action: read` ile bu tuvali oku (`project/canvas.json` ve `project/*.dc.html`); ekranları statik HTML+CSS'e çevirip `files` ile `<docs>/design/` altına teslim et (`.dc.html` ham biçimi değil, tek başına açılan HTML). Tuvali güncellediysen `design.source_url` ile aynı bağlantıyı bildir. Artifact aracın yoksa bu kaynağı kullanamazsın: tasarımı kendin üret ve teslimde bunu `notes` içinde belirt.":
        'CLAUDE DESIGN SOURCE: {url} — if you have the Artifact tool, read this canvas with `action: read` (`project/canvas.json` and `project/*.dc.html`); convert the screens to static HTML+CSS and deliver them under `<docs>/design/` via `files` (not the raw `.dc.html` format, but standalone HTML that opens by itself). If you updated the canvas, report the same link in `design.source_url`. If you do not have the Artifact tool you cannot use this source: produce the design yourself and say so in `notes` in your delivery.',
    "CLAUDE DESIGN (isteğe bağlı): Artifact aracın varsa tasarımı Claude Design'da (Artifact `quickstart` intent=design) üretebilirsin; ürettiğin tuvalin bağlantısını `design.source_url` ile bildir, ekranları statik HTML+CSS olarak `<docs>/design/` altına da teslim et. Aracın yoksa tasarımı doğrudan HTML olarak üret.":
        'CLAUDE DESIGN (optional): if you have the Artifact tool you may produce the design in Claude Design (Artifact `quickstart` intent=design); report the link of the canvas you produced in `design.source_url` and also deliver the screens as static HTML+CSS under `<docs>/design/`. If you do not have the tool, produce the design directly as HTML.',
    'Kural: Yalnızca sorunu çözen dosyaları ver; verdiğin her dosyanın TAM içeriğini ver. Testleri zayıflatma, silme; kök nedeni düzelt.':
        'Rule: give only the files that fix the problem; give the FULL content of every file you give. Do not weaken or delete tests; fix the root cause.',
    '## Teslim kuralları\n- Kodu çalışır ve test edilebilir yaz; görevle ilgili birim/bileşen testlerini de `files` içinde ver (testsiz teslim kabul edilmez).\n- Mevcut bir dosyayı değiştiriyorsan dosyanın TAMAMINI ver (diff/parça değil).\n- Bağımlılık eklediysen manifesti (requirements.txt / package.json / composer.json) de güncelle.\n- Sunucu teslimden sonra sözdizimi, build ve test komutlarını koşacak; başarısız olursa düzeltme turu açılır.':
        '## Delivery rules\n- Write code that runs and can be tested; also give the unit/component tests for the task in `files` (a delivery without tests is not accepted).\n- If you change an existing file, give the WHOLE file (not a diff/fragment).\n- If you added a dependency, also update the manifest (requirements.txt / package.json / composer.json).\n- The server will run syntax, build and test commands after the delivery; if they fail a fix round is opened.',
    'Bu adım TASARIM adımıdır (kod değil). `files` içinde tek dosyalık, dışa bağımlılıksız (JS yok, harici kaynak yok) HTML+CSS ver: `<docs>/design/design-system.html` (renk/tipografi/boşluk/yarıçap belirteçleri CSS değişkeni olarak, bileşen örnekleri: düğme, form alanı, kart, tablo, gezinme) ve her ilk ekran için `<docs>/design/screens/<kimlik>.html` (gerçekçi içerikli, mobil+masaüstü duyarlı). `payload.design.screens[]` ile ekranları (id, title, route, file) ve `design.tokens` ile belirteçleri bildir. Onaylı teknoloji yığınına uy (istemci: web/mobil). Yalnızca tasarım sistemi + İLK ekranlar: tüm uygulamayı çizme. Yönetici onaylamadan frontend başlamaz.':
        'This step is a DESIGN step (not code). In `files` give single-file, dependency-free (no JS, no external resources) HTML+CSS: `<docs>/design/design-system.html` (color/typography/spacing/radius tokens as CSS variables, component samples: button, form field, card, table, navigation) and, for each first screen, `<docs>/design/screens/<id>.html` (realistic content, responsive for mobile+desktop). Report the screens (id, title, route, file) with `payload.design.screens[]` and the tokens with `design.tokens`. Follow the approved technology stack (client: web/mobile). Only the design system + the FIRST screens: do not draw the whole application. The frontend does not start until the manager approves.',
    'Bu adım YÖNETİCİ KARARINI GÖREVLERE BÖLER (task_key="{key}"). Kod yazma; `payload.backlog[]` üret: her eleman {{"id":"T-01","title":"...","role":"BACKEND_DEV|FRONTEND_DEV|DEVOPS|QA","work_type":"FEATURE|SCAFFOLD|DEVOPS|TEST","description":"...","acceptance_criteria":["..."],"depends_on":["T-01"],"files":["..."]}}. Arayüz/ekran içeren her iş FRONTEND_DEV\'e verilir (ekran sözleşmesi screens[] ile). En fazla 12 görev; gereksiz bölme yapma. `files` boş olabilir.':
        'This step BREAKS THE MANAGER DECISION INTO TASKS (task_key="{key}"). Do not write code; produce `payload.backlog[]`: each element {{"id":"T-01","title":"...","role":"BACKEND_DEV|FRONTEND_DEV|DEVOPS|QA","work_type":"FEATURE|SCAFFOLD|DEVOPS|TEST","description":"...","acceptance_criteria":["..."],"depends_on":["T-01"],"files":["..."]}}. Every piece of work involving a UI/screen goes to FRONTEND_DEV (with a screens[] contract). At most 12 tasks; do not split needlessly. `files` may be empty.',
    'Görev mevcut kodla ZATEN karşılanıyorsa dosya yeniden yazma: `files` boş bırakıp `payload.already_satisfied` = {"evidence":[{"criterion":"kabul kriteri metni","test":"commit\'li test dosyasının yolu"}]} ver (her kabul kriteri için bir kanıt testi; sunucu o testleri koşar).':
        'If the task is ALREADY satisfied by the existing code, do not rewrite files: leave `files` empty and give `payload.already_satisfied` = {"evidence":[{"criterion":"acceptance criterion text","test":"path of the committed test file"}]} (one evidence test per acceptance criterion; the server runs those tests).',
    'Bu görev şablon motoruyla işaretlendi; gerçek kod MCP istemcisi (Claude Desktop / Claude Code) tarafından üretilir.':
        'This task was marked by the template engine; the real code is produced by the MCP client (Claude Desktop / Claude Code).',
    "'{title}' teslim edildi; QA doğrulamaya başlayabilir.":
        "'{title}' has been delivered; QA can start verification.",
    'Şablon motoru yer tutucu testi (sıkı DoD) — görev {key}: {refs}.':
        'Template engine placeholder test (strict DoD) — task {key}: {refs}.',
    '[kanıtla kapanış: {n} test dosyası]':
        '[closed with evidence: {n} test files]',
    'Görev teslimi en az bir dosya içermeli (payload.files boş); görev mevcut kodla zaten karşılanıyorsa `payload.already_satisfied` ile kanıt göster.':
        'The task delivery must contain at least one file (payload.files is empty); if the task is already satisfied by the existing code, show evidence with `payload.already_satisfied`.',
    'göreli/dosya/yolu':
        'relative/file/path',
    'dosyanın TAM içeriği (parça değil)':
        'FULL content of the file (not a fragment)',
    '# Görev: {title} ({issue} · {key}, adım #{n}':
        '# Task: {title} ({issue} · {key}, step #{n}',
    'Bu adım için task_key="{key}"; `files` boş olamaz.':
        'For this step task_key="{key}"; `files` must not be empty.',
    'QA, kabul kriterlerinden {n} test case tasarladı (şablon motoru).':
        'QA designed {n} test cases from the acceptance criteria (template engine).',
    "Test case'leri hazır; QA adımında otomasyonlarıyla koşacak.":
        'The test cases are ready; QA will run them with their automation in the QA step.',
    "'{title}' görevi şablon motoruyla tamamlandı (yer tutucu çıktı).":
        "Task '{title}' was completed by the template engine (placeholder output).",
    "'{title}' için düzeltme turu {n} şablon motoruyla işaretlendi.":
        "Fix round {n} for '{title}' was marked by the template engine.",
    'payload.files boş olamaz':
        'payload.files must not be empty',
    'tasarım sistemi sayfası (TAM içerik)':
        'design system page (FULL content)',
    '<docs>/design/screens/<ekran-kimliği>.html':
        '<docs>/design/screens/<screen-id>.html',
    "ekran mockup'ı (TAM içerik)":
        'screen mockup (FULL content)',
    'case başlığı':
        'case title',
    'ön koşul':
        'precondition',
    'beklenen sonuç':
        'expected result',
    'test verisi':
        'test data',
    'MANUAL | AUTOMATED:<test adı ya da senaryo kimliği>':
        'MANUAL | AUTOMATED:<test name or scenario id>',
    "Bu belirteçleri ve bileşen görünümlerini koddaki stillere aynen aktar; mockup'ta olmayan ekranı tasarım sistemine uyarak kur. Mockup'lardan sapma gerekiyorsa teslimde `questions` alanına yaz.":
        'Carry these tokens and component looks over into the code styles exactly; build screens that are not in the mockups following the design system. If you must deviate from the mockups, write it in the `questions` field of your delivery.',
    'Claude Design kaynağı: {url}':
        'Claude Design source: {url}',
    ', düzeltme turu {n}':
        ', fix round {n}',
    '## Bağımlı olduğu görevler (tamamlandı): ':
        '## Tasks it depends on (completed): ',
    'Doğrulama başarısız oldu; ayrıntı yok.':
        'Verification failed; no details.',
    '## Mimari artefakt: {rel}':
        '## Architecture artifact: {rel}',
    '## Mevcut dosya: {rel}':
        '## Existing file: {rel}',
    '- Tür: {kind}':
        '- Kind: {kind}',
    'adım 1':
        'step 1',
    'adım 2':
        'step 2',
    '## Kabul kriterleri (hepsi karşılanmalı)':
        '## Acceptance criteria (all must be met)',
    '(metin kayıtlı değil: görevin kabul kriterlerinden ve hikâyeden çıkar, soru sorma)':
        "(text not recorded: derive it from the task's acceptance criteria and the story, do not ask questions)",
    '## Bu görevin bağlı olduğu kabul kriteri kimlikleri (metinleriyle)':
        '## Acceptance criteria IDs this task is linked to (with their texts)',
    '## Başarısız doğrulama (bunu düzelt)':
        '## Failed verification (fix this)',
    '## Müşteri şartnamesi (kısa referans)':
        '## Customer specification (short reference)',
    'kabul kriteri yok':
        'no acceptance criteria',
    '- Ajan: {agent}':
        '- Agent: {agent}',
    "Tasarım sistemi: `{sys_rel}` (renk/tipografi/boşluk belirteçleri ve bileşen örnekleri). Ekran mockup'ları (`{shots}/`): ":
        'Design system: `{sys_rel}` (color/typography/spacing tokens and component samples). Screen mockups (`{shots}/`): ',
    '- Görev: {key} ({issue})':
        '- Task: {key} ({issue})',
    '## Onaylı tasarım (uymak ZORUNLU)':
        '## Approved design (MUST follow)',
    'Sprint planı ve taahhüdü':
        'Sprint plan and commitment',
    'Sprint kapanışı (review-retro)':
        'Sprint closing (review-retro)',
    'Görev kırılımı (devam)':
        'Task breakdown (continued)',
    'Kickoff toplantısı':
        'Kickoff meeting',
    'Sprint planlama toplantısı':
        'Sprint planning meeting',
    'Değerlendirme ve retrospektif toplantısı':
        'Review and retrospective meeting',
    'Mimari gözden geçirme toplantısı':
        'Architecture review meeting',
    'Acil girdi toplantısı':
        'Urgent input meeting',
    'Sprint {n}: kod ve mimari gözden geçirme':
        'Sprint {n}: code and architecture review',
    'Yeniden kapsamlama: {title}':
        'Rescoping: {title}',
    'Düzeltme limitine takılan işi inceliyor, böler ya da yaklaşımı değiştirir hâle getiriyorum.':
        'Reviewing the work that hit the fix limit, splitting it or changing the approach.',
    'Taşınan işi yeniden kapsamlıyor':
        'Rescoping the carried-over work',
    'Sprint planı yeni tanımı taahhüt edecek':
        'The sprint plan will commit to the new definition',
    '# Yeniden kapsamlama: {title} ({issue}, {key})':
        '# Rescoping: {title} ({issue}, {key})',
    'Taşınma nedeni: {reason} · kaç kez taşındı: {count}':
        'Carry-over reason: {reason} · times carried over: {count}',
    'Bu iş aynı tanımla yeniden taahhüt EDİLEMEZ: işi böl ya da yaklaşımı değiştir. `rescoped[0].title` veya `description` mevcut olandan farklı olmalı.':
        'This work CANNOT be re-committed with the same definition: split it or change the approach. `rescoped[0].title` or `description` must differ from the current one.',
    ' (yeniden kapsamlandı)':
        ' (rescoped)',
    '1-2 cümlelik sonuç':
        '1-2 sentence outcome',
    'sprint hedefi':
        'sprint goal',
    '{title} gündemini kuruyor, girdileri topluyorum.':
        '{title}: setting up the agenda and gathering the inputs.',
    '{title} yürütüyor':
        'Running {title}',
    'Sunucu tutanağı ve kararları kaydedecek':
        'The server will record the minutes and decisions',
    '{title} tamamlandı; kararlar ve sorular kaydedildi.':
        '{title} completed; decisions and questions recorded.',
    '{title} tamamlandı.':
        '{title} completed.',
    'Son etiketten bu yana oluşan farkı sözleşme ve mimariyle karşılaştırıyorum.':
        'Comparing the changes since the last tag against the contract and architecture.',
    'Kod ve mimari uygunluğu gözden geçiriyor':
        'Reviewing code and architecture conformance',
    'Bulgular iş maddesi olacak; PO kabul kararını kanıtla verecek':
        'Findings will become work items; the PO will decide on acceptance based on evidence',
    'Bağımsız değerlendirme: kararını geliştiricinin beyanına değil aşağıdaki sunucu kanıtına dayandır (§6.6).':
        "Independent evaluation: base your decision on the server evidence below, not on the developer's claim (§6.6).",
    'Bulgu yoksa `findings` boş olabilir; uydurma bulgu yazma. Kabul veremezsin, kabul kriterini değiştiremezsin.':
        '`findings` may be empty if there are none; do not invent findings. You cannot accept, and you cannot change acceptance criteria.',
    'Sprint planlandı.':
        'Sprint planned.',
    'Sprint kapatıldı.':
        'Sprint closed.',
    'yeni, daraltılmış başlık':
        'new, narrowed title',
    'değişen yaklaşım / kapsam':
        'changed approach / scope',
    'gerekçe ve yeni yaklaşım (ve varsa düzeltilmiş dosyalar)':
        'rationale and new approach (and corrected files if any)',
    '- Neden: {reason}':
        '- Reason: {reason}',
    "'{title}' işi daraltılarak yeniden kapsamlandı.":
        "'{title}' was rescoped by narrowing it.",
    'İşi daha küçük ve doğrulanabilir bir kapsama çektim; sprint planı yeniden taahhüt edebilir.':
        'I narrowed the work to a smaller, verifiable scope; the sprint plan can re-commit it.',
    'Yeniden kapsamlama: mimar yaklaşımı değiştirdi, düzeltmeyi doğrudan uyguladı (bkz. rescope notu).':
        'Rescoping: the architect changed the approach and applied the fix directly (see the rescope note).',
    '`rescoped[]` boş olamaz.':
        '`rescoped[]` must not be empty.',
    'Aynı tanımla yeniden taahhüt edilemez: başlık/açıklamayı değiştir ya da işi böl (`split`).':
        'Cannot be re-committed with the same definition: change the title/description or split the work (`split`).',
    '(varsa) mimari belge güncellemesi':
        '(if any) architecture document update',
    'Kalan hikâyeler görevlere bölündü.':
        'The remaining stories were broken into tasks.',
    'Kalan hikâyelerin görev kırılımını da çıkardım.':
        'I also produced the task breakdown of the remaining stories.',
    'Henüz kırılımı olmayan hikâyeleri görevlere bölüyorum.':
        'Breaking down the stories that have no breakdown yet into tasks.',
    'Görev kırılımına devam ediyor':
        'Continuing the task breakdown',
    'Sprint planı görevleri seçecek':
        'The sprint plan will select the tasks',
    'konu':
        'topic',
    'kısa, somut konuşma turu':
        'short, concrete conversation turn',
    'alınan karar':
        'decision made',
    'soru':
        'question',
    'öneri gerekçesi':
        'rationale for the recommendation',
    'Toplantı':
        'Meeting',
    '# {title} (sprint {n})':
        '# {title} (sprint {n})',
    'Moderatör: SCRUM_MASTER. Her rol kendi görev tanımı içinde konuşur; başkasının işini üstlenmez.':
        "Moderator: SCRUM_MASTER. Each role speaks within its own job description and does not take over anyone else's work.",
    'Önceki rolün devir notları ve ajanların sorumlulukları sistem promptundadır. Uydurma: notlarda olmayan gereksinimi ya da ölçülmemiş metriği yazma.':
        'The handoff notes of the previous role and the responsibilities of the agents are in the system prompt. Do not make things up: do not write requirements that are not in the notes or metrics that were not measured.',
    'Sprint {n}: hata yanıtları tek tip bir JSON şemasında mı döndürülsün?':
        'Sprint {n}: should error responses be returned in a single uniform JSON schema?',
    'İstemci tarafında hata gösterimini sadeleştirir; sonradan değiştirmek ucuzdur.':
        'It simplifies error display on the client; changing it later is cheap.',
    'bulgu başlığı':
        'finding title',
    'ne, nerede, neden önemli':
        'what, where, why it matters',
    'gözden geçirme notu (isteğe bağlı)':
        'review note (optional)',
    'Sprint {n} kod ve mimari gözden geçirmesi tamamlandı; uygunsuzluk bulunmadı.':
        'Sprint {n} code and architecture review completed; no non-conformance found.',
    'Fark sözleşmeye ve mimariye uygun; PO kabul kararına geçebilir.':
        'The changes conform to the contract and architecture; the PO can move on to the acceptance decision.',
    '`findings` bir liste olmalı.':
        '`findings` must be a list.',
    '## Mevcut tanım':
        '## Current definition',
    'rescoped[] boş':
        'rescoped[] is empty',
    'rescoped[0] mevcut tanımla aynı':
        'rescoped[0] is the same as the current definition',
    'neden':
        'reason',
    '## Girdiler':
        '## Inputs',
    '## Taahhüt adayları (kapasite {cap}: {basis})':
        '## Commitment candidates (capacity {cap}: {basis})',
    '- {id} · {wt} · {title} · {assignee} · {prio} · bağımlılık: {deps} · AC: {ac}':
        '- {id} · {wt} · {title} · {assignee} · {prio} · dependencies: {deps} · AC: {ac}',
    'Kurallar: `commitment.items` yalnızca yukarıdaki adaylardan seçilir ve kapasiteyi aşamaz; yeniden kapsamlanmamış taşınan iş taahhüt edilemez. Belirsiz bir tasarım/kapsam konusunu soru olarak aç: her sorunun kategorisi, seçenekleri, ÖNERİLEN cevabı ve gerekçesi zorunludur (önerisiz soru reddedilir). Teknoloji ya da dış etkili iş gerekiyorsa TECHNOLOGY / EXTERNAL_ACTION sorusu aç; bunlar engelleyicidir ve ancak yönetici cevaplar.':
        'Rules: `commitment.items` is chosen only from the candidates above and cannot exceed the capacity; carried-over work that has not been rescoped cannot be committed. Raise an unclear design/scope topic as a question: every question must have a category, options, a RECOMMENDED answer and a rationale (a question without a recommendation is rejected). If technology or externally-impacting work is needed, raise a TECHNOLOGY / EXTERNAL_ACTION question; these are blocking and only the manager can answer them.',
    '{n} hikâye var; kullanıcıya dönük akışları öne alalım.':
        "There are {n} stories; let's prioritize the user-facing flows.",
    'Kırılım':
        'Breakdown',
    'Kapasite':
        'Capacity',
    'Kapasite {cap} görev ({basis}); {n} iş taahhüt önerisi.':
        'Capacity is {cap} tasks ({basis}); {n} work items proposed for commitment.',
    'Hata yanıt şeması (sprint {n})':
        'Error response schema (sprint {n})',
    'Hata gövdesinin biçimi notlarda belirtilmemiş.':
        'The format of the error body is not specified in the notes.',
    'findings liste değil':
        'findings is not a list',
    'gerekiyorsa ayrı görev':
        'separate task if needed',
    '- Yeni başlık: {title}':
        '- New title: {title}',
    'seçenek':
        'option',
    ' · NETLEŞTİRİLMELİ (yönetici isteği, kapsam belirsiz: gerekiyorsa soru aç)':
        ' · NEEDS GROOMING (manager request, scope unclear: raise a question if needed)',
    '## Acil yönetici girdisi':
        '## Urgent manager input',
    '- (metin yok)':
        '- (no text)',
    '## Sprint taahhüdü (başlamamış işler yer değiştirebilir)':
        '## Sprint commitment (work that has not started can be swapped)',
    'Kurallar: `commitment.out_of_scope` yalnızca BAŞLAMAMIŞ taahhüt işlerini kapsam dışına alabilir (nedeniyle); `commitment.items` boşalan sayı kadar backlog adayı ekleyebilir (kapasite aşılmaz). Acil girdi yeni bir gereksinimse SCOPE/DESIGN sorusu aç; teknoloji gerekiyorsa TECHNOLOGY sorusu (engelleyici). Başlamış işi değiştirme.':
        'Rules: `commitment.out_of_scope` may only take work that has NOT STARTED out of scope (with a reason); `commitment.items` may add as many backlog candidates as slots freed (capacity is not exceeded). If the urgent input is a new requirement, raise a SCOPE/DESIGN question; if technology is needed, raise a TECHNOLOGY question (blocking). Do not change work that has already started.',
    'Taşınan {ids} yeniden kapsamlandı; ilk sıraya alınmalı.':
        'The carried-over {ids} were rescoped; they should go first.',
    'Görevler tek teslimde bitecek büyüklükte; bağımlılık sırası korunuyor.':
        'The tasks are small enough to finish in a single delivery; dependency order is preserved.',
    'Tek tip hata şeması':
        'Uniform error schema',
    'Uç başına serbest':
        'Free-form per endpoint',
    'Sprint {n} hedefi ve taahhüdü belirlendi.':
        'The sprint {n} goal and commitment were set.',
    '## Mimari: {rel}':
        '## Architecture: {rel}',
    '## Fark ({base}..HEAD)':
        '## Changes ({base}..HEAD)',
    '## Yama (sözleşme ve mimariyle karşılaştır; bulguları dosya ve satırla yaz)':
        '## Patch (compare with the contract and architecture; write findings with file and line)',
    '## Mevcut kabul kriterleri':
        '## Current acceptance criteria',
    '## Son başarısızlık izleri':
        '## Recent failure traces',
    'Yeniden kapsamlama: yaklaşım sadeleştirildi, doğrulama adımları ayrıştırıldı.':
        'Rescoping: the approach was simplified and the verification steps were separated.',
    '## Backlog adayları (yer değiştirme için)':
        '## Backlog candidates (for swapping)',
    'Taşınacak işler: ':
        'Work to carry over: ',
    'Retro yalnızca bu metriklere dayanır. Her aksiyon tipi PROCESS | PROMPT | BACKLOG olmalıdır; korkuluk ve bütçe ayarlarını değiştiren aksiyon yazma.':
        'The retro is based only on these metrics. Every action type must be PROCESS | PROMPT | BACKLOG; do not write actions that change guardrail or budget settings.',
    'İstemci hata işleme tek yerde':
        'Client error handling in one place',
    'Şema sürümleme ek iş':
        'Schema versioning is extra work',
    'Sprint {n} hedefi: {goal}':
        'Sprint {n} goal: {goal}',
    '{ids} düzeltme limitine takıldı':
        '{ids} hit the fix limit',
    'Her API ucu için en az bir test yaz ve testi kabul kriteri kimliğiyle (AC-n) etiketle.':
        'Write at least one test for every API endpoint and tag the test with the acceptance criterion ID (AC-n).',
    'sprint ölçümünde test kapsamını artırmak':
        'to increase test coverage as measured in the sprint',
    'Test verisi üreteci ekle':
        'Add a test data generator',
    'testlerde tekrarlayan veri kurulumu':
        'repetitive data setup in tests',
    'Sprint {n}: {done}/{committed} iş tamamlandı.':
        'Sprint {n}: {done}/{committed} work items completed.',
    'Acil girdi değerlendirildi.':
        'The urgent input was evaluated.',
    '## Doğrulama kanıtı':
        '## Verification evidence',
    '- Önceki başlık: {title}':
        '- Previous title: {title}',
    'Metrikler':
        'Metrics',
    'Taahhüt {committed}, tamamlanan {done}, ilk seferde geçen {first_pass}, düzeltme turu {fix_rounds}.':
        'Committed {committed}, completed {done}, passed first time {first_pass}, fix rounds {fix_rounds}.',
    'UAT reddi {rej}; E2E sonucu {e2e}.':
        'UAT rejections {rej}; E2E result {e2e}.',
    'Taşıma':
        'Carry-over',
    'Sprint {n} kapatılır; taşınan {c} iş sonraki planlamaya girer.':
        'Sprint {n} is closed; {c} carried-over work items enter the next planning.',
    '{id} {reason} nedeniyle taşındı':
        '{id} was carried over because of {reason}',
    'Girdi':
        'Input',
    'Girdi sonraki planlamaya alınacak; taahhüt değişmiyor.':
        'The input will be taken into the next planning; the commitment does not change.',
    'Acil girdi sonraki planlamaya alındı.':
        'The urgent input was taken into the next planning.',
    '# Yeniden kapsamlama: {issue}':
        '# Rescoping: {issue}',
    'BAŞLADI':
        'STARTED',
    'başlamadı':
        'not started',
    '## Sunucu metrikleri (rakamları değiştirme)':
        '## Server metrics (do not change the numbers)',
    'Taşınan: {items}; yeniden kapsamlanacak.':
        'Carried over: {items}; will be rescoped.',
    'Taşınan iş yok.':
        'No carried-over work.',
    '{done}/{committed} iş tamamlandı':
        '{done}/{committed} work items completed',
    "'{title}' görevi için teknik gereksinimleri ve dosya yapısını analiz ediyorum.":
        "Analyzing the technical requirements and file structure for task '{title}'.",
    'Test ve doğrulama aşamasına geçilecek':
        'Will move on to testing and verification',
    'Bu görev şablon motoruyla işaretlendi; gerçek içerik MCP istemcisi (Claude Desktop) tarafından üretilmelidir.':
        'This task was marked by the template engine; the real content must be produced by the MCP client (Claude Desktop).',
    "'{title}' görevini bitirdim, QA inceleyebilir.":
        "I finished '{title}'; QA can review it.",
    '\n**Ekran sözleşmesi (ekran/sayfa/bileşen eklediysen ZORUNLU):** `payload.screens[]` ile Tester\'a bu ekranda neler yapılabileceğini bildir; sunucu bunu Playwright senaryosuna çevirir ve ekran görüntüsü alır. Biçim: `{"id":"login","title":"Giriş","route":"/login","ready_selector":"#login-form","ac_refs":["AC-13"],"actions":[{"name":"gecerli-giris","steps":[{"fill":["#email","a@b.com"]},{"click":"#submit"},{"expect_text":"Hoş geldin"}]}]}`. Adımlar: goto, click, fill [seçici,değer], expect_text, expect_selector, expect_url_contains. Seçiciler kodundaki gerçek id/data-testid olsun; ekranın görünür durumlarını (boş, hata, dolu) ayrı eylem olarak yaz. Ekran yoksa `screens: []`.':
        '\n**Screen contract (REQUIRED if you added a screen/page/component):** report to the Tester what can be done on this screen with `payload.screens[]`; the server turns it into a Playwright scenario and takes a screenshot. Format: `{"id":"login","title":"Login","route":"/login","ready_selector":"#login-form","ac_refs":["AC-13"],"actions":[{"name":"valid-login","steps":[{"fill":["#email","a@b.com"]},{"click":"#submit"},{"expect_text":"Welcome"}]}]}`. Steps: goto, click, fill [selector,value], expect_text, expect_selector, expect_url_contains. Selectors must be the real id/data-testid in your code; write the visible states of the screen (empty, error, filled) as separate actions. If there is no screen, `screens: []`.',
    '. Senaryolar e2e/screens/ altında; E2E adımı her ekranı Playwright ile açıp ekran görüntüsü alır.':
        '. Scenarios are under e2e/screens/; the E2E step opens every screen with Playwright and takes a screenshot.',
    'yalnızca açılış':
        'opening only',
    'Test edilecek ekranlar: ':
        'Screens to test: ',
    'Ekran: {title}':
        'Screen: {title}',
    'Harcama: sprint {used:.0f} dk / {max_min} dk · {tok} / {max_tok} token':
        'Spend: sprint {used:.0f} min / {max_min} min · {tok} / {max_tok} tokens',
    'adım {a}/{b}':
        'step {a}/{b}',
    '{v:.1f} milyon':
        '{v:.1f} million',
    'sprint {n}':
        'sprint {n}',
    'Sprint {n} · ':
        'Sprint {n} · ',
    '  Giden mesaj — {frm} → {to}: {msg}':
        '  Outgoing message — {frm} → {to}: {msg}',
    '🗣 Toplantı {id} · {type} · sprint {n}':
        '🗣 Meeting {id} · {type} · sprint {n}',
    '{v} bin':
        '{v}k',
    '  Gelen mesaj — {frm} → {to}: {msg}':
        '  Incoming message — {frm} → {to}: {msg}',
    '✔ {agent} teslim etti':
        '✔ {agent} delivered',
    '  Doğrulama: {body}':
        '  Verification: {body}',
    '  Commit: {commit}':
        '  Commit: {commit}',
    '  Toplantı kaydı: {id}':
        '  Meeting record: {id}',
    '  Sıradaki: adım {n} · {role} · {label}':
        '  Next: step {n} · {role} · {label}',
    '⏸ Durdu: {reason}':
        '⏸ Stopped: {reason}',
    '  Yönetici: {todo}':
        '  Manager: {todo}',
    '⏸ Sprint BLOCKED: {reason} — {detail}':
        '⏸ Sprint BLOCKED: {reason} — {detail}',
    'Runner: son görülme {seen} · ':
        'Runner: last seen {seen} · ',
    ' (toplantı)':
        ' (meeting)',
    ' (yeniden kapsamlama)':
        ' (rescoping)',
    ' (görev kırılımı)':
        ' (task breakdown)',
    ': {n} dosya':
        ': {n} files',
    '  Karar {id}: {body}':
        '  Decision {id}: {body}',
    '  ❓ Soru {id} ({cat}{blocking}): {body} — öneri {rec}':
        '  ❓ Question {id} ({cat}{blocking}): {body} — recommendation {rec}',
    'FS-SC · proje {project} · durum {status}':
        'FS-SC · project {project} · status {status}',
    ' · koşu {run} {status}':
        ' · run {run} {status}',
    ' · etkin koşu yok':
        ' · no active run',
    '❓ Açık soru: {n} (engelleyici: {b}) — ':
        '❓ Open questions: {n} (blocking: {b}) — ',
    'güncel':
        'up to date',
    'istemci bekleniyor':
        'waiting for the client',
    ' · sprint {n} {status}':
        ' · sprint {n} {status}',
    'hiç':
        'never',
    'Son etkinlik:':
        'Recent activity:',
    '- Yok.':
        '- None.',
    ', engelleyici':
        ', blocking',
    '## Güncel karar durumu (FS-SC otomatik)':
        '## Current decision status (FS-SC automatic)',
    'Bu bölüm sunucu tarafından güncel kayıtlardan üretilir. Belgenin yazıldığı andaki "Onaysız konular" listesiyle çelişirse **bu bölüm geçerlidir**.':
        'This section is generated by the server from the current records. If it conflicts with the "Unapproved topics" list as of when the document was written, **this section prevails**.',
    '### Onaylı teknoloji yığını':
        '### Approved technology stack',
    '### Hâlâ bekleyen kararlar':
        '### Decisions still pending',
    '- Henüz onaylı teknoloji kalemi yok.':
        '- There is no approved technology item yet.',
    '### ADR ile karara bağlananlar':
        '### Decided with an ADR',
    '- Açık yönetici sorusu yok (belgede "onaysız" geçen diğer konular yalnızca ajan notudur).':
        '- There is no open manager question (other topics described as "unapproved" in the document are only agent notes).',
    '### Henüz oluşturulmamış yollar ("Çözüm yapısı" bölümünde geçenlerden)':
        '### Paths not created yet (among those mentioned in the "Solution structure" section)',
    ', ADR {adr}':
        ', ADR {adr}',
    # doc_sync: ajanın yazdığı bölüm başlığı eşleştirmesi (variants) için; tx() çağrısı değil
    "Çözüm yapısı": "Solution structure",
    '\n\n## Yönetici SEÇTİĞİ tasarım konsepti (bağlayıcı)\nKonsept {id} — {title}. Bu konseptin dili (renk, yerleşim, ton, bileşenler) dışına çıkma; alternatif konsept önerme.':
        "\n\n## Design concept CHOSEN by the manager (binding)\nConcept {id} — {title}. Do not leave this concept's language (colors, layout, tone, components); do not propose alternative concepts.",
    '\nYönetici notu: {note}':
        '\nManager note: {note}',
    '\n\n## Önceki teslim (revize edilen dosyalar)\nYalnızca yukarıdaki geri bildirimi uygula; istenmeyen hiçbir şeyi değiştirme, geri kalanı AYNEN koru (yeniden tasarlama).\n\n':
        '\n\n## Previous delivery (files being revised)\nApply only the feedback above; change nothing that was not asked for and keep everything else EXACTLY as is (do not redesign).\n\n',
    'KONSEPT {id} SEÇİLDİ ({title}). Dosya: {file}. Bu konsepti BİREBİR temel al: tam tasarım sistemini ve ekranları bu konseptin dilinde üret; başka konsept üretme, konsepti değiştirme.':
        "CONCEPT {id} CHOSEN ({title}). File: {file}. Base the work on this concept exactly: produce the full design system and the screens in this concept's language; do not produce other concepts and do not change the concept.",
    'Seçilecek konsept yok ya da onay bekleyen adım kalmadı.':
        'There is no concept to choose, or no step is waiting for approval any more.',
    ' Yönetici notu: {note}':
        ' Manager note: {note}',
    'Yönetici {id} konseptini seçti: {title}':
        'The manager chose concept {id}: {title}',
    'Tasarımcı en az 2 konsept sunmadı; revize isteyin ya da yeni konsept için not yazın.':
        'The designer did not present at least 2 concepts; request a revision or write a note for new concepts.',
    'Bu adım TASARIM KONSEPTİ turudur (kod değil): yönetici seçsin diye {n} FARKLI konsept sun ({ids}); renk, yerleşim ve ton belirgin farklı olsun. Her konsept için tek dosyalık, dışa bağımlılıksız (JS yok, harici kaynak yok) HTML+CSS ver: `<docs>/design/concepts/<kimlik>.html` (anahtar ekran; dolu, boş ve hata durumları aynı dosyada, \'Durum: ...\' başlıklı bölümlerle). Tam tasarım sistemini ve tüm ekranları ŞİMDİ üretme; yönetici birini seçince ona göre üretilecek. `payload.design.concepts[]` listesine her konsept için {{"id": "A", "title": "...", "summary": "1-2 cümle: ne farklı, kime uygun", "file": "<docs>/design/concepts/A.html"}} yaz. Onaylı teknoloji yığınına uy.':
        'This step is a DESIGN CONCEPT round (no code): present {n} DIFFERENT concepts ({ids}) for the manager to choose from; colors, layout and tone must differ clearly. For each concept give a single-file, dependency-free (no JS, no external resources) HTML+CSS file: `<docs>/design/concepts/<id>.html` (the key screen; filled, empty and error states in the same file, in sections titled \'State: ...\'). Do NOT produce the full design system and all screens now; they will be produced from the concept the manager picks. In `payload.design.concepts[]` list each concept as {{"id": "A", "title": "...", "summary": "1-2 sentences: what differs, who it suits", "file": "<docs>/design/concepts/A.html"}}. Follow the approved technology stack.',
    'Önce bir tasarım konsepti seçin (ya da revize isteyin); seçilmeden adım onaylanamaz.':
        'Choose a design concept first (or request a revision); the step cannot be approved before a concept is chosen.',
    'Sıfırlanacak onay bekleyen adım yok.':
        'There is no step waiting for approval to reset.',
    'Yeni talimatı yazın.':
        'Write the new instruction.',
    'ADIM SIFIRLANDI. Önceki tüm geri bildirimleri, önceki teslimi ve görev başlığındaki/açıklamasındaki kısıtlayıcı ifadeleri (ör. belirli bir konsept adı) YOK SAY. Yalnızca şu yeni talimata uy: ':
        'STEP RESET. IGNORE all earlier feedback, the previous delivery and any restrictive wording in the task title/description (e.g. a specific concept name). Follow only this new instruction: ',
    'Yönetici adım #{n} için sıfırlama istedi; {k} bekleyen düzeltme adımı silindi.':
        'The manager asked to reset step #{n}; {k} pending fix steps were removed.',
    'Bu adım TASARIM KONSEPTİ turudur (kod değil): yönetici seçsin diye {n} FARKLI konsept sun ({ids}); renk, yerleşim ve ton belirgin farklı olsun. Her konsept için tek dosyalık, dışa bağımlılıksız (JS yok, harici kaynak yok) HTML+CSS ver: `<docs>/design/concepts/<kimlik>.html` (anahtar ekran; dolu, boş ve hata durumları aynı dosyada, \'Durum: ...\' başlıklı bölümlerle). Tam tasarım sistemini ve tüm ekranları ŞİMDİ üretme; yönetici birini seçince ona göre üretilecek. `payload.design.concepts[]` listesine her konsept için {{"id": "A", "title": "...", "summary": "1-2 cümle: ne farklı, kime uygun", "file": "<docs>/design/concepts/A.html"}} yaz. Görev başlığında ya da açıklamasında belirli bir konsept adı geçse bile (ör. \'Concept A\') yönetici henüz seçim yapmadı: o ifadeyi YOK SAY ve {n} farklı konsept sun; tek bir konsepti ya da tek ekranı tekrar teslim etme. Onaylı teknoloji yığınına uy.':
        'This step is a DESIGN CONCEPT round (no code): present {n} DIFFERENT concepts ({ids}) for the manager to choose from; colors, layout and tone must differ clearly. For each concept give a single-file, dependency-free (no JS, no external resources) HTML+CSS file: `<docs>/design/concepts/<id>.html` (the key screen; filled, empty and error states in the same file, in sections titled \'State: ...\'). Do NOT produce the full design system and all screens now; they will be produced from the concept the manager picks. In `payload.design.concepts[]` list each concept as {{"id": "A", "title": "...", "summary": "1-2 sentences: what differs, who it suits", "file": "<docs>/design/concepts/A.html"}}. Even if the task title or description names a specific concept (e.g. \'Concept A\'), the manager has not chosen yet: IGNORE that wording and present {n} different concepts; do not deliver a single concept or a single screen again. Follow the approved technology stack.',
    "Adım #{n} çakışıyor: revize sonrası teslim öncekiyle %{pct} aynı; ajan talimatınızı uygulamıyor ya da görev açıklamasıyla çelişiyor olabilir. Nasıl çözelim? (Yeni talimatı 'Diğer' ile yazabilirsiniz; adım o talimatla sıfırdan başlar.)":
        "Step #{n} conflicts: after the revision the delivery is {pct}% identical to the previous one; the agent may not be applying your instruction or it may contradict the task description. How should we resolve it? (Write the new instruction with 'Other'; the step restarts from scratch with it.)",
    "{issue} aynı noktada tekrar tekrar takılıyor: {why} Nasıl devam edelim? (Kendi talimatınızı 'Diğer' ile yazabilirsiniz; not olarak eklenir ve koşu sürer.)":
        "{issue} keeps getting stuck at the same point: {why} How should we proceed? (Write your own instruction with 'Other'; it is added as a note and the run continues.)",
    'Yönetici işi atlamayı seçti ({id}); iş sprint kapanışında taşınacak.':
        'The manager chose to skip the work ({id}); it will be carried over at sprint close.',
    'Sıfırla: adımı baştan başlat (görev açıklamasındaki kısıtlayıcı ifadeler ve önceki teslim yok sayılır; son revize isteğiniz tek talimat olur)':
        'Reset: restart the step from scratch (restrictive wording in the task description and the previous delivery are ignored; your last revision request becomes the only instruction)',
    'Bu teslimi olduğu gibi kabul et (onay penceresinde onaylarsınız)':
        'Accept this delivery as it is (you approve it in the approval window)',
    'İşi atla ve koşuyu sürdür (bu işin bekleyen adımları silinir, iş sprint kapanışında taşınır)':
        'Skip the work and continue the run (its pending steps are removed; it is carried over at sprint close)',
    'Koşu duraklı kalsın: elle müdahale edeceğim':
        'Keep the run paused: I will intervene manually',
    'Aynı isteği tekrarlamak aynı sonucu verir ve token harcar; sıfırlama eski bağlamı atar. Karar yöneticidir.':
        "Repeating the same request gives the same result and spends tokens; a reset discards the old context. The decision is the manager's.",
    'Aynı işi bir kez daha denemek aynı sonucu verir; işi taşımak diğer işlerin ilerlemesini sağlar. Karar yöneticidir.':
        "Trying the same work once more gives the same result; carrying it over lets the other work progress. The decision is the manager's.",
    'Yönetici işi atlamayı seçti.':
        'The manager chose to skip the work.',
    'Teslim, revize öncesindeki teslimle %{pct} aynı: ajan talimatı uygulamamış olabilir. Çakışma sorusu açıldı.':
        'The delivery is {pct}% identical to the one before the revision: the agent may not have applied the instruction. A conflict question was opened.',
    "Aynı revize isteği daha önce verildi ve sonuç vermedi; tekrarlamak yerine 'Sıfırla' ile yeni bir talimat yazın.":
        "The same revision request was already given and did not help; instead of repeating it, write a new instruction with 'Reset'.",
    'Mimar işi bölsün ya da yaklaşımı değiştirsin (yalnızca iş çok büyükse işe yarar; bu hata bölmekle geçmeyebilir)':
        'Let the architect split the work or change the approach (only helps when the work is too big; this error may not go away by splitting)',
    "Bu takılma iş büyüklüğünden değil doğrulama ya da ortamdan geliyor gibi: bölmek aynı hatayı tekrarlar. İşi taşımak diğer işlerin ilerlemesini sağlar; bildiğiniz somut bir düzeltme varsa 'Diğer' ile yazın (geliştiriciye düzeltme adımı olur). Karar yöneticinindir.":
        "This looks caused by verification or the environment, not by the size of the work: splitting would repeat the same error. Carrying the work over lets the rest progress; if you know a concrete fix, write it with 'Other' (it becomes a fix step for the developer). The decision is the manager's.",
    ' (teşhis)':
        ' (diagnosis)',
    'Teşhis: {title}':
        'Diagnosis: {title}',
    'Takılan işin hata çıktısını okuyup gerçek nedeni arıyorum.':
        "Reading the stuck work's error output to find the real cause.",
    'Takılma nedenini teşhis ediyor':
        'Diagnosing why the work is stuck',
    'Düzeltme uygulanır ya da yönetici seçeneklerle sorulur':
        'The fix is applied, or the manager is asked with options',
    'kısa neden kodu (ör. missing_script, foreign_test, wrong_path)':
        'short cause code (e.g. missing_script, foreign_test, wrong_path)',
    'Gerçek neden, kanıtıyla (hangi dosya/çıktı satırı), 1-3 cümle':
        'The real cause with its evidence (which file/output line), 1-3 sentences',
    'neden bu seçenek önerildi':
        'why this option is recommended',
    '# Takılma teşhisi: {title} ({issue})':
        '# Stuck diagnosis: {title} ({issue})',
    'İş birkaç denemeden sonra hâlâ başarısız. Görevin: hatanın GERÇEK nedenini bul ve gerçek çözümleri seçenek olarak sun. İşi bölmek yalnızca iş tek yanıta sığmayacak kadar büyükse çözümdür; doğrulama/ortam/yol/betik hatasını bölmek çözmez.':
        'The work still fails after several attempts. Your task: find the REAL cause of the error and present real solutions as options. Splitting the work is a solution only when the work is too big for one response; splitting does not fix a verification/environment/path/script error.',
    'Kurallar: `recommended` seçeneğin doğrudan uygulanır, kimseye sorulmaz; alternatifleri kayıt için ver. Yalnızca karar gerçekten yöneticinin ise (kapsam, para, dış etki) `needs_manager: true` yaz. En az biri hatayı doğrudan çözen `fix` olsun (`role` ve geliştiriciye verilecek somut `instruction`: hangi dosyada ne değişecek). Başka işin kırdığı testte düşüyorsa (kök neden bu işin dışında) `task` sun: ilişkili, öncelikli yeni bir hata görevi (`role`, `instruction`, `priority` P0-P2, kısa `title`); bu iş ona bağlanıp beklemeye alınır. `recommended` hatayı gerçekten çözen seçenek olsun, en kolayı değil. Kanıtsız tahmin yapma: nedeni çıktıdaki satırla göster.':
        'Rules: your `recommended` option is applied directly, nobody is asked; give the alternatives for the record. Write `needs_manager: true` only when the decision really belongs to the manager (scope, money, external effect). At least one must be a `fix` that solves the error directly (`role` and a concrete `instruction` for the developer: which file changes how). If the root cause is outside this item (it fails on a test another task broke), offer a `task`: a linked, prioritized new bug task (`role`, `instruction`, `priority` P0-P2, short `title`); this item is tied to it and put on hold. `recommended` must be the option that really solves the error, not the easiest one. Do not guess without evidence: show the cause with a line from the output.',
    'Takılma teşhis edildi: {diag}':
        'Stuck work diagnosed: {diag}',
    'Hatanın nedenini inceledim ve seçenekleri hazırladım.':
        'I examined the cause of the error and prepared the options.',
    'yöneticiye gösterilecek kısa çözüm cümlesi':
        'short solution sentence shown to the manager',
    'geliştiriciye verilecek somut talimat: hangi dosyada ne değişecek':
        'concrete instruction for the developer: which file changes how',
    'İşi sonraya taşı (gerekçe)':
        'Carry the work over (give the reason)',
    'Dur, ben bakacağım':
        'Stop, I will look into it',
    'Daha önce otomatik denenen düzeltme sayısı: {n}. Aynı düzeltmeyi tekrar önerme; farklı bir kök neden ya da yaklaşım bul.':
        'Automatic fixes tried before: {n}. Do not propose the same fix again; find a different root cause or approach.',
    '## Başarısızlık (sunucu)':
        '## Failure (server)',
    '## Son izler':
        '## Recent traces',
    '## Başarısız doğrulama çıktısı':
        '## Failed verification output',
    "Adım #{n} takıldı: «{title}». Teşhis: {diag} Nasıl ilerleyelim? (Kendi talimatınızı 'Diğer' ile yazabilirsiniz.)":
        "Step #{n} is stuck: «{title}». Diagnosis: {diag} How should we proceed? (You can write your own instruction with 'Other'.)",
    'neden belirlenemedi':
        'cause could not be determined',
    'Kural tabanlı teşhis (model teşhisi alınamadı). Karar yöneticinindir.':
        "Rule-based diagnosis (the model diagnosis was not available). The decision is the manager's.",
    'Düzeltme adımı aç: {fix}':
        'Open a fix step: {fix}',
    "package.json'da '{name}' betiği yok":
        "package.json has no '{name}' script",
    'package.json\'a eksik "{name}" betiğini ekle; mevcut betikleri silme ve testleri zayıflatma.':
        'Add the missing "{name}" script to package.json; do not delete existing scripts or weaken tests.',
    'tasarım teslimi denetimden geçmedi':
        'the design delivery did not pass the check',
    'Tasarım denetiminin bildirdiği eksikleri gider: {detail}. Yalnızca bu teslimin yazdığı ekranları düzelt.':
        'Fix the gaps reported by the design check: {detail}. Fix only the screens this delivery wrote.',
    'uygulama başlamıyor ya da sağlık adresi yanıt vermiyor':
        'the app does not start or the health URL does not respond',
    "Çalıştırma komutunu ve sağlık adresini düzelt: package.json'daki var olan başlatma betiğini kullan.":
        'Fix the run command and the health URL: use the existing start script in package.json.',
    'lint hatası':
        'lint error',
    'Lint hatalarını kök nedeninden düzelt: {detail}. Kuralları kapatma.':
        'Fix the lint errors at their root cause: {detail}. Do not disable rules.',
    'test başarısız':
        'test failed',
    'Başarısız testi kök nedeninden düzelt: {detail}. Testi silme ya da zayıflatma.':
        'Fix the failing test at its root cause: {detail}. Do not delete or weaken the test.',
    'Atla: iş sonraya taşınsın (sprint kapanışında taşınır)':
        'Skip: carry the work over (carried over at sprint close)',
    '`diagnosis` gerçek nedeni kanıtıyla anlatmalı (en az bir cümle).':
        '`diagnosis` must explain the real cause with evidence (at least one sentence).',
    '`options[]` 3-4 (en az 1, en çok 4) somut seçenek içermeli.':
        '`options[]` must contain 3-4 (at least 1, at most 4) concrete options.',
    'En az bir seçenek hatayı doğrudan çözen `fix`/`task` ya da `stop` olmalı.':
        'At least one option must be a `fix`/`task` that solves the error directly, or a `stop`.',
    'Teşhis: {label}.':
        'Diagnosis: {label}.',
    'Mimar işi bölsün ya da yaklaşımı değiştirsin':
        'Let the architect split the work or change the approach',
    'Seçenek anahtarları A-D arasında ve benzersiz olmalı.':
        'Option keys must be A-D and unique.',
    'Seçenek `kind` değeri {kinds} olmalı.':
        'Option `kind` must be {kinds}.',
    'Her seçeneğin `label` metni olmalı.':
        'Every option needs a `label` text.',
    '`fix` ve `task` seçeneği için `role` ({roles}) ve somut bir `instruction` (ne düzeltilecek) zorunlu.':
        'A `fix` or `task` option requires a `role` ({roles}) and a concrete `instruction` (what to fix).',
    '## Bu projede daha önce takılanlar (aynı çıkmaz sokağı önerme)':
        '## Earlier stuck cases in this project (do not propose the same dead end)',
    "{svc}: önizleme `{run}` çalıştırıyor ama {cwd}/package.json'da `{script}` betiği yok (var olanlar: {have}).":
        '{svc}: the preview runs `{run}` but {cwd}/package.json has no `{script}` script (existing: {have}).',
    "{cwd}/package.json'a `{script}` betiğini ekle ve uygulamanın gerçekten açılması için gereken bağımlılıkları/giriş dosyalarını (bundler, index.html, yapılandırma) tamamla; sonra PORT ortam değişkenini okuyup {port} portunda yanıt versin.":
        'Add the `{script}` script to {cwd}/package.json and complete what the app needs to really start (bundler, index.html, configuration); it must read the PORT environment variable and answer on port {port}.',
    '{svc}: devops/docker-compose.yml içinde {port} portunu yayınlayan servis yok; docker modunda bu servis hiç başlamaz.':
        '{svc}: no service in devops/docker-compose.yml publishes port {port}; in docker mode this service never starts.',
    "devops/docker-compose.yml'e {svc} servisini ekle ({port} portunu yayınlasın, Dockerfile devops/ altında olsun) ya da bu servisi süreç modunda çalışacak şekilde önizleme tanımına işle.":
        'Add the {svc} service to devops/docker-compose.yml (publish port {port}, keep the Dockerfile under devops/) or define this service as a process-mode service in the preview definition.',
    '[FS-SC] Önizleme: {svc} servisi çalışamıyor ({code})':
        '[FS-SC] Preview: service {svc} cannot start ({code})',
    'Neden: {detail}':
        'Why: {detail}',
    'Önizlemede {svc} servisinin sağlık adresi yanıt verir':
        'In the preview the health address of the {svc} service answers',
    'Önizleme ön kontrolü açtı: {detail}':
        'Preview readiness check opened this: {detail}',
    'Düzelt: {owner} işinin kırdığı test(ler) ({files})':
        'Fix: test(s) broken by {owner} ({files})',
    'Şu test(ler) başarısız ve {blocked} işini engelliyor: {files}. {owner} işinin teslimidir. Testi kök nedeninden yeşile çevir (testi silme/zayıflatma); başka işlerin kodunu bozma.':
        'These test(s) fail and block {blocked}: {files}. They are the delivery of {owner}. Make the test green at its root cause (do not delete or weaken it); do not break other work.',
    'başka işin kırığı':
        'a test broken by other work',
    '- {file}: bu teslimin dosyaları arasında {inmine}; teslim eden: {owners}; başka işlerde de düştü: {failed}':
        '- {file}: among this delivery\'s files: {inmine}; delivered by: {owners}; also failed in other items: {failed}',
    'VAR':
        'YES',
    'YOK':
        'NO',
    'bilinmiyor':
        'unknown',
    '- Bu işte düzeltme turu: {f}, yeniden kapsamlama: {r}, aynı hata imzasının tekrarı: {n}':
        '- Fix rounds on this item: {f}, re-scopes: {r}, repeats of the same error signature: {n}',
    '## Kanıt paketi (sunucu doğruladı: kırık testi kim teslim etti, işin durumu, önceki denemeler)':
        '## Evidence pack (verified by the server: who delivered the broken test, the item state, earlier attempts)',
    '{n}. taşımadan sonra planlamadan çıkarıldı (karantina); diğer işlerle devam ediliyor.':
        'Removed from planning after the {n}th carry-over (quarantine); carrying on with other work.',
    '{issue} «{title}» {n} kez taşındı ve planlamadan çıkarıldı. Diğer işlerle devam ediliyor; bununla ne yapalım?':
        '{issue} "{title}" was carried over {n} times and taken out of planning. We carry on with other work; what should we do with it?',
    'Park halinde kalsın; diğer işlerle devam et (önerilen)':
        'Keep it parked; carry on with other work (recommended)',
    'Mimar şimdi yeniden kapsamlasın ve karantinadan çıksın':
        'Let the architect re-scope it now and leave quarantine',
    'Karantinayı kaldır: planlayıcı normal seçsin':
        'Remove the quarantine: let the planner pick it normally',
    'Aynı işi tekrar denemek sprintleri tüketti. Şimdiye kadar denenenler:':
        'Trying the same work again used up the sprints. Tried so far:',
    'Yönetici karantinayı kaldırdı ({id}).':
        'The manager removed the quarantine ({id}).',
    '{n} kez taşındı: {why}':
        'Carried over {n} times: {why}',
    '{n} iş aynı testte düşüyor ({files}); bu test {owner} işinin teslimi.':
        '{n} items fail on the same test ({files}); that test is the delivery of {owner}.',
    'Not: origin=DIAGNOSIS olan işler sunucunun bulduğu olgulardır (kırık test, çalışmayan önizleme servisi); rolünü, önceliğini ve bu sprintte öne alınıp alınmayacağını sen belirle.':
        'Note: items with origin=DIAGNOSIS are facts the server found (a broken test, a preview service that cannot start); you decide their role, priority and whether they come first in this sprint.',
    'Bu iş zaten bir takip görevi; yenisi açılmadı (zincir koruması).':
        'This item is already a follow-up task; no new one was opened (chain guard).',
    'Aynı test(ler) için açık takip görevi var ({id}); ona bağlandı.':
        'An open follow-up task exists for the same test(s) ({id}); linked to it.',
    'Bu koşuda takip görevi sınırı ({n}) doldu; yenisi açılmadı.':
        'The follow-up task limit ({n}) for this run is reached; no new one was opened.',
    'Doğrulama başka işte ({other}) kırılan testte düştü: {detail}':
        'Verification failed on a test broken by another item ({other}): {detail}',
    'Teşhis: {diag} → tek öneri ({kind}) soru sorulmadan uygulandı.':
        'Diagnosis: {diag} -> the single proposal ({kind}) was applied without asking.',
    'Düzeltme: {title}':
        'Fix: {title}',
    'Aynı kırık test için açık görev var ({id}); bu iş ona bağlandı, yeni teşhis yapılmadı.':
        'An open task already covers the same broken test ({id}); this item is linked to it, no new diagnosis.',
    'Aynı kırık test için soru açık ({id}); karar gelene kadar bu iş bekliyor, yeni teşhis yapılmadı.':
        'A question is open for the same broken test ({id}); this item waits for that decision, no new diagnosis.',
    '- Bu test(ler) için açık görev zaten var: {id} «{title}» ({status}); aynı düzeltmeyi bu işte tekrarlama, ona bağlanmayı öner.':
        '- An open task already exists for these test(s): {id} "{title}" ({status}); do not repeat that fix here, propose linking to it.',
    'Teşhis: {diag} → önerilen seçenek ({kind}) uygulandı, soru sorulmadı.':
        'Diagnosis: {diag} -> the recommended option ({kind}) was applied, nobody was asked.',
    'Bu koşuda bu iş için teşhis tavanı ({n}) doldu; iş sprint kapanışında taşınacak.':
        'The diagnosis cap ({n}) for this item in this run is reached; it will be carried over at sprint close.',
    'Bu koşuda bu iş için düzeltme adımı tavanı ({n}) doldu; iş sprint kapanışında taşınacak.':
        'The fix-step cap ({n}) for this item in this run is reached; it will be carried over at sprint close.',
    '## Yönetici talimatı (bu sprint için, bağlayıcı; {id})':
        '## Manager instruction (for this sprint, binding; {id})',
    '- Bu sprintte düşen testler: {files}':
        '- Tests failing in this sprint: {files}',
    '- {file} için açık düzeltme görevi: {ids}':
        '- Open fix task for {file}: {ids}',
    '## Devre kesici kanıtı (aynı sorun sprintler boyunca sürüyor: {detail})':
        '## Circuit-breaker evidence (the same problem persists across sprints: {detail})',
    'Bu sprintin taahhüdü önce bu kök nedeni kapatmalı; kök nedeni çözen açık görevler varsa onları al, yeni özellik alma.':
        "This sprint's commitment must close that root cause first; take the open tasks that fix it, no new feature.",
    'Aynı sorun sprintler boyunca sürüyor: kanıt sonraki planlama toplantısına girdi olarak verildi.':
        'The same problem persists across sprints: the evidence was given to the next planning meeting as input.',
    'İş zaten geçti; teşhis uygulanmadı (done is done).':
        'The item already passed; the diagnosis was not applied (done is done).',
    '{done} ile aynı kırık testi kapsıyordu; {done} geçti, bu iş kopya olarak kapatıldı.':
        'Covered the same broken test as {done}; {done} passed, this item is closed as a duplicate.',
    '- {file} zaten düzeltildi: {ids} (DONE); bu test için yeni görev açma, hâlâ düşüyorsa neden farklıdır':
        '- {file} is already fixed: {ids} (DONE); open no new task for this test, if it still fails the cause is different',
    'Bu test için bu koşuda zaten {n} takip görevi denendi; yenisi açılmadı (zincir koruması).':
        'Already {n} follow-up task(s) tried for this test in this run; no new one was opened (chain guard).',
    '## Düşen testin ve yüklediği kodun içeriği':
        '## Source of the failing test and of the code it loads',
    'Önce testin ne beklediğini oku, sonra kodun gerçekte ne yaptığını: farkı tarif et ve düzeltmeyi bu iki dosyaya göre yaz.':
        'First read what the test expects, then what the code really does: describe the difference and write the fix against these two files.',
    'Kök neden düzeltmesi: {title}':
        'Root cause fix: {title}',
    'Neden ({id} takıldı): {why}':
        'Why ({id} got stuck): {why}',
    '{id} işinin doğrulaması bu sebeple artık düşmez':
        'The verification of {id} no longer fails for this reason',
    'Takılma sebebi ({source}): {why}':
        'Reason it got stuck ({source}): {why}',
    '(aynı iş zaten açık ya da yeni iş açılamadı)':
        '(the same work is already open or no new task could be opened)',
    'Takılma nedeni modele teşhis ettiriliyor: {detail}':
        'Having the model diagnose why the work is stuck: {detail}',
    'otomatik teşhis':
        'automatic diagnosis',
    'Teşhis: {diag} → düzeltme adımı otomatik açıldı (soru sorulmadı).':
        'Diagnosis: {diag} → fix step opened automatically (no question asked).',
    'Aynı düzeltme daha önce denendi ya da öneri bir karar gerektiriyor; karar yöneticinindir.':
        "The same fix was tried before or the recommendation needs a decision; the decision is the manager's.",
    'Neden belirlendi ve önerilen çözüm hatayı doğrudan hedefliyor; bölmek aynı hatayı tekrarlardı. Karar yöneticinindir.':
        "The cause was identified and the recommended fix targets the error directly; splitting would repeat the same error. The decision is the manager's.",
    "Hatanın nedenini otomatik belirleyemedim; genel bir çözüm uydurmuyorum (bölmek aynı hatayı tekrarlar). Hata çıktısına bakıp 'Diğer' ile somut bir talimat yazın ya da durdurun. Karar yöneticinindir.":
        "I could not determine the cause automatically; I am not inventing a generic fix (splitting would repeat the same error). Look at the error output and write a concrete instruction with 'Other', or stop. The decision is the manager's.",
    'Şimdiye kadar denenenler:':
        'Tried so far:',
    '## SON TEŞHİS: bu işte önceki denemeler başarısız oldu. Önce neden başarısız olduklarını açıkla (hangi düzeltme neden işe yaramadı), sonra daha önce denenenden FARKLI çözümler sun.':
        '## FINAL DIAGNOSIS: earlier attempts on this work failed. First explain why they failed (which fix did not work and why), then offer solutions DIFFERENT from what was already tried.',
    'model teşhisi alınamadı':
        'model diagnosis was not available',
    'Hata çıktısını oku, kök nedeni bul ve düzelt: {detail}. Testleri ve denetimleri silme ya da zayıflatma.':
        'Read the error output, find the root cause and fix it: {detail}. Do not delete or weaken tests and checks.',
    'Denenen düzeltme adımı: {f}, yeniden kapsamlama: {r}':
        'Fix steps tried: {f}, rescopes: {r}',
    'Son hata: {detail}':
        'Last error: {detail}',
    'Şu test(ler) başarısız ve {n} başka işi engelliyor: {files}. Testi kök nedeninden yeşile çevir (silme/zayıflatma yok); başka işlerin kodunu bozma.':
        "These test(s) fail and block {n} other tasks: {files}. Turn the test green at its root cause (no deleting or weakening); do not break other tasks' code.",
    '{n} iş aynı testte düşüyor ({files}); bu test {owner} işinin teslimi. Tek tek denemek aynı hatayı tekrarlar. Nasıl ilerleyelim?':
        '{n} tasks fail on the same test ({files}); this test is delivered by {owner}. Trying them one by one repeats the same error. How should we proceed?',
    'Engellenen işler: {ids}. Ortak kırık çözülmeden bu işler doğrulanamaz ve her deneme token harcar.':
        'Blocked tasks: {ids}. These tasks cannot be verified until the shared breakage is fixed, and every attempt spends tokens.',
    'Önce {owner} işindeki kırığı düzelt (düzeltme adımı öne alınır, engellenen işler sonra denenir)':
        'Fix the breakage in {owner} first (the fix step is moved to the front; the blocked tasks are tried afterwards)',
    'Devam et: engellenen işler de sprint kapanışında taşınsın':
        'Continue: the blocked tasks are carried over at sprint close too',
    "Zincir durdu: {detail}. Aynı sorun art arda sprintlerde sürdüğü için yeni sprint kendiliğinden başlamadı. Nasıl devam edelim? (Kendi talimatınızı 'Diğer' ile yazabilirsiniz; not olarak eklenir ve sprint başlar.)":
        "The chain stopped: {detail}. Because the same problem persisted across consecutive sprints the next sprint did not start by itself. How should we proceed? (You can write your own instruction with 'Other'; it is added as a note and the sprint starts.)",
    'Sprint {n} otomatik başlasın: kapanışta açılan öncelikli (P0) hata işleri ilk sırada planlanır, aynı sorun çözülmeden yeni özellik alınmaz':
        'Start sprint {n} automatically: priority (P0) bug items opened at close are planned first, and no new feature is taken until the same problem is solved',
    'Duraklı kalsın: elle müdahale edeceğim':
        'Keep it paused: I will intervene manually',
    'Sorunun nedeni sprint kapanışında P0 hata işine dönüştürüldü; bir sonraki sprint önce onu çözer. Aynı sonuç sürerse devre kesici yeniden sorar. Karar yöneticinindir.':
        "The cause was turned into a P0 bug item at sprint close; the next sprint solves it first. If the same result persists the circuit breaker asks again. The decision is the manager's.",
    'Sprint {n} {status}: {done}/{total} iş tamamlandı.':
        'Sprint {n} {status}: {done}/{total} items completed.',
    'Koşu bitti, sonraki sprint henüz başlamadı':
        'The run finished and the next sprint has not started yet',
    'Proje tamamlandı':
        'Project completed',
    'Cevabınızı bekleyen soru var':
        'A question is waiting for your answer',
    'Zincir durdu':
        'Chain stopped',
    'Arayüz senaryoları kaldı ve web arayüzü için verification.client_run / client_url tanımlı değil: arayüz hiç başlatılmadı.':
        'UI scenarios failed and no verification.client_run / client_url is defined for the web client: the UI was never started.',
    'verification.client_run ve client_url tanımlı; web arayüzü başlar ve adresi yanıt verir':
        'verification.client_run and client_url are defined; the web client starts and its address responds',
    'Önizleme tanımı kaydedildi; panodan başlatılabilir.':
        'The preview definition was saved; it can be started from the dashboard.',
    'Önizleme tanımı yok: DevOps tanımlasın ya da önerilen tanımı kaydedin.':
        'There is no preview definition: let DevOps define it or save the suggested one.',
    'Geçerli servis yok: her servis için `run` komutu ve `port` zorunlu.':
        'No valid service: every service needs a `run` command and a `port`.',
    'Komut izin listesinde değil: {cmd}':
        'Command is not on the allowlist: {cmd}',
    "FS-SC bir konteynerin içinde çalışıyor ve Docker motoru yok: komut bağlı Claude oturumuna iletildi, orada çalıştırıp sonucu bildirir. İstersen aşağıdaki komutu kendin de çalıştırabilirsin; servisler hazır olunca bu sayfa otomatik görür.": "FS-SC runs inside a container and has no Docker engine: the command was handed to the connected Claude session, which runs it there and reports back. You can also run the command below yourself; this page sees the services when they are ready.",
    "Önizleme senin bilgisayarında çalışıyor: durdurma komutu bağlı Claude oturumuna iletildi (ya da aşağıdaki 'Durdur' komutunu kendin çalıştır).": "The preview runs on your computer: the stop command was handed to the connected Claude session (or run the 'Stop' command below yourself).",
    "FS-SC bir konteynerin içinde çalışıyor ve Docker motoru yok: aşağıdaki talimatı bilgisayarında uygula; servisler hazır olunca bu sayfa otomatik görür.": "FS-SC runs inside a container and has no Docker engine: follow the instructions below on your computer; this page sees the services automatically when they are ready.",
    "Önizleme projenin kendi Docker ortamıdır ve bilgisayarında çalışır:\n1. Bilgisayarında bir terminal aç (PowerShell, cmd ya da bash); Docker Desktop açık olmalı.\n2. 'Başlat / derle' komutunu çalıştır. İlk seferde imajlar derlenir, birkaç dakika sürebilir.\n3. Servisler hazır olunca bu sayfada 'çalışıyor' görünür; adreslerden uygulamayı aç.\n4. Hata olursa 'Günlük' komutunun çıktısına bak; sorunu 'DevOps'a sor' düğmesiyle ekibe ilet. Durdurmak için 'Durdur' komutunu çalıştır.": "The preview is the project's own Docker environment and runs on your computer:\n1. Open a terminal on your computer (PowerShell, cmd or bash); Docker Desktop must be running.\n2. Run the 'Start / build' command. The first time the images are built, which can take a few minutes.\n3. When the services are ready this page shows them as 'running'; open the app from the addresses.\n4. If something fails, read the output of the 'Logs' command and pass the problem to the team with the 'Ask DevOps' button. To stop, run the 'Stop' command.",
    "Önizleme (projenin Docker ortamı) çalışmıyor: {down}. Başlatma komutu: {cmd}": "The preview (the project's Docker environment) is not running: {down}. Start command: {cmd}",
    "E2E koşamadım: {why}": "I could not run E2E: {why}",
    "FS-SC konteynerde olduğundan uygulamayı kendi içinde başlatmaz; önizleme ortamı bilgisayarda çalışmalı (Önizleme sayfası: talimat ve komutlar).": "Because FS-SC runs in a container it does not start the app itself; the preview environment must run on the computer (Preview page: instructions and commands).",
    "Başlatma komutu başarısız: {out}": "The start command failed: {out}",
    "SUNUCU İŞLERİ (host_actions): yanıttaki `host_actions` listesi senin kabuğunda çalıştırılacak komutları içerir (FS-SC konteynerde, Docker motoru yok). Her biri için: komutu AYNEN çalıştır (değiştirme, ek komut ekleme), bitince `report_host_action(action_id, ok, exit_code, output)` ile sonucu bildir (output: çıktının son satırları). Kabuğun yoksa ya da komut onaylanmadıysa ok=false ve nedenini output'a yaz; kullanıcıya soru sorma. Bunları adımından önce yap; koşu IDLE/BLOCKED olsa bile.": "SERVER JOBS (host_actions): the `host_actions` list of the reply holds commands to run in YOUR shell (FS-SC runs in a container without a Docker engine). For each one: run the command EXACTLY as given (do not change it or add commands), then report the result with `report_host_action(action_id, ok, exit_code, output)` (output: the last lines of its output). If you have no shell or the command was not approved, report ok=false and the reason in output; do not ask the user. Do these before your step, even when the run is IDLE/BLOCKED.",
    "Bilinmeyen sunucu işi: {id}": "Unknown server job: {id}",
    "Bu iş zaten bildirildi.": "This job was already reported.",
    "FS-SC konteynerde çalışıyor; önizleme projenin kendi Docker ortamı olmalı: devops/docker-compose.yml yaz (önizleme tanımındaki her servis için).": "FS-SC runs in a container; the preview must be the project's own Docker environment: write devops/docker-compose.yml (one service for every service of the preview definition).",
    "Önizleme için devops/docker-compose.yml yok; FS-SC konteynerde olduğundan uygulamayı kendi içinde çalıştırmaz. DevOps görevi açıldı.": "There is no devops/docker-compose.yml for the preview; because FS-SC runs in a container it does not run the app itself. A DevOps task was opened.",
    'Süreç beklenmedik biçimde kapandı.':
        'The process exited unexpectedly.',
    'Zaman aşımı ({secs} sn)':
        'Timed out ({secs} s)',
    'docker compose başarısız: {out}':
        'docker compose failed: {out}',
    '{step} başarısız: {out}':
        '{step} failed: {out}',
    'Önizleme ortamını tanımla: servisler, komutlar, portlar, sağlık adresleri':
        'Define the preview environment: services, commands, ports, health URLs',
    'Yönetici o ana kadar geliştirilen uygulamayı elle deneyebilmeli. Teslim zarfındaki `payload.preview` alanına önizleme tanımını yaz (servisler: backend, web arayüzü; her biri için `run`, `port`, `health_path`, gerekiyorsa `install`/`build` ve `cwd`; ayrıca test kullanıcısı). Var olan package.json betiklerini kullan; web arayüzünün başlatma betiği yoksa ekle.':
        "The manager must be able to try the app built so far by hand. In the delivery envelope's `payload.preview` field write the preview definition (services: backend, web client; for each `run`, `port`, `health_path`, if needed `install`/`build` and `cwd`; also a test user). Use the existing package.json scripts; add a start script for the web client if it has none.",
    "Önizleme tanımı kayıtlı; panodan Başlat'a basınca her servisin sağlık adresi yanıt verir":
        "The preview definition is saved; pressing Start on the dashboard makes every service's health URL respond",
    '`payload.preview` (isteğe bağlı, DevOps): yöneticinin uygulamayı elle deneyebileceği önizleme ortamı tanımı: {"services":[{"name":"backend","cwd":"apps/backend","install":"npm install","build":"","run":"npm start","port":3000,"health_path":"/health"},{"name":"web","cwd":"apps/web","install":"npm install","run":"npm run dev -- --port 5173 --host 127.0.0.1","port":5173,"health_path":"/"}],"test_user":{"username":"...","password":"...","role":"..."},"mode":"auto","auto_refresh":true}. Her servis için `run` ve `port` zorunlu; `run` var olan betikleri kullansın (package.json\'da olmayan betik yazma); servis PORT ortam değişkenini okumalı.':
        '`payload.preview` (optional, DevOps): definition of the preview environment in which the manager can try the app by hand: {"services":[{"name":"backend","cwd":"apps/backend","install":"npm install","build":"","run":"npm start","port":3000,"health_path":"/health"},{"name":"web","cwd":"apps/web","install":"npm install","run":"npm run dev -- --port 5173 --host 127.0.0.1","port":5173,"health_path":"/"}],"test_user":{"username":"...","password":"...","role":"..."},"mode":"auto","auto_refresh":true}. `run` and `port` are required for every service; `run` must use existing scripts (do not write a script that is not in package.json); the service must read the PORT environment variable.',
    'Yönetici önizleme ortamının hemen tanımlanmasını istedi.':
        'The manager asked for the preview environment to be defined right away.',
    'Önizleme tanımı şu uygulamaları kapsamıyor, ekle: {apps}.':
        'The preview definition does not cover these applications, add them: {apps}.',
    'Yönetici notu: {note}':
        'Manager note: {note}',
    'Yönetici önizleme görevine not ekledi.':
        'The manager added a note to the preview task.',
    '`payload.preview` (isteğe bağlı, DevOps): yöneticinin uygulamayı elle deneyebileceği önizleme ortamı tanımı: {"services":[{"name":"backend","cwd":"apps/backend","install":"npm install","build":"","run":"npm start","port":3000,"health_path":"/health"},{"name":"web","cwd":"apps/web","install":"npm install","run":"npm run dev -- --port 5173 --host 127.0.0.1","port":5173,"health_path":"/"}],"test_user":{"username":"...","password":"...","role":"..."},"mode":"auto","auto_refresh":true}. Her servis için `run` ve `port` zorunlu; `run` var olan betikleri kullansın (package.json\'da olmayan betik yazma); servis PORT ortam değişkenini okumalı. apps/ altındaki ÇALIŞTIRILABİLİR HER uygulamayı kapsa (backend VE web arayüzü): web arayüzünün başlatma betiği yoksa package.json\'a ekle (ör. `dev`), böylece yönetici arayüzü tarayıcıda açabilir.':
        '`payload.preview` (optional, DevOps): definition of the preview environment in which the manager can try the app by hand: {"services":[{"name":"backend","cwd":"apps/backend","install":"npm install","build":"","run":"npm start","port":3000,"health_path":"/health"},{"name":"web","cwd":"apps/web","install":"npm install","run":"npm run dev -- --port 5173 --host 127.0.0.1","port":5173,"health_path":"/"}],"test_user":{"username":"...","password":"...","role":"..."},"mode":"auto","auto_refresh":true}. `run` and `port` are required for every service; `run` must use existing scripts (do not write a script that is not in package.json); the service must read the PORT environment variable. Cover EVERY runnable application under apps/ (backend AND web UI): if the web UI has no start script add one to package.json (e.g. `dev`) so the manager can open the UI in a browser.',
    'Yönetici o ana kadar geliştirilen uygulamayı elle deneyebilmeli. Teslim zarfındaki `payload.preview` alanına önizleme tanımını yaz (servisler: backend, web arayüzü; her biri için `run`, `port`, `health_path`, gerekiyorsa `install`/`build` ve `cwd`; ayrıca test kullanıcısı). Var olan package.json betiklerini kullan; apps/ altındaki her uygulamayı (backend VE web arayüzü) kapsa; web arayüzünün başlatma betiği yoksa ekle.':
        "The manager must be able to try the app built so far by hand. In the delivery envelope's `payload.preview` field write the preview definition (services: backend, web client; for each `run`, `port`, `health_path`, if needed `install`/`build` and `cwd`; also a test user). Use the existing package.json scripts; cover every application under apps/ (backend AND web UI); add a start script if the web UI has none.",
    '## Çalışma portları (yönetici kararı, bağlayıcı)':
        '## Runtime ports (manager decision, binding)',
    'Port numaralarını koda ya da yapılandırmaya sabit yazma: servis PORT ortam değişkenini okusun; docker-compose, sağlık adresleri, istemci API adresi ve testler bu portları kullansın.':
        "Do not hard-code port numbers in code or configuration: the service reads the PORT environment variable; docker-compose, health URLs, the client's API address and tests use these ports.",
    'Port {port} şu an başka bir süreç tarafından kullanılıyor ({name}).':
        'Port {port} is currently used by another process ({name}).',
    'Önce önizleme tanımı gerekli.':
        'A preview definition is needed first.',
    'İki servis aynı portu kullanamaz.':
        'Two services cannot use the same port.',
    'Port değişmedi.':
        'The port did not change.',
    'Yönetici portları değiştirdi ({summary}). docker-compose, uygulama yapılandırması, istemcinin API adresi ve testlerdeki eski portları bu yeni değerlerle güncelle; portu sabit yazma, PORT ortam değişkenini kullan.':
        "The manager changed the ports ({summary}). Update the old ports in docker-compose, the application configuration, the client's API address and the tests to these new values; do not hard-code the port, use the PORT environment variable.",
    'Port 1024-65535 arasında olmalı ve servis tanımlı olmalı: {name}':
        'The port must be between 1024 and 65535 and the service must be defined: {name}',
    'Geçersiz port: {name}':
        'Invalid port: {name}',
    '{secs} sn sonra {url} yanıt vermiyor: günlüğe bakın ya da servisin gerçekten tanımlı olup olmadığını (ör. devops/docker-compose.yml) kontrol edin.':
        'No response from {url} after {secs} s: check the log, or whether the service is really defined (e.g. devops/docker-compose.yml).',
}
