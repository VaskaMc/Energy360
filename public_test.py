"""Independent chronological benchmark on a measured office series."""
import csv
from datetime import datetime, timedelta
from pathlib import Path
from statistics import median, mean, quantiles

root = Path(__file__).resolve().parent
rows = {}
with (root / "public.csv").open(encoding="utf-8-sig") as source:
    for row in csv.DictReader(source):
        if not row["kwh"].strip():
            continue
        t = datetime.fromisoformat(row["timestamp"])
        value = float(row["kwh"])
        assert t not in rows and 0 <= value < float("inf")
        rows[t] = value

times = sorted(rows)
assert len(times) >= 24 * 90
week = timedelta(days=7)
errors = []
for t in times:
    history = [rows[t - i * week] for i in range(1, 9) if t - i * week in rows]
    if len(history) >= 5 and t - week in rows:
        errors.append((t, rows[t] - median(history), rows[t] - rows[t - week]))

cut = times[int(len(times) * .75)]
cal = [e for t, e, _ in errors if t < cut]
limit = quantiles(cal, n=100, method="inclusive")[98]
test = [(t, e, prev) for t, e, prev in errors if t >= cut]
mae = mean(abs(e) for _, e, _ in test)
naive = mean(abs(p) for _, _, p in test)
alerts = sum(e > limit for _, e, _ in test)
summary = f"""# Xarici ofis üzrə yoxlama

{times[0]} – {times[-1]} · {len(times)} ölçü, {int((times[-1]-times[0]).total_seconds()/3600)+1-len(times)} boş saat.

Son 25% dövr {cut} tarixindən başlayır. {len(test)} saat üzrə orta mütləq xəta əvvəlki həftənin eyni saatı ilə {naive:.2f} kWh, son səkkiz həftənin eyni saatının medianı ilə {mae:.2f} kWh oldu. Minimum beş müqayisə və əvvəlki həftənin göstəricisi tələb edildi.

İlk dövrdə {len(cal)} proqnoz qalığının 99-cu persentili {limit:.2f} kWh oldu. Testdə {alerts} saat ({alerts/len(test):.2%}) bu həddi keçdi. Bunlar yoxlama namizədləridir. Həqiqi israf etiketləri məlum deyil. Hər proqnoz yalnız keçmiş ölçülərə əsaslanır. Bu sınaq hava və doluluq məlumatı olmayan bina üçün sadə müqayisədir.
"""
summary += "\n## Əlavə yük sınağı\n\nHər ssenari eyni ilkin tarixçədən müstəqil başlayır. Ardıcıl 6 saatdan azı 3-ü həddi keçərsə hadisə aşkarlanmış sayılır. Hər səviyyədə eyni 12 interval sınanır.\n\n"
windows = [test[i:i+6] for i in range(100, 3700, 300)]
assert all(b[-1][0] - b[0][0] == timedelta(hours=5) for b in windows)
block_limit = quantiles([sum(cal[i:i+6]) for i in range(len(cal)-5)], n=100, method="inclusive")[98]
summary += f"İkinci üsul altı saatın cəm fərqini kalibrasiya həddi ilə ({block_limit:.2f} kWh) müqayisə edir.\n\n"
for extra in (0, 10, 25, 40):
    hits = sum(sum(e + extra > limit for _, e, _ in block) >= 3 for block in windows)
    cumulative = sum(sum(e + extra for _, e, _ in b) > block_limit for b in windows)
    summary += f"- Saatda +{extra} kWh · saatlıq üsul {hits}/{len(windows)}, cəm üsulu {cumulative}/{len(windows)}.\n"
    print(extra, hits, cumulative)
(root / "public_results.md").write_text(summary, encoding="utf-8")
print(len(times), len(test), naive, mae, limit, alerts)
