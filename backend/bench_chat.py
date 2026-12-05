"""A-building local QA regression test. Does not change decisions."""
import httpx, time, json, statistics, sys
from pathlib import Path
cases=[
("İyulda çillerlə bağlı nə qədər israf olub?","14 243,01"),
("Bəs avqustda?","2 287,86"),
("İllik qənaət nə qədərdir?","35 468,39"),
("Avqustda ümumi sərfiyyat nə qədər olub?","123 495,96"),
("İllik ümumi istehlak nə qədərdir?","1 199 912,91"),
("Ən böyük tapıntı hansıdır?","22 612,03"),
("İyulda ən böyük tapıntı hansıdır?","12 154,67"),
("İyul ayında çiller nə qədər elektrik istehlak edib?","ayırmaq olmur"),
("2024-cü ildə sərfiyyat nə qədərdir?","Yalnız"),
("İyun və iyulda israf nə qədər olub?","Yalnız"),
("İyulda soyutma sistemini necə yoxlayaq?","VRF"),
("İllik qənaət neçə manatdır?","4 433,55"),
("Avqustda sayğac neçə kilovat-saat göstərib?","123 495,96"),
("Bakıda sabah hava necə olacaq?","soruşun"),
("İyulda çillerə nə qədər qənaət edə bilərik?","hesablanmayıb"),
("İyulda çillerlə bağlı nə qədər israf olub?","14 243,01")]
def run(port):
 c=httpx.Client(timeout=70,trust_env=False)
 url=f"http://127.0.0.1:{port}/api/analyses"
 a=next(i for i in c.get(url+"?building_id=b_a").json()["items"] if i["sha256"].startswith("2f68afdd9f") and i.get("equipment_sha256"))
 url+="/"+a["analysis_id"]+"/ask"
 ctx=None
 rows=[]
 for i,(q,expected) in enumerate(cases):
    t=time.monotonic()
    r=c.post(url,json=dict(question=q,context=ctx if i==1 else None)).raise_for_status().json()
    elapsed=round(time.monotonic()-t,3)
    ctx=r["context"]
    ok=expected in (r["text"]+" "+" ".join(r["steps"]))
    rows.append(dict(question=q,expected=expected,passed=ok,seconds=elapsed,source=r["source"],answer=r["text"],ids=r["episode_ids"]))
    print(i,ok,elapsed,r["source"],r["text"][:80] if not ok else "",flush=True)
 Path(__file__).with_name(sys.argv[2]+".json").write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding="utf8")
 print(sum(x["passed"] for x in rows),statistics.median(x["seconds"] for x in rows))
if __name__=="__main__":run(int(sys.argv[1]))
