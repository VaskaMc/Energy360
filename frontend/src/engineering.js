"use strict";
const Engineering = (() => {
  const $ = id => document.getElementById(id);
  const fmt = (n,d=1) => Number(n).toLocaleString("fr-FR",{maximumFractionDigits:d});
  const labels = {cooling:"Çiller / VRF",air:"AHU ventilyasiyası",heat:"İsitmə / qızdırıcı",lighting:"İşıqlandırma",plug:"Rozetka yükləri",other:"Digər"};
  let state, api, generation=0, revision=0, ticket=0;
  const text=(parent,tag,value,cls="")=>{
    const el=document.createElement(tag); el.textContent=value; el.className=cls; parent.append(el); return el;
  };
  const path=()=>"/api/analyses/"+encodeURIComponent(state.currentAnalysisId);
  const entries=()=>state.summary.interventions || [];
  function diagnose(e) {
    const r=e.reference_hour, peers=e.peer_hours || [];
    const chronic=e.kind==="nonwork_uplift" || e.start_date.endsWith("-01-01") && e.end_date.endsWith("-12-31");
    if (!r) return {level:"Məlumat azdır",why:"İstinad saatı yoxdur.",key:"other",cause:"Alt sayğac tələb olunur."};
    const hour=Number(r.timestamp.slice(11,13)),delta=r.actual-r.baseline;
    const similar=peers.filter(h=>Math.abs(h.temperature-r.temperature)<=4 &&
      Math.abs(h.occupancy-r.occupancy)<=Math.max(5,r.occupancy*.2) &&
      h.timestamp.slice(11,13)===r.timestamp.slice(11,13) &&
      (chronic || h.regime===r.regime));
    const mae=similar.length?similar.reduce((n,h)=>n+Math.abs(h.actual-h.baseline),0)/similar.length:null;
    const ratio=mae===null?0:delta/Math.max(1,mae);
    const level=chronic?"Ayrıca yoxlama":similar.length>=15 && ratio>=3?"Güclü siqnal":similar.length>=5 && ratio>=1.5?"Orta siqnal":"Məhdud sübut";
    const why=similar.length+" / "+peers.length+" yaxın saat · istinad fərqi "+fmt(delta)+" kWh"+
      (mae===null?"":" · həmin saatlarda orta mütləq xəta "+fmt(mae)+" kWh");
    const idle=chronic||r.regime==="Qeyri-iş günü"||hour<7||hour>=20;
    const [key,cause]=idle?["lighting","İşıqlandırma, rozetkalar və ya fasiləsiz işləyən AHU. Növbətçi yükü ayrıca yoxlayın."]:
      hour>=18?["air","Axşam qalıq yükü. AHU və işıqlandırmanın gec söndürülməsini, binada qalan heyəti yoxlayın."]:
      r.temperature>=22?["cooling","İsti saatda soyutma və AHU yükü. Temperatur hədəfini, qrafiki və əlavə tədbirləri yoxlayın."]:
      r.temperature<14?["heat","Soyuq saatda isitmə, nasos və fərdi qızdırıcıların rejimini yoxlayın."]:
      ["air","Keçid temperaturunda eyni vaxtda isitmə və soyutma ehtimalı var."];
    return {level,why,key,cause:hour+":00 · "+fmt(r.temperature)+" °C · "+r.occupancy+" nəfər. "+cause};
  }
  function badge(cell,e) {
    if(!cell) return;
    const d=diagnose(e);
    text(cell,"span",d.level,"eng-tag").title=d.why;
  }
  function clear(){
    ticket++;
    $("diagnosis").replaceChildren();
    $("verification").replaceChildren();
  }
  function summary(){
    const host=$("mvSummary");
    host.replaceChildren();
    const latest=entries().filter((x,i,list)=>list.findIndex(y=>y.ep_id===x.ep_id)===i);
    const verified=latest.filter(x=>{
      const decision=state.episodes.find(e=>e.ep_id===x.ep_id)?.decision;
      return decision?.status==="approved" && x.decision_version===decision.version && x.measurement.status==="measured";
    });
    text(host,"h2","Müdaxilədən sonra ölçülən qənaət");
    if(!verified.length){
      text(host,"strong","—");
      text(host,"span",state.mode==="demo"?"Ölçmə jurnalı canlı rejimdə açılır.":latest.length?"Tam və aktual müqayisə hələ yoxdur.":"Mühəndis düzəlişi və sonrakı sayğac məlumatı gözlənilir.");
    } else {
      const m=verified[0].measurement;
      text(host,"strong",fmt(m.savings_kwh,2)+" kWh");
      text(host,"span","Son müqayisə · #"+verified[0].ep_id+" · "+m.matched_hours+" saat · "+fmt(m.net_azn,2)+" AZN"+(m.weak_signal?" · Fərq təbii dəyişkənlik daxilindədir.":"")+" Dövrlər toplanmır.");
    }
  }
  function inspect(e){
    clear();
    const d=diagnose(e),box=$("diagnosis");
    text(box,"h3","Sübut və mümkün səbəb");
    text(box,"strong",d.level,"eng-tag");
    text(box,"p",d.why);
    if(e.equipment_hint){
      text(box,"p","e360 · "+e.equipment_hint+" · Z = "+e.signal_z+" · siqnal səviyyəsi "+e.confidence);
      text(box,"p",e.action || e.cause);
      text(box,"p","Z göstəricisi sapmanın böyüklüyünü, yuxarıdakı etiket isə oxşar saatların sübut gücünü göstərir.");
    } else text(box,"p",d.cause);
    text(box,"p","BMS icazəsi varsa qrafik və hədəf temperaturunu 1–3 saat ərzində yoxlayın. Fiziki nasazlıqda ilkin diaqnostika və təmir vaxtını ayrı qeyd edin.");
    const info=text(box,"details","");
    text(info,"summary","Siqnalın səviyyəsi necə seçilir?");
    text(info,"p","Eyni saat və rejim, ±4 °C, insan sayı üçün ±20% və ya minimum 5 nəfər fərq. Güclü siqnal üçün ən azı 15 oxşar saat və istinad fərqinin orta xətadan ən azı 3 dəfə böyük olması tələb edilir. Orta siqnal üçün 5 saat və 1,5 qat hədd tətbiq olunur. Xəta üçün aşağı hədd 1 kWh-dır. İllik qeyri-iş yükü ayrıca yoxlanır. Bu meyarlar qurğunun nasazlıq ehtimalını ölçmür.");
    text(box,"p","Qorunur · server soyutması, şəbəkə, mühafizə və yanğın sistemləri, təhlükəsizlik işıqları, işçi komfortu.","eng-safe");
    const list=text(box,"ol","");
    const tasks=["Saatı, hava şəraitini, doluluğu və tədbir qrafikini tutuşdurun.","Səlahiyyətli mühəndis müvafiq alt-sayğac və güc göstəricilərini yoxlasın.","BMS qrafiki, temperatur hədləri və əl ilə verilmiş əmrləri nəzərdən keçirin.","Yerində sensor, filtr və avadanlığın faktiki işini təsdiqləyin."];
    tasks.forEach(s=>text(list,"li",s));
    if(state.mode==="demo")return;
    const host=$("verification");
    if(!Array.isArray(state.summary.interventions)){
      text(host,"p","Müdaxilə jurnalı üçün serveri yenidən başladın.");return;
    }
    const records=entries().filter(x=>x.ep_id===e.ep_id);
    const last=records[0];
    text(host,"h3","Müdaxilə və ölçmə");
    for(const rec of records){
      const m=rec.measurement,details=text(host,"details","");
      details.open=rec===last;
      text(details,"summary","v"+rec.version+" · "+labels[rec.equipment]+" · "+rec.timestamp.slice(0,16).replace("T"," "));
      text(details,"p",rec.user_id+" · "+(rec.route==="site"?"Yerində":"BMS")+" · "+rec.action);
      if(rec.decision_version!==e.decision?.version)text(details,"p","Qərar dəyişib. Bu nəticə tarixçədə saxlanılır.");
      text(details,"p","Bildiriş "+rec.notice.slice(0,16)+" · diaqnostika "+rec.diagnosis.slice(0,16)+" ("+fmt(m.diagnosis_hours)+" saat) · düzəliş "+(rec.completion?rec.completion.slice(0,16)+" ("+fmt(m.intervention_hours)+" saat)":"gözlənilir"));
      const checks=text(details,"ol","");
      rec.checks.forEach(v=>text(checks,"li",v));
      if(m.status==="diagnosed")text(details,"p","İlkin diaqnostika qeyd edildi. Düzəliş vaxtı gözlənilir.");
      else {
        text(details,"p",m.start.slice(0,16)+" – "+m.end_exclusive.slice(0,16)+" · "+m.available_hours+"/"+m.expected_hours+" ölçü · "+(m.matched_hours??0)+" müqayisəli saat");
        if(m.status==="pending")text(details,"p","Tam dövr üçün sayğac məlumatı gözlənilir.");
        if(m.status==="insufficient")text(details,"p","Oxşar saatların payı 80%-dən azdır. Qənaət hesablanmadı.");
        if(m.status==="measured"){
          text(details,"p","Uyğun saatlarda baza "+fmt(m.baseline_kwh)+" − faktiki "+fmt(m.actual_kwh)+" = "+fmt(m.savings_kwh,2)+" kWh · "+fmt(m.net_azn,2)+" AZN");
          text(details,"p","Əhatə "+fmt(100*m.coverage)+"% · bütün dövrün ölçüsü "+fmt(m.period_actual)+" kWh. Mənfi fərq sərf artımıdır.");
          if(m.weak_signal)text(details,"p","Fərq müqayisə saatlarındakı tipik dəyişkənlik daxilindədir. Səbəb təsdiqlənməyib.");
        }
      }
    }
    if(state.currentRole!=="engineer" || e.decision?.status!=="approved"){
      text(host,"p","Müdaxiləni yalnız mühəndis tapıntını təsdiqlədikdən sonra qeyd edə bilər.");
      return;
    }
    const wrap=text(host,"details","");
    text(wrap,"summary",last?"Qeydi yenilə və yenidən ölç":"Müdaxiləni qeyd et");
    const form=text(wrap,"form","","eng-form");
    function field(label,name,type,value,options){
      const l=text(form,"label",label);
      const node=text(l,options?"select":"input","");
      if(options)for(const [k,v] of Object.entries(options))node.add(new Option(v,k));
      else node.type=type;
      node.name=name;node.required=name!=="completion";
      if(value!=null)node.value=value;
      return node;
    }
    field("Avadanlıq","equipment","",last?.equipment||d.key,labels);
    field("Müdaxilə növü","route","",last?.route||"site",{site:"Yerində",bms:"BMS ilə uzaqdan"});
    ["Bildiriş","Diaqnostika","Düzəliş · tamamlanmayıbsa boş saxlayın"].forEach((v,i)=>{
      const k=["notice","diagnosis","completion"][i];
      field(v+" (Bakı)",k,"datetime-local",last?.[k]?.slice(0,16));
    });
    ["Şərait","Alt-sayğac","BMS / iş jurnalı","Yerində yoxlama"].forEach((v,i)=>{
      const input=field((i+1)+". "+v,"check"+i,"text",last?.checks[i]);input.minLength=2;input.maxLength=500;
      input.placeholder="Nəticə və ya niyə mümkün olmadı";
    });
    const action=field("Görülən iş və sübut","action","text",last?.action);action.minLength=4;action.maxLength=600;
    field("Ölçmə müddəti","days","",last?.days||7,{7:"7 gün",14:"14 gün",28:"28 gün"});
    const options=Object.fromEntries(state.analysesList.map(x=>[x.analysis_id,x.created_at.slice(0,16)+" · "+x.sha256.slice(0,8)]));
    field("Sonrakı ölçülər · eyni bina","post_id","",last?.post_id||state.currentAnalysisId,options);
    field("Qorunan yüklər və komfort yoxlanılıb","protected","checkbox");
    text(form,"p","Bildirişdən əvvəlki 365 gündən eyni saat və rejimdə ən yaxın 3–15 ölçünün medianı götürülür. Hədlər ±4 °C və ±20% (minimum 5 nəfər). Düzəlişdən sonrakı tam saatdan başlanır. Əhatə minimum 80% olmalıdır. Fərq yalnız uyğun saatlara aiddir.");
    const btn=text(form,"button","Jurnala yaz və müqayisə et","btn btn-primary");
    const msg=text(form,"p","");msg.setAttribute("role","status");
    const current=ticket;
    form.onsubmit=async ev=>{
      ev.preventDefault();
      if(current!==ticket||btn.disabled)return;
      const body=Object.fromEntries(new FormData(form));
      body.checks=[0,1,2,3].map(i=>{const v=body["check"+i];delete body["check"+i];return v;});
      body.days=Number(body.days);body.completion=body.completion||null;body.protected=form.elements.namedItem("protected").checked;
      body.decision_version=e.decision.version;
      body.version=last?.version||0;
      btn.disabled=true;
      try{
        const resp=await api(path()+"/episodes/"+e.ep_id+"/intervention",{method:"POST",body});
        const data=await resp.json();
        if(current!==ticket)return;
        state.summary.interventions.unshift(data);summary();inspect(e);
      }catch(err){msg.textContent=err.message||"Yadda saxlanma təsdiqlənmədi. Tarixçəni yeniləyin.";}
      finally{btn.disabled=false;}
    };
  }
  function start(s,fetcher){
    state=s;api=fetcher;generation++;clear();summary();seasonal();
  }
  function seasonal(){
    const box=$("seasonal");
    box.replaceChildren();
    box.hidden=state.mode!=="live" || !Array.isArray(state.summary.interventions) || !state.summary.equipment?.length;
    if(box.hidden)return;
    const details=text(box,"details","");
    text(details,"summary","Mühəndis ssenarisi · mövsüm, avadanlıq və müdaxilə vaxtı");
    text(details,"p","Bu ssenari aşağıdakı V4 hesabından ayrıdır. Nəticələri toplamayın. İllik avadanlıq bölgüsü saatlıq ölçü əvəzinə modelləşdirilir.");
    const inputs=text(details,"div","","eng-inputs");
    inputs.innerHTML=`
      <label>Çiller və VRF<select id="engCool"><option>8</option><option selected>10</option><option>12</option></select> %</label>
      <label>Qızdırıcı payı, % <input id="engHeat" type="number" min="25" max="55" value="40"></label>
      <label>Geri artım, % <input id="engBack" type="number" min="0" max="50" value="10"></label>
      <label>Əlavə qorunan yük, kW<input id="engFloor" type="number" min="0" step="0.1" value="5"></label>
      <label><input id="engBms" type="checkbox"> BMS müdaxiləsinə icazə var</label>
      <label><input id="engComfort" type="checkbox"> Dolu saatlarda komfort hədləri yoxlanılıb</label>
      <label>Soyutma · BMS, saat<input id="engCd" type="number" value="3" min="1" max="72"></label>
      <label>AHU · BMS, saat<input id="engAd" type="number" value="2" min="1" max="72"></label>
      <label>Yerində düzəliş, saat<input id="engSite" type="number" value="24" min="1" max="168"></label>`;
    const out=text(details,"div","","eng-output");out.setAttribute("aria-live","polite");
    const gen=generation;
    let timer;
    function refresh(){
      const seq=++revision;
      clearTimeout(timer);
      const bms=$("engBms").checked;
      $("engCd").disabled=$("engAd").disabled=!bms;
      out.textContent="Hesablanır…";
      if([...inputs.querySelectorAll("input[type=number]")].some(n=>!n.disabled && (!n.value||!n.validity.valid))){
        out.textContent="Göstərilən hədlər daxilində rəqəm yazın.";return;
      }
      const body={cooling_pct:+$("engCool").value,heater_pct:+$("engHeat").value,rebound:+$("engBack").value/100,
        reserve_kw:+$("engFloor").value,bms,comfort:$("engComfort").checked,cooling_delay:bms?+$("engCd").value:3,
        air_delay:bms?+$("engAd").value:2,site_delay:+$("engSite").value};
      timer=setTimeout(async()=>{
        if(gen!==generation)return;
        try{
          const r=await (await api(path()+"/seasonal",{method:"POST",body})).json();
          if(seq!==revision||gen!==generation)return;
          out.replaceChildren();
          text(out,"h3",fmt(r.net_kwh,2)+" kWh/il · "+fmt(r.net_azn,2)+" AZN/il · bir bina");
          text(out,"p","Brüt "+fmt(r.gross_kwh)+" − səhər geri artımı "+fmt(r.rebound_kwh)+" kWh. Gecikmə səbəbindən itirilən əlavə brüt imkan "+fmt(r.delay_loss)+" kWh. Tarif "+state.summary.building.tariff+" AZN/kWh.");
          text(out,"p","Soyutma üçün illik nəzəri hədd "+fmt(r.cooling_annual_ceiling)+" kWh. Faktiki rejim və artıq yük bu həcmi məhdudlaşdırır. AHU üçün hədd 8%-dir.");
          text(out,"p","Qorunur · server soyutması "+fmt(r.server_kwh)+" kWh/il, İT, lift, zəruri işıqlandırma və əlavə ehtiyat. "+r.reserve_short_hours+" saatda əlavə ehtiyat üçün yük çatmır, bu saatlarda qənaət sıfırdır.");
          const grid=text(out,"div","","eng-grid");
          const left=text(grid,"div",""),right=text(grid,"div","");
          text(left,"h4","Brüt imkan və reaksiya müddəti");
          ["Çiller / VRF","AHU","Mərkəzi isitmə","İşıqlandırma","Lift və İT","Rozetkalar"].forEach((name,i)=>{
            text(left,"div",name+" · "+(i===4?"qorunur":r.delays[i]+" saat")+" · "+fmt(r.savings[i])+" kWh");
          });
          text(left,"p","Gecikmə epizodun ilk siqnalından hesablanır. Daimi qeyri-iş qrafiki ayrıca tətbiq olunur. 5 kW başlanğıc ehtiyatı fərziyyədir. İş saatlarında və 10 nəfərdən çox doluluqda komfort yoxlanmadan iqlim yükü azaldılmır.");
          text(left,"p","Mühəndis sınağı üçün temperatur hədəfi +1 °C, isitmə və soyutma arasında boş interval, çıxışdan 30–45 dəqiqə əvvəl yükün azaldılması qiymətləndirilə bilər. Avadanlığa avtomatik əmr verilmir.");
          text(right,"h4","Qızdırıcı / rozetka · illik qızdırıcı payı "+fmt(r.heater_share*100)+"%");
          text(right,"p","Qızdırıcı yalnız dekabr–fevralda, 18 °C-dən aşağı iş saatlarında bölünür. Hədəf 40% ±15 faiz bəndidir. Soyuq saatların tutumu aşağıdırsa pay məhdudlaşır.");
          const table=text(right,"table","");
          const head=table.createTHead().insertRow();
          ["Ay","Qızdırıcı, kWh","Rozetka, kWh","Pay"].forEach(x=>text(head,"th",x));
          const tbody=table.createTBody();
          r.monthly.forEach(m=>{
            const row=tbody.insertRow();
            [m.month,fmt(m.heater),fmt(m.plugs),fmt(100*m.share)+"%"].forEach(v=>text(row,"td",v));
          });
        }catch(err){if(seq===revision)out.textContent=err.message;}
      },180);
    }
    inputs.oninput=refresh;
    details.ontoggle=()=>{if(details.open)refresh();};
  }
  return {start,inspect,summary,badge,clear};
})();
