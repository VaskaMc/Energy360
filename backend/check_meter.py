"""Evaluate monthly Azerbaijani questions directly against original meter readings."""
import sys, json, time, statistics
from pathlib import Path
import httpx
from openpyxl import load_workbook
import hashlib

path=Path(sys.argv[1])
book=load_workbook(path,read_only=True,data_only=True)
totals=[0.0]*12
for row in book.active.iter_rows(min_row=11,values_only=True):
    totals[int(str(row[0])[5:7])-1]+=float(row[2])
book.close()
c=httpx.Client(timeout=60,trust_env=False)
base="http://127.0.0.1:8765/api/analyses"
digest=hashlib.sha256(path.read_bytes()).hexdigest()
a=next(a for a in c.get(base+"?building_id=b_a").json()["items"] if a["sha256"]==digest and a["equipment_sha256"])
results=[]
for i,month in enumerate("Yanvar Fevral Mart Aprel May İyun İyul Avqust Sentyabr Oktyabr Noyabr Dekabr".split()):
    q=month+[" ayı üzrə elektrik istehlakını göstər."," ayında bina nə qədər enerji sərf edib?"," ayının sayğac göstəricisini de."][i%3]
    start=time.monotonic()
    answer=c.post(base+"/"+a["analysis_id"]+"/ask",json={"question":q}).raise_for_status().json()
    elapsed=round(time.monotonic()-start,3)
    expected=f"{totals[i]:,.2f}".replace(","," ").replace(".",",")
    passed=expected in answer["text"] and answer["context"]["month"]==i+1 and answer["context"]["intent"]=="consumption"
    results.append(dict(question=q,expected=expected,answer=answer["text"],source=answer["source"],seconds=elapsed,passed=passed))
    print(i+1,passed,elapsed,answer["source"],answer["text"] if not passed else "",flush=True)
Path(__file__).with_name("chat_meter.json").write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding="utf8")
print(statistics.median(r["seconds"] for r in results))
assert all(r["passed"] for r in results)
