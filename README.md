# Energy360

Binaların saatlıq elektrik sərfiyyatını təhlil edən lokal mühəndis paneli. Aktiv model: Detector V2-nin sızmasız OOF bazası + `e360` tapıntı mühərriki (dözümlü Excel oxuyucu, dövr seqmentasiyası, səbəb sinifləri); maliyyə simulyatoru Scenario V4-dür. `ENERGY360_DETECTOR=v2` əvvəlki Detector V2-yə qaytarır. Detector V3 və V4 ayrıca təcrübələrdir. Son vəziyyət və növbəti addımlar: [handoff.md](handoff.md).

Canlı versiya: https://energy360.dev (faylınız yoxdursa, "Demo məlumatını yüklə" düyməsi təşkilatçıların 2025 faylını təhlil edir).

**Təhvil verilən cədvəl (10 dekabr):** təşkilatçıların yekun faylı `Dataset_2025_ENERGY_AI_HACKATHON_v3.xlsx` (+ `Avadanliqlar_Uzre_Illik_Istehlak_2025_v3.xlsx`) üçün mühərrikin öz nəticəsidir, əl ilə düzəliş yoxdur: **16 sətir, 63 726 kVt·saat** (illik 1 988 289,76 kVt·saatın 3,2 %-i). Təkrarlamaq üçün: faylları saytda və ya proqramda yükləyin → **Yoxlama** → **Yekun Excel** (rəsmi 7 sütun, ən çox 25 sətir), və ya `python -m backend.batch Dataset_2025_ENERGY_AI_HACKATHON_v3.xlsx --equipment Avadanliqlar_Uzre_Illik_Istehlak_2025_v3.xlsx --out results/`. Hər sətrin sübutu kVt·saata qədər hesabla bitir (gün × saat aralığı, saatda orta artıq, öyrənilmiş düzəliş, eyni həftələrdəki sətirlərlə ortaq saatlar). Gözlənilən sərf modeli təhlil zamanı həmin kompüterdə öyrədilir: başqa prosessorda və ya başqa sayda axınla sətirlər, tarixlər, günün hissələri və səbəblər eyni qalır, kVt·saat 0,5 %-ə qədər fərqlənə bilər.

## Windows, macOS və Linux: iki kliklə quraşdırma

### Hazır proqram (Python və Node.js lazım deyil)

Saytdan (https://energy360.dev/download, menyuda **Yüklə**) və ya [Releases](https://github.com/VaskaMc/Energy360/releases/latest) səhifəsindən endirin (v1.3.0 təhvil verilən cədvəli verən versiyadır):

| Sistem | Fayl | Necə açmaq |
|---|---|---|
| Windows 10/11, 64-bit | `Energy360-Windows-x64.zip` | ZIP-i tam çıxarın (sağ klik → **Extract All…**), sonra `Energy360\Energy360.exe` |
| macOS 14+, Apple silicon (M1 və sonrakı) | `Energy360-macOS-arm64.dmg` (və ya `.zip`) | DMG-ni açın, `Energy360`-ı **Applications**-a sürüşdürün və açın |

Kiçik Energy360 pəncərəsi açılır, bir neçə saniyədən sonra brauzerdə `http://127.0.0.1:8765` açılır (port məşğuldursa, növbəti boş port). Excel faylınızı yükləyin və ya **Nümunə ilə sına** düyməsini basın. Dayandırmaq üçün pəncərədə **Dayandır və çıx** basın və ya pəncərəni bağlayın (macOS-da Cmd+Q). Analizlər yalnız bu kompüterdə qalır: Windows `%LOCALAPPDATA%\Energy360`, macOS `~/Library/Application Support/Energy360`. İnternet lazım deyil; server yalnız `127.0.0.1`-də açılır.

Proqram rəqəmsal imzasızdır, ona görə ilk açılışda xəbərdarlıq çıxır:
- Windows SmartScreen "Windows protected your PC": **More info → Run anyway**.
- macOS "Apple could not verify…": macOS 15+ — **System Settings → Privacy & Security → Open Anyway**; macOS 14 — `Energy360.app` üzərində sağ klik → **Open → Open**. Və ya Terminalda bir dəfə: `xattr -dr com.apple.quarantine /Applications/Energy360.app`

### Mənbə koddan iki kliklə (Python 3.11–3.14 lazımdır)

- **Windows:** `Energy360-Windows.bat` faylını iki dəfə klikləyin.
- **macOS:** `Energy360-macOS.command` faylını iki dəfə klikləyin (Terminal açılır).
- **Linux:** `./energy360-linux.sh` (Debian/Ubuntu-da əvvəlcə `sudo apt install python3-venv` lazım ola bilər).

İlk açılışda launcher `.venv` yaradır və Python kitabxanalarını yükləyir (internet, 2–5 dəqiqə); git klonunda veb interfeysi Node.js 20+ ilə qurur (1–3 dəqiqə). Sonrakı açılışlar 2–3 saniyədir. Brauzer özü açılır; pəncərəni bağlamaq və ya Ctrl+C Energy360-ı dayandırır. Python yoxdursa, launcher python.org səhifəsini açır (Windows quraşdırıcısında **"Add python.exe to PATH"** qutusunu işarələyin). Qovluq adında boşluq və Azərbaycan hərfləri problem deyil. Parametrlər: `ENERGY360_PORT=8800`, `ENERGY360_NO_BROWSER=1`, `ENERGY_DB=<yol>`, `ENERGY360_LANG=en`.

Hazır proqramı özünüz qurmaq: `python desktop/build.py` (ətraflı: `desktop/` qovluğu). `v*` teqi push olunanda GitHub Actions (`desktop.yml`) Windows ZIP-ini relizə əlavə edir.

## Telefonda

Sayt telefonda tam işləyir və tətbiq kimi quraşdırılır: iPhone-da Safari → Paylaş → **Ana ekrana əlavə et**; Android-də Chrome → **Quraşdır**. Bir dəfə açılmış səhifələr internetsiz də açılır; canlı məlumat həmişə serverdən gəlir.

**Android tətbiqi** (`mobile/`): canlı saytı öz pəncərəsində açır; PDF/Excel/CSV ixracları telefonun `Download/Energy360` qovluğuna yazılır (Android 10 və yenisi). APK: [Releases](https://github.com/VaskaMc/Energy360/releases/latest) → `Energy360-debug.apk` (və ya Actions → **android** → son uğurlu iş → Artifacts). Faylı telefonda açın; Android bir dəfə icazə istəyəcək: **Parametrlər** → faylı açdığınız proqram üçün **"Naməlum mənbələrdən quraşdırmaya icazə ver"**, sonra **Quraşdır**. Play Protect xəbərdarlıq etsə, **"Yenə də quraşdır"**: bu, debug açarı ilə imzalanmış test versiyasıdır. Android 8.0+ lazımdır; internet olmayanda tətbiq bildiriş səhifəsi göstərir və bağlantı qayıdanda özü yenidən açılır.

## Docker ilə başlamaq (tövsiyə olunur)

```bash
docker compose up -d --build        # http://localhost:8000
```

Və ya Compose olmadan: `docker build -t energy360 .` və `docker run -d -p 8000:8000 -v energy360-data:/data energy360`. Obraz işləyərkən internet tələb etmir; baza `/data/energy360.sqlite` faylındadır.

## Python ilə başlamaq (Windows, macOS, Linux)

Python 3.11+ və Node.js 22 lazımdır. Repo kökündə:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt      # macOS/Linux: .venv/bin/python -m pip ...
cd web; npm ci; npm run build; cd ..                                # interfeys: web/out
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8765
```

Təmiz kompüterdə ilk işə salma 20–40 saniyə çəkə bilər (Python kitabxanaları ilk dəfə yüklənir); sonrakılar bir neçə saniyədir. [http://127.0.0.1:8765](http://127.0.0.1:8765) ünvanını açın. "Fayl yüklə" ilə saatlıq Excel faylını (və istəyə bağlı avadanlıq faylını) seçin və ya "Demo məlumatını yüklə" düyməsini basın. Təhlil bir neçə saniyə çəkir; mərhələlər ekranda görünür. Nəticə: tapıntılar cədvəli (Excel/CSV, ən çox 25 sətir), hər tapıntı üçün sübut və iş tapşırığı, audit hesabatı (PDF), proqnoz, qənaət və portfel.

## Toplu təhlil (çox bina, oflayn)

```bash
python -m backend.batch data/ --out results/                       # data/ qovluğundakı bütün .xlsx faylları
python -m backend.batch a.xlsx b.xlsx --out results/ --format csv --procs 2
python -m backend.batch data/ -r --out results/ --equipment equipment.xlsx --pdf
docker run --rm -v "$PWD/in:/in:ro" -v "$PWD/out:/out" energy360 python -m backend.batch /in --out /out
```

Hər fayl üçün `<ad>_findings.xlsx` (veb tətbiqin ixracı ilə eyni rəsmi 7 sütunlu cədvəl) və `--pdf` ilə `<ad>_report.pdf`; bütün qaçış üçün bir `batch_summary.xlsx` (saatlar, ümumi kVt·saat, tapıntılar, artıq sərf, qənaət, saniyə, xəta). Oxunmayan fayl xəta ilə qeyd olunur, qalanları davam edir. Linux-da Docker ilə `--user "$(id -u):$(id -g)"` əlavə edin.

## Yoxlamalar

| Əmr | Nəyi yoxlayır |
|---|---|
| `python -m backend.check hourly.xlsx equipment.xlsx` | API axını: yükləmə, tapıntılar, simulyator, izah |
| `python -m backend.check_robust hourly.xlsx equipment.xlsx` | 24 dəyişdirilmiş fayl (başlıq yeri, Wh, vergüllü ədədlər, boşluqlar, sıçrayış ili, temperatur/doluluq yoxdur) eyni tapıntıları verir |
| `python -m backend.check_batch hourly.xlsx equipment.xlsx` | toplu təhlil veb ixracı ilə eyni sətirləri verir (kVt·saat 1 % daxilində) |
| `python -m backend.check_plain hourly.xlsx equipment.xlsx` | sadə dildə cümlələr: bütün səbəb × günün hissəsi birləşmələri tam və jarqonsuzdur |
| `python -m ml.check_plain_bench` | modelin görmədiyi 300 sintetik il və 65 real binanın bütün tapıntıları üçün cümlələr |
| `python -m ml.dryrun --n 10 --url http://127.0.0.1:8765` | final məşqi: görünməmiş illər təşkilatçı formatında API-dən keçir, jüri qaydaları ilə qiymətləndirilir |
| `python -m backend.check_review hourly.xlsx equipment.xlsx` | Yoxlama: sətir düzəlişi, rədd, əlavə sətir, namizəd, jüri qaydaları, yekun Excel/CSV |
| `python -m backend.check_telegram` | Telegram botu (saxta Telegram ilə, oflayn): qoşulma, siqnal, düymə ilə qərar |
| `python -m backend.check_assistant_access hourly.xlsx equipment.xlsx` | Köməkçi rolun icazəsindən kənara çıxmır: başqa binanın təhlili 403, 41 hücum sualı (az/ru/en, prompt injection) heç bir gizli məlumat açmır, adi suallar cavablanır |
| `python -m ml.drill make --out <qovluq>` / `python -m ml.drill score <cavab.json> <cədvəl.xlsx>` | məşq faylları gizli cavablarla və cədvəlin jüri qaydaları ilə qiymətləndirilməsi |

Dəqiqlik (sintetik və 322 real bina üzərində əkilmiş itki testi): [ml/README.md](ml/README.md).

## Lokal AI

Ollama ilə `ollama pull qwen3:4b` icra edin və lokal xidməti işə salın. Xidmət əlçatan olmayanda qayda rejimi aktivdir. AI sualı təsnif edir, rəqəmləri server hesablayır.

## Məxfilik

Rol seçimi nümayiş üçündür. Serveri yalnız 127.0.0.1 üzərində işlədin. Real məlumatları, demo_snapshot.js və açarları Git-ə əlavə etməyin; yeganə istisna `backend/samples/` qovluğundakı təşkilatçı faylıdır (nümunə düyməsi üçün). Driver.js 1.14.0 MIT lisenziyası frontend/src/driver-LICENSE.txt faylındadır.

## Mühəndis yoxlaması

[Siqnal, müdaxilə və ölçmə qaydaları](MUHENDIS-MV.md). Canlı rejimdə Excel fayllarını yenidən idxal edin ki, yeni e360 versiyası ölçülmüş saatları interpolasiya edilmiş saatlardan ayırsın. Əvvəlki analizlər öz versiyaları ilə qalır. Oflayn nümunə V2 əsasında hazırlanır və canlı e360 nəticələri ilə fərqlənə bilər.

Edge quraşdırılmış Windows-da demo.py-dan sonra əlavə sınaq üçün `python -m pip install playwright` və `python -m backend.check_engineering` işlədin.
