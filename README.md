# Energy360

Binaların saatlıq elektrik sərfiyyatını təhlil edən lokal mühəndis paneli. Aktiv model: Detector V2-nin sızmasız OOF bazası + `e360` tapıntı mühərriki (dözümlü Excel oxuyucu, dövr seqmentasiyası, səbəb sinifləri); maliyyə simulyatoru Scenario V4-dür. `ENERGY360_DETECTOR=v2` əvvəlki Detector V2-yə qaytarır. Detector V3 və V4 ayrıca təcrübələrdir. Son vəziyyət və növbəti addımlar: [handoff.md](handoff.md).

## Windows-da başlamaq

Python 3.11+ və PowerShell istifadə edin. Repo kökündə aşağıdakı əmrləri icra edin.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe demo.py
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8765
```

1. [Paneli açın](http://127.0.0.1:8765/). Baş mühəndis profilini seçin.
2. “Excel yüklə” düyməsi ilə demo-data/hourly.xlsx və demo-data/equipment.xlsx fayllarını seçin.
3. “Panel turu” ilə qrafikləri, tapıntıları, izah və ixracı sınayın. Oflayn nümayiş üçün frontend/dist/index.html faylını birbaşa açın.

demo.py yalnız sintetik məlumat yaradır. Təkrar icra demo fayllarını yeniləyir. Həqiqi Excel faylları və lokal bazalar depoya daxil edilməyib. Bəzi müqayisə testləri orijinal A binası məlumatları tələb edir.

## Lokal AI

Ollama ilə `ollama pull qwen3:4b` icra edin və lokal xidməti işə salın. Xidmət əlçatan olmayanda qayda rejimi aktivdir. AI sualı təsnif edir, rəqəmləri server hesablayır.

## Məxfilik

Rol seçimi nümayiş üçündür. Serveri yalnız 127.0.0.1 üzərində işlədin. Real məlumatları, demo_snapshot.js və açarları Git-ə əlavə etməyin. Driver.js 1.14.0 MIT lisenziyası frontend/src/driver-LICENSE.txt faylındadır.

## Mühəndis yoxlaması

[Siqnal, müdaxilə və ölçmə qaydaları](MUHENDIS-MV.md). Canlı rejimdə Excel fayllarını yenidən idxal edin ki, yeni e360 versiyası ölçülmüş saatları interpolasiya edilmiş saatlardan ayırsın. Əvvəlki analizlər öz versiyaları ilə qalır. Oflayn nümunə V2 əsasında hazırlanır və canlı e360 nəticələri ilə fərqlənə bilər.

Edge quraşdırılmış Windows-da demo.py-dan sonra əlavə sınaq üçün `python -m pip install playwright` və `python -m backend.check_engineering` işlədin.
