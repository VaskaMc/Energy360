"""Run python -m backend.check_engineering after importing the A demo."""
import tempfile, os, json
from pathlib import Path
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright
from .verification import Record, measure


def run(temp):
    import sys
    os.environ["ENERGY_DB"]=str(Path(temp)/"test.sqlite")
    from .main import app,db
    client=TestClient(app)
    paths = sys.argv[1:] or ["demo-data/hourly.xlsx","demo-data/equipment.xlsx"]
    files={k:(k+".xlsx",Path(path).read_bytes()) for k,path in zip(("hourly","equipment"),paths)}
    res=client.post("/api/analyses/upload",data={"building_id":"b_a"},files=files)
    assert res.status_code==200,res.text[:200]
    aid=res.json()["analysis_id"]
    with db() as c:
        data=c.execute("select result from analyses where id=?",(aid,)).fetchone()[0]
    url="/api/analyses/"+aid
    ep=url+"/episodes/1"
    post=ep+"/intervention"
    payload=dict(version=0,decision_version=1,notice="2025-12-23T17:00",diagnosis="2025-12-23T18:00",completion="2025-12-24T00:00",equipment="air",route="site",action="test action",checks=["test"]*4,protected=True)
    payload["notice"]="2025-12-31T17:00";payload["diagnosis"]="2025-12-31T18:00";payload["completion"]="2025-12-31T20:00"
    assert client.post(post,json=payload).status_code==409
    assert client.post(post,json=payload,headers={"X-User-Id":"u_operator"}).status_code==403
    for x in [dict(protected=False),dict(diagnosis="2025-12-23T16:00")]:
        assert client.post(post,json=payload|x).status_code==422
    for pct in (8,10,12):
        result=client.post(url+"/seasonal",json={"cooling_pct":pct}).json()
        assert result["balance_error"]<1e-6 and len(result["monthly"])==12
    a=json.loads(data)
    p=Record(**(payload|dict(notice="2025-12-23T17:00",diagnosis="2025-12-23T18:00",completion="2025-12-24T00:00")))
    for r in a["series"]:
        r.update(temperature=22,occupancy=20,actual=100 if r["timestamp"][:10]<"2025-12-24" else 90)
    a["building"]={"tariff":0.125}
    m=measure(a,a,p)
    assert m["savings_kwh"]==1680 and m["net_azn"]==210,m
    assert measure(a,{"series":[]},p)["status"]=="pending"
    masked=[r|dict(meter_observed=False) if r["timestamp"].startswith("2025-12-24T00") else r for r in a["series"]]
    assert measure(a,{"series":masked},p)["status"]=="pending"
    assert measure({"series":[]},a,p)["status"]=="insufficient"
    assert measure(a,{"series":[r|dict(actual=110) for r in a["series"]]},p)["savings_kwh"]==-1680
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel="msedge")
        errors=[]
        def handle(route):
            req=route.request
            res=client.request(req.method,req.url,content=req.post_data_buffer,headers={k:v for k,v in req.headers.items() if k in ("content-type","x-user-id")})
            route.fulfill(status=res.status_code,body=res.content,content_type=res.headers.get("content-type","text/plain"))
        for live in (False,True):
            page=browser.new_page(viewport=dict(width=390,height=844))
            page.set_default_timeout(12000)
            page.on("pageerror",lambda e:errors.append(str(e)))
            if live: page.route("**/*",handle)
            page.goto("http://testserver/" if live else (Path("frontend/dist/index.html").resolve().as_uri()))
            page.wait_for_selector("#diagnosis li",state="attached")
            assert page.locator("#diagnosis li").count()==4
            page.evaluate("document.fonts.ready")
            assert page.locator(".cause-cell .eng-tag").count()>0
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"),errors
            print(live,page.locator(".eng-tag").count(),errors)
            if not live: continue
            if "e360" in res.json()["model_version"]: assert "e360" in page.inner_text("#diagnosis")
            page.locator("#seasonal summary").first.click()
            page.wait_for_selector("#seasonal tbody tr")
            page.fill("#decisionReasonInput","test")
            page.click("#decisionSubmitBtn")
            page.click("#verification summary")
            for k in ("notice","diagnosis","completion","action"):
                page.fill(f'#verification [name={k}]',payload[k])
            for i in range(4):page.fill(f'[name=check{i}]',"test")
            page.check("[name=protected]")
            page.click("#verification button")
            page.wait_for_function("document.querySelectorAll('#verification details').length>=2")
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        assert not errors,errors
        browser.close()
    assert client.post(post,json=payload).status_code==409
    assert client.post(post,json=payload|dict(version=1,decision_version=2)).status_code==409
    assert len(client.get(url+"/summary").json()["interventions"])==1
    print("Engineering PASS")


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as t:run(t)
