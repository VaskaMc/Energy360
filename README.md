# Energy360 Sentinel

**Enerji israfını tap. Qarşısını al. Qənaəti sübut et.** — SOCAR Energy AI Hackathon 2026, komanda Energy360.

Sentinel binanın saatlıq sayğac faylından (Excel) hər saat üçün **kölgə bina** — bu havada, bu qədər insanla,
bu təqvim günündə binanın nə qədər sərf etməli olduğunu — öyrənir, ondan kənarlaşmaları tapır, onları
**israf imzalarına** görə səbəb + avadanlıq + iş sifarişinə çevirir və **vaxt maşını (replay)** ilə hər tapıntının
nə qədərinin qarşısının alına biləcəyini hesablayır. Hər şey lokal işləyir; xam data binadan çıxmır.

## İşə salma

Tələblər: Python 3.11+, Node.js 22+ (yalnız UI-ni ilk dəfə yığmaq üçün).

| | |
|---|---|
| Windows | `run.bat` (ikiqat klik) |
| macOS / Linux | `./run.sh` |
| Brauzer | http://127.0.0.1:8360 → **Excel faylı yüklə** və ya **Nümunə** |

Yalnız komanda sətri (UI-siz, internetsiz):

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt     # Windows: .venv\Scripts\pip
cd engine
../.venv/bin/python -m sentinel analyze ../data/Dataset_2025_ENERGY_AI_HACKATHON_v2.xlsx \
    --equipment ../data/Avadanliqlar_Uzre_Illik_Istehlak_2025_v2.xlsx -o ../out --tariff 0.125
```

Nəticə: `out/<fayl>_tapintilar.xlsx` (rəsmi format, ≤25 sətir + təfərrüat + xülasə vərəqləri) və `.csv`.
8 760 sətir üçün hesablama ~2 s.

### AI analitik (istəyə bağlı)

Claude ilə işləyən analitik tapıntılar üzərində alətlərlə (tool use) suallara cavab verir və enerji meneceri
hesabatını yazır. Kredensial yoxdursa, avtomatik **oflayn rejimə** keçir (şablon cavablar) — demo internetsiz də işləyir.

```bash
ant auth login        # və ya: export ANTHROPIC_API_KEY=...
SENTINEL_OFFLINE=1    # LLM-i məcburi söndürmək üçün
```

Modelə yalnız aqreqat nəticələr (tapıntılar, gündəlik cəmlər, seçilmiş günün profili) gedir, xam fayl yox.

## Necə işləyir

```
Excel → ingest (başlıq axtarışı, yoxlama) → kölgə bina (change-point reqressiya + gradient boosting,
öz-özünü təmizləyən iterativ öyrənmə) → aşkarlama (gün×hissə run-ları, saatlıq piklər, rejimlərarası
yoxlamalar: qeyri-iş günü vs iş günü gecəsi, boş saatlar vs gecə) → israf imzası təsnifatı → replay qənaəti → Excel
```

| Modul | Nə edir |
|---|---|
| `engine/sentinel/ingest.py` | Başlıq sətrini və sütunları məzmuna görə tapır; saat boşluqları/təkrarları |
| `engine/sentinel/baseline.py` | Kölgə bina: iki öyrənən, yalnız “təmiz” saatlarda öyrədilir |
| `engine/sentinel/detect.py` | Dövrlər, rəsmi günün hissəsi, artıq kVt·saat |
| `engine/sentinel/classify.py` | İmza → səbəb, avadanlıq, tədbir, sübut mətni |
| `engine/sentinel/savings.py` | Vaxt maşını: kauzal xəbərdarlıq günü → qarşısı alınan kVt·saat (aşağı/əsas/yuxarı) |
| `engine/sentinel/bench.py` | Süni anomaliya yeridilməsi + münsif qaydaları ilə qiymətləndirmə |
| `engine/sentinel/analyst.py` | Claude alətləri + oflayn ehtiyat |
| `api/app.py` | FastAPI; `web/dist`-i təqdim edir |
| `web/` | React + Vite + TypeScript paneli |

## Etibarlılıq testi (bench)

Təmizlənmiş il üzərinə təsadüfi israf halları (gecə açıq kondisioner, erkən start, axşam uzanması,
həftəsonu/bayram rejimi, blok, artan deqradasiya, birgünlük, 24 saat) yeridilir və nəticə münsif qaydaları
ilə yoxlanır (dövr kəsişməsi, ≤2× uzunluq, düzgün günün hissəsi, kVt·saat ±30%):

```bash
cd engine && ../.venv/bin/python -m sentinel.bench ../data/Dataset_2025_ENERGY_AI_HACKATHON_v2.xlsx --trials 25
```
