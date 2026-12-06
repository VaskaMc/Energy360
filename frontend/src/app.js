(function () {
  "use strict";

  const MONTHS_AZ = [
    "Tam il",
    "Yan", "Fev", "Mar", "Apr", "May", "İyn",
    "İyl", "Avq", "Sen", "Okt", "Noy", "Dek"
  ];

  const ROLE_LABELS = {
    engineer: "Baş mühəndis (təsdiq/rədd səlahiyyəti)",
    operator: "BMS operatoru (yalnız yoxlama sorğusu)",
    analyst: "Analitik (bina/fayl yükləmə, oxuma)",
    executive: "Rəhbərlik (portfel və maliyyə baxışı)"
  };

  const STATUS_LABELS = {
    pending: "Gözləyir",
    approved: "Təsdiqləndi",
    needs_check: "Yoxlama",
    rejected: "Rədd edildi"
  };

  const STEP_CODE_LABELS = {
    schedule: "BMS iş qrafikini yoxla",
    meter: "Alt-sayğac balansını tutuşdur",
    CHK_CHILLER_SETPOINT: "Çiller/VRF həddi (23–24 °C)",
    CHK_AHU_ECONOMIZER: "AHU təzə hava klapanı",
    CHK_VALVE_ISOLATION: "Zona klapan izolyasiyası",
    CHK_BOILER_LOCKOUT: "Qazanxana mövsüm kilidi (>15 °C)",
    CHK_DEADBAND_18_22: "18–22 °C ölü zona sinxronluğu",
    CHK_SPACE_HEATERS: "Fərdi qızdırıcı nəzarəti",
    CHK_HEATING_CURVE: "İsitmə temperatur əyrisi",
    CHK_SPACE_HEATER_LOAD: "Rozetka/qızdırıcı yükü",
    CHK_MORNING_WARMUP: "Səhər ilkin qızdırma vaxtı",
    CHK_WEEKEND_AHU_SCHED: "Həftəsonu AHU növbətçi rejimi",
    CHK_CORRIDOR_LIGHTING: "Dəhliz işıqlandırma etalonu",
    CHK_PUMP_STANDBY: "Dövrü nasosların gözləmə rejimi"
  };

  const EQ_COLORS = [
    "#0E6BA8",
    "#C84B11",
    "#157347",
    "#3B7A9E",
    "#8C5A2B",
    "#485B6B"
  ];

  const SIM_PRESETS = {
    conservative: {
      commercial_mode: "portfolio",
      delay_hours: 24,
      capture_pct: 50,
      chronic_pct: 50,
      rebound_pct: 10,
      building_count: 20,
      annual_license_azn: 15000,
      integration_cost_per_building_azn: 1000,
      esco_pct: 25
    },
    medium: {
      commercial_mode: "portfolio",
      delay_hours: 3,
      capture_pct: 50,
      chronic_pct: 50,
      rebound_pct: 10,
      building_count: 20,
      annual_license_azn: 15000,
      integration_cost_per_building_azn: 1000,
      esco_pct: 25
    },
    optimistic: {
      commercial_mode: "portfolio",
      delay_hours: 3,
      capture_pct: 85,
      chronic_pct: 50,
      rebound_pct: 10,
      building_count: 20,
      annual_license_azn: 15000,
      integration_cost_per_building_azn: 500,
      esco_pct: 25
    },
    esco_pilot: {
      commercial_mode: "esco",
      delay_hours: 3,
      capture_pct: 85,
      chronic_pct: 50,
      rebound_pct: 10,
      building_count: 1,
      annual_license_azn: 15000,
      integration_cost_per_building_azn: 0,
      esco_pct: 25
    },
    esco_scale: {
      commercial_mode: "esco",
      delay_hours: 3,
      capture_pct: 85,
      chronic_pct: 50,
      rebound_pct: 10,
      building_count: 100,
      annual_license_azn: 15000,
      integration_cost_per_building_azn: 0,
      esco_pct: 25
    }
  };

  const OFFICIAL_COLUMNS = [
    "Sətir №",
    "Başlama tarixi",
    "Bitmə tarixi",
    "Günün hissəsi",
    "Artıq enerji (kVt·saat)",
    "Ehtimal olunan səbəb",
    "Sübut / müqayisə"
  ];

  const state = {
    mode: "demo", // "live" | "demo"
    currentUserId: "u_engineer",
    currentRole: "engineer",
    allowedBuildingIds: [],
    profiles: [],
    knownBuildings: [],
    currentBuildingId: "b_a",
    analysesList: [],
    currentAnalysisId: null,
    summary: null,
    series: [],
    episodes: [],
    episodeDetailsCache: {},
    selectedEpId: 1,
    statusFilter: "all",
    selectedMonth: 0, // 0 = full year, 1..12 = month
    focusEpisode: false,
    chartViewPoints: [],
    hoverIndex: -1,
    commercialMode: "portfolio",
    simTimer: null,
    simRevision: 0,
    lastSimResult: null,
    equipmentMissingForSim: false
  };

  const fmtNum = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 1, minimumFractionDigits: 1 });
  const fmtNum2 = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 2, minimumFractionDigits: 2 });
  const fmtInt = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 0 });

  function formatKwh(val, decimals) {
    if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
    const fmt = decimals === 2 ? fmtNum2 : decimals === 0 ? fmtInt : fmtNum;
    return fmt.format(Number(val)) + " kVt·saat";
  }

  function formatAzn(val, decimals) {
    if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
    const fmt = decimals === 2 ? fmtNum2 : fmtInt;
    return fmt.format(Number(val)) + " AZN";
  }

  // A finding that spans the whole file (chronic non-working-day load) has no single window to zoom to.
  function isWholeYear(ep) {
    if (ep.kind === "nonwork_uplift") return true;
    const s = state.series || [];
    return s.length > 0 && ep.start_date === s[0].timestamp.slice(0, 10) && ep.end_date === s[s.length - 1].timestamp.slice(0, 10);
  }

  // Chart colours live in CSS (paper.css); canvas code reads them by role.
  function cv(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  }
  const FONT = '"IBM Plex Mono", "Cascadia Mono", Consolas, monospace';

  function $(id) {
    return document.getElementById(id);
  }

  function showBanner(kind, title, message) {
    const el = $("globalBanner");
    el.className = "banner banner--" + kind;
    $("bannerTitle").textContent = title;
    $("bannerMessage").textContent = message;
  }

  function hideBanner() {
    $("globalBanner").className = "banner hidden";
  }

  async function apiFetch(path, options) {
    const opts = Object.assign({}, options || {});
    const headers = Object.assign({}, opts.headers || {}, {
      "X-User-Id": state.currentUserId
    });
    if (!(opts.body instanceof FormData) && opts.body && typeof opts.body === "object") {
      headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(opts.body);
    }
    opts.headers = headers;

    const res = await fetch(path, opts);
    if (!res.ok) {
      let detail = { code: "http_" + res.status, message: "Sorğu xətası (" + res.status + ")", rows: [] };
      try {
        const errJson = await res.json();
        if (errJson && errJson.detail) {
          detail = typeof errJson.detail === "object"
            ? errJson.detail
            : { code: "error", message: String(errJson.detail), rows: [] };
        }
      } catch (_) {
        // ignore JSON parse failure
      }
      const err = new Error(detail.message || detail.code);
      err.status = res.status;
      err.code = detail.code;
      err.rows = detail.rows || [];
      throw err;
    }
    return res;
  }

  function mergeKnownBuildings(buildings) {
    const map = new Map();
    for (const b of state.knownBuildings) {
      map.set(b.building_id, b);
    }
    for (const b of buildings) {
      map.set(b.building_id, b);
    }
    state.knownBuildings = Array.from(map.values());
  }

  function expandCompactSeries(compact, startIso, regimes) {
    if (!Array.isArray(compact) || compact.length === 0) return [];
    const baseMs = Date.parse(startIso || "2025-01-01T00:00:00+04:00");
    const out = new Array(compact.length);
    for (let i = 0; i < compact.length; i++) {
      const row = compact[i];
      const d = new Date(baseMs + i * 3600000);
      // Format in Baku +04:00
      const baku = new Date(d.getTime() + 4 * 3600000);
      const iso = baku.toISOString().slice(0, 19) + "+04:00";
      out[i] = {
        timestamp: iso,
        actual: row[0],
        baseline: row[1],
        temperature: row[2],
        occupancy: row[3],
        regime: regimes[row[4]] || "İş saatı"
      };
    }
    return out;
  }

  async function initApp() {
    renderMonthTabs();
    const groups = document.querySelectorAll(".month-tabs,.filter-pills,.mode-switch,.preset-bar");
    const sync = () => groups.forEach(g=>g.querySelectorAll("button").forEach(b=>b.setAttribute("aria-pressed",String(b.classList.contains("active")))));
    const watcher = new MutationObserver(sync);
    groups.forEach(g=>watcher.observe(g,{attributes:true,attributeFilter:["class"],subtree:true}));
    sync();
    bindEvents();

    if (location.protocol === "file:") return initDemoMode();
    state.mode = "live";
    try {
      const meRes = await apiFetch("/api/me");
      if (meRes.ok) {
        const me = await meRes.json();
        state.mode = "live";
        applyMeProfile(me);
        const bRes = await apiFetch("/api/buildings");
        const bData = await bRes.json();
        mergeKnownBuildings(bData.items || []);
        if (state.knownBuildings.length > 0) {
          state.currentBuildingId = state.knownBuildings[0].building_id;
        }
        updateConnectionBadge();
        renderUserSelect();
        renderBuildingSelect();
        await loadBuildingAnalyses(state.currentBuildingId);
        return;
      }
    } catch (err) {
      $("connectionBadge").textContent = "API əlçatan deyil";
      $("analysisContent").classList.add("hidden");
      handleApiError(err, "Panel yüklənmədi");
    }
  }

  function initDemoMode() {
    state.mode = "demo";
    const snap = window.ENERGY360_DEMO;
    if (!snap) {
      showBanner("error", "Demo məlumatı tapılmadı", "Nə FastAPI serveri, nə də demo_snapshot.js əlçatandır.");
      return;
    }
    state.profiles = snap.demo_profiles || [];
    const curProf = state.profiles.find((p) => p.user_id === state.currentUserId) || state.profiles[0];
    if (curProf) {
      state.currentUserId = curProf.user_id;
      state.currentRole = curProf.role;
      state.allowedBuildingIds = curProf.building_ids || [];
    }
    state.knownBuildings = (snap.buildings || []).slice();
    state.currentBuildingId = state.knownBuildings[0] ? state.knownBuildings[0].building_id : "b_a";

    const an = snap.analysis;
    an.series = expandCompactSeries(an.compact_series, an.start_iso, an.regimes || ["İş saatı", "Qeyri-iş saatı", "Qeyri-iş günü"]);
    state.demoAnalysesByBuilding = {
      [an.building_id]: [an]
    };

    updateConnectionBadge();
    renderUserSelect();
    renderBuildingSelect();
    loadDemoBuilding(state.currentBuildingId);
  }

  function applyMeProfile(me) {
    state.currentUserId = me.user_id;
    state.currentRole = me.role;
    state.allowedBuildingIds = me.building_ids || [];
    state.profiles = (me.demo_profiles || []).map((p) => ({
      user_id: p.user_id,
      role: p.role,
      building_ids: p.building_ids || [],
      name: p.name || ROLE_LABELS[p.role] || p.user_id
    }));
  }

  function updateConnectionBadge() {
    const badge = $("connectionBadge");
    if (state.mode === "live") {
      badge.textContent = "Canlı API (FastAPI)";
      badge.className = "status-pill status-pill--live";
    } else {
      badge.textContent = "Müstəqil demo rejimi";
      badge.className = "status-pill status-pill--demo";
    }
  }

  function renderUserSelect() {
    const sel = $("userSelect");
    sel.innerHTML = "";
    for (const p of state.profiles) {
      const opt = document.createElement("option");
      opt.value = p.user_id;
      opt.textContent = p.name || ROLE_LABELS[p.role] || p.user_id;
      if (p.user_id === state.currentUserId) opt.selected = true;
      sel.appendChild(opt);
    }
    updateRoleHints();
  }

  function updateRoleHints() {
    const hint = $("rolePermissionHint");
    const statusSel = $("decisionStatusSelect");
    if (state.currentRole === "engineer") {
      hint.textContent = "Baş mühəndis səlahiyyəti aktivdir: tapıntıları təsdiqləyə, yoxlamaya göndərə və ya rədd edə bilərsiniz.";
    } else if (state.currentRole === "operator") {
      hint.textContent = "Operator səlahiyyəti: yalnız «Yerində yoxlama tələb olunur» sorğusu göndərilə bilər (digər statuslar 403 qaytarır).";
      statusSel.value = "needs_check";
    } else {
      hint.textContent = "Cari rol (" + state.currentRole + ") yalnız baxış icazəsinə malikdir. Təsdiq/rədd cəhdi server tərəfindən 403 ilə bloklanır.";
    }
  }

  function renderBuildingSelect() {
    const sel = $("buildingSelect");
    sel.innerHTML = "";
    for (const b of state.knownBuildings) {
      const permitted = state.allowedBuildingIds.includes(b.building_id);
      const opt = document.createElement("option");
      opt.value = b.building_id;
      opt.textContent = b.name + (permitted ? "" : " (icazə yoxdur)");
      if (b.building_id === state.currentBuildingId) opt.selected = true;
      sel.appendChild(opt);
    }
  }

  function renderAnalysisSelect() {
    const wrap = $("analysisFieldWrap");
    const sel = $("analysisSelect");
    sel.innerHTML = "";
    if (!state.analysesList || state.analysesList.length === 0) {
      wrap.classList.add("hidden");
      return;
    }
    wrap.classList.remove("hidden");
    for (const item of state.analysesList) {
      const opt = document.createElement("option");
      opt.value = item.analysis_id;
      const dt = (item.created_at || "").slice(0, 16).replace("T", " ");
      const hashShort = (item.sha256 || "").slice(0, 8);
      opt.textContent = dt + (hashShort ? " · #" + hashShort : " · Nümunə məlumat");
      if (item.analysis_id === state.currentAnalysisId) opt.selected = true;
      sel.appendChild(opt);
    }
  }

  async function loadBuildingAnalyses(buildingId) {
    state.currentBuildingId = buildingId;
    renderBuildingSelect();

    if (state.mode === "demo") {
      loadDemoBuilding(buildingId);
      return;
    }

    try {
      const res = await apiFetch("/api/analyses?building_id=" + encodeURIComponent(buildingId));
      const data = await res.json();
      state.analysesList = data.items || [];
      renderAnalysisSelect();

      if (state.analysesList.length === 0) {
        state.currentAnalysisId = null;
        $("analysisContent").classList.add("hidden");
        $("emptyBuildingState").classList.remove("hidden");
        return;
      }

      $("emptyBuildingState").classList.add("hidden");
      $("analysisContent").classList.remove("hidden");
      await loadLiveAnalysis(state.analysesList[0].analysis_id);
    } catch (err) {
      handleApiError(err, "Bina analizlərinə giriş rədd edildi");
    }
  }

  function loadDemoBuilding(buildingId) {
    if (!state.allowedBuildingIds.includes(buildingId)) {
      showBanner(
        "error",
        "403 — Bina icazəsi rədd edildi",
        "Cari istifadəçi (" + state.currentUserId + ") «" + buildingId + "» binasının telemetriyasına baxmaq səlahiyyətinə malik deyil."
      );
      return;
    }
    const list = (state.demoAnalysesByBuilding && state.demoAnalysesByBuilding[buildingId]) || [];
    state.analysesList = list;
    renderAnalysisSelect();
    if (list.length === 0) {
      $("analysisContent").classList.add("hidden");
      $("emptyBuildingState").classList.remove("hidden");
      return;
    }
    $("emptyBuildingState").classList.add("hidden");
    $("analysisContent").classList.remove("hidden");

    const an = list[0];
    state.currentAnalysisId = an.analysis_id;
    const bld = state.knownBuildings.find((b) => b.building_id === buildingId) || state.knownBuildings[0];
    state.summary = {
      analysis_id: an.analysis_id,
      building_id: buildingId,
      building: bld,
      sha256: an.sha256,
      equipment_sha256: an.equipment_sha256,
      model_version: an.model_version,
      total_kwh: an.total_kwh,
      excess_kwh: an.excess_kwh,
      episode_count: an.episode_count,
      equipment: an.equipment || [],
      sim_base: an.sim_base
    };
    state.series = an.series || [];
    state.episodes = an.episodes || [];
    state.episodeDetailsCache = {};
    for (const ep of state.episodes) {
      state.episodeDetailsCache[ep.ep_id] = ep;
    }
    state.selectedEpId = state.episodes[0] ? state.episodes[0].ep_id : 1;
    if (bld && bld.tariff) {
      $("simTariffInput").value = bld.tariff;
    }
    renderAllAnalysisViews();
  }

  async function loadLiveAnalysis(analysisId) {
    state.currentAnalysisId = analysisId;
    state.episodeDetailsCache = {};
    renderAnalysisSelect();
    try {
      const [sumRes, epRes] = await Promise.all([
        apiFetch("/api/analyses/" + encodeURIComponent(analysisId) + "/summary"),
        apiFetch("/api/analyses/" + encodeURIComponent(analysisId) + "/episodes")
      ]);
      const summary = await sumRes.json();
      const epData = await epRes.json();

      state.summary = summary;
      state.series = summary.series || [];
      state.episodes = epData.items || [];
      state.selectedEpId = state.episodes[0] ? state.episodes[0].ep_id : 1;
      if (summary.building && summary.building.tariff) {
        $("simTariffInput").value = summary.building.tariff;
      }
      renderAllAnalysisViews();
      if (Array.isArray(summary.issues) && summary.issues.length) {
        showBanner("warn", "Fayl düzəlişlərlə oxundu", summary.issues.join(". ") + ".");
      }
    } catch (err) {
      handleApiError(err, "Analiz məlumatları yüklənmədi");
    }
  }

  function renderAllAnalysisViews() {
    Engineering.start(state, apiFetch);
    clearChat();
    $("askLink").hidden = $("askCard").hidden = state.mode !== "live";
    renderHeaderMeta();
    renderKpiStrip();
    renderEquipmentBar();
    renderTelemetryChart();
    renderEpisodesTable();
    if (state.selectedEpId) {
      selectEpisode(state.selectedEpId, false);
    }
    triggerSimulation();
  }

  function renderHeaderMeta() {
    if (!state.summary) return;
    const b = state.summary.building || {};
    const sha = (state.summary.sha256 || "").slice(0, 10);
    $("modelMetaText").textContent =
      "Model: " + (state.summary.model_version || "detector_v2") +
      (sha ? " · SHA-256: " + sha : " · Nümunə məlumat") +
      (b.area ? " · Sahə: " + fmtInt.format(b.area) + " m² (" + b.floors + " mərtəbə)" : "");
  }

  function renderKpiStrip() {
    if (!state.summary) return;
    const total = Number(state.summary.total_kwh || 0);
    const excess = Number(state.summary.excess_kwh || 0);
    const share = total > 0 ? (excess / total) * 100 : 0;
    $("modelEvidence").hidden = !(
      state.summary.sha256 === "2f68afdd9f217b74f7e1e29ed4248867c3f35dc030a8a6857114312500c5b148" &&
      state.summary.equipment_sha256 === "4167af3079faf1e162f5357b07fb8fc1b0e68540298f0802fbdd275872adc747" &&
      state.summary.building_id === "b_a" && state.summary.model_version === "detector_v2+scenario_v4.1"
    );
    const b = state.summary.building || {};

    $("kpiTotalKwh").textContent = formatKwh(total, 1);
    $("kpiBuildingMeta").textContent = (b.name || "A binası") + " · " + fmtInt.format(state.series.length || 8760) + " saat";

    $("kpiExcessKwh").textContent = formatKwh(excess, 1);
    $("kpiExcessShare").textContent = "İllik ümumi sərfiyyatın " + fmtNum2.format(share) + "% hissəsi";

    let approved = 0;
    let needsCheck = 0;
    let rejected = 0;
    for (const ep of state.episodes) {
      const st = ep.decision && ep.decision.status;
      if (st === "approved") approved++;
      else if (st === "needs_check") needsCheck++;
      else if (st === "rejected") rejected++;
    }
    const pending = state.episodes.length - approved - needsCheck - rejected;
    $("kpiEpisodeCount").textContent = state.episodes.length + " / 25 sətir";
    $("kpiDecisionSummary").textContent =
      "Təsdiq: " + approved + " · Yoxlama: " + needsCheck + " · Rədd: " + rejected + " · Gözləyir: " + pending;
  }

  function renderEquipmentBar() {
    // Spec-sheet list: one row per group, a hairline meter scaled to the largest group.
    const eq = (state.summary && state.summary.equipment) || [];
    const stack = $("equipmentStack");
    const legend = $("equipmentLegend");
    stack.innerHTML = "";
    legend.innerHTML = "";

    if (eq.length === 0) {
      $("equipmentTotalBadge").textContent = "Yüklənməyib";
      $("equipmentHashNote").textContent = "Bu analiz üçün 6 qruplu avadanlıq alt-sayğac cədvəli təqdim edilməyib.";
      return;
    }

    const sum = eq.reduce((acc, item) => acc + Number(item.kwh || 0), 0);
    const sorted = eq.slice().sort((a, b) => Number(b.kwh) - Number(a.kwh));
    const top = Number(sorted[0].kwh) || 1;
    $("equipmentTotalBadge").textContent = formatKwh(sum, 0);
    const eqSha = (state.summary.equipment_sha256 || "").slice(0, 10);
    $("equipmentHashNote").textContent = eqSha ? "Alt-sayğaclar, SHA-256 " + eqSha : "İllik göstəricilər";

    sorted.forEach((item) => {
      const val = Number(item.kwh || 0);
      const pct = sum > 0 ? (val / sum) * 100 : 0;
      const row = document.createElement("div");
      row.className = "eq-row";
      row.innerHTML =
        '<span class="eq-row-name">' + escapeHtml(item.name) + "</span>" +
        '<span class="eq-row-pct">' + fmtNum.format(pct) + " %</span>" +
        '<span class="eq-row-val">' + fmtInt.format(val) + "</span>" +
        '<span class="eq-row-meter"><i style="width:' + ((100 * val) / top).toFixed(1) + '%"></i></span>';
      legend.appendChild(row);
    });
  }


  function renderMonthTabs() {
    const wrap = $("monthTabs");
    wrap.innerHTML = "";
    MONTHS_AZ.forEach((label, idx) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "month-tab" + (state.selectedMonth === idx && !state.focusEpisode ? " active" : "");
      btn.textContent = label;
      btn.addEventListener("click", () => {
        state.selectedMonth = idx;
        state.focusEpisode = false;
        $("focusEpisodeBtn").classList.remove("btn-primary");
        $("focusEpisodeBtn").classList.add("btn-secondary");
        updateMonthTabActive();
        renderTelemetryChart();
      });
      wrap.appendChild(btn);
    });
  }

  function updateMonthTabActive() {
    const buttons = $("monthTabs").querySelectorAll(".month-tab");
    buttons.forEach((btn, idx) => {
      btn.classList.toggle("active", !state.focusEpisode && state.selectedMonth === idx);
    });
  }

  function getFilteredSeriesSlice() {
    const all = state.series || [];
    if (all.length === 0) return [];

    const selEp = state.episodes.find((e) => e.ep_id === state.selectedEpId);
    if (state.focusEpisode && selEp && !isWholeYear(selEp)) {
      const sdMs = Date.parse(selEp.start_date + "T00:00:00+04:00") - 48 * 3600000;
      const edMs = Date.parse(selEp.end_date + "T23:59:59+04:00") + 48 * 3600000;
      const sub = all.filter((pt) => {
        const ms = Date.parse(pt.timestamp);
        return ms >= sdMs && ms <= edMs;
      });
      if (sub.length > 0) return sub;
    }

    if (state.selectedMonth >= 1 && state.selectedMonth <= 12) {
      const mStr = String(state.selectedMonth).padStart(2, "0");
      return all.filter((pt) => pt.timestamp.slice(5, 7) === mStr);
    }
    return all;
  }

  function renderTelemetryChart() {
    const canvas = $("telemetryCanvas");
    const ctx = canvas.getContext("2d");
    const rawSlice = getFilteredSeriesSlice();

    const rect = canvas.getBoundingClientRect();
    const cssW = Math.max(320, Math.floor(rect.width || 960));
    const cssH = 290;
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.floor(cssW * dpr);
    canvas.height = Math.floor(cssH * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, cssW, cssH);

    if (rawSlice.length === 0) {
      ctx.fillStyle = cv("--chart-text");
      ctx.font = '13px ' + FONT;
      ctx.fillText("Saatlıq telemetriya seriyası mövcud deyil.", 24, cssH / 2);
      state.chartViewPoints = [];
      return;
    }

    // Aggregate into clean 6-hour blocks only when showing full 8,760-hour year
    let points = rawSlice;
    const bucketHours = rawSlice.length > 2200 ? 6 : 1;
    if (bucketHours > 1) {
      const agg = [];
      for (let i = 0; i < rawSlice.length; i += bucketHours) {
        const chunk = rawSlice.slice(i, i + bucketHours);
        let sumA = 0, sumB = 0, sumT = 0, sumO = 0;
        for (const c of chunk) {
          sumA += c.actual;
          sumB += c.baseline;
          sumT += c.temperature;
          sumO += c.occupancy;
        }
        const n = chunk.length;
        agg.push({
          timestamp: chunk[0].timestamp,
          actual: sumA / n,
          baseline: sumB / n,
          temperature: sumT / n,
          occupancy: Math.round(sumO / n),
          regime: chunk[0].regime,
          bucketHours: n
        });
      }
      points = agg;
    }
    state.chartViewPoints = points;

    const padL = 54, padR = 18, padT = 18, padB = 30;
    const plotW = cssW - padL - padR;
    const plotH = cssH - padT - padB;

    let maxY = 10;
    for (const p of points) {
      if (p.actual > maxY) maxY = p.actual;
      if (p.baseline > maxY) maxY = p.baseline;
    }
    maxY = Math.ceil((maxY * 1.08) / 50) * 50;

    const xOf = (i) => padL + (points.length <= 1 ? 0 : (i / (points.length - 1)) * plotW);
    const yOf = (v) => padT + plotH - (v / maxY) * plotH;

    // Horizontal gridlines & Y labels
    ctx.strokeStyle = cv("--chart-grid");
    ctx.lineWidth = 1;
    ctx.fillStyle = cv("--chart-text");
    ctx.font = '11px ' + FONT;
    ctx.textAlign = "right";
    const ySteps = 4;
    for (let s = 0; s <= ySteps; s++) {
      const val = (maxY / ySteps) * s;
      const y = Math.round(yOf(val)) + 0.5;
      ctx.beginPath();
      ctx.moveTo(padL, y);
      ctx.lineTo(cssW - padR, y);
      ctx.stroke();
      ctx.fillText(String(Math.round(val)), padL - 7, y + 3);
    }

    // Highlight selected episode window on chart
    const selEp = state.episodes.find((e) => e.ep_id === state.selectedEpId);
    if (selEp && !isWholeYear(selEp)) {
      let firstIdx = -1, lastIdx = -1;
      for (let i = 0; i < points.length; i++) {
        const dStr = points[i].timestamp.slice(0, 10);
        if (dStr >= selEp.start_date && dStr <= selEp.end_date) {
          if (firstIdx === -1) firstIdx = i;
          lastIdx = i;
        }
      }
      if (firstIdx !== -1) {
        const x1 = xOf(firstIdx);
        const x2 = Math.max(x1 + 4, xOf(lastIdx));
        ctx.fillStyle = cv("--chart-focus");
        ctx.fillRect(x1, padT, x2 - x1, plotH);
        ctx.strokeStyle = "rgba(200, 75, 17, 0.45)";
        ctx.setLineDash([4, 3]);
        ctx.strokeRect(x1 + 0.5, padT + 0.5, Math.max(1, x2 - x1 - 1), plotH - 1);
        ctx.setLineDash([]);
      }
    }

    // Shaded positive excess segments (actual > baseline)
    ctx.fillStyle = cv("--chart-excess-fill");
    for (let i = 0; i < points.length - 1; i++) {
      const p0 = points[i];
      const p1 = points[i + 1];
      if (p0.actual > p0.baseline || p1.actual > p1.baseline) {
        const x0 = xOf(i), x1 = xOf(i + 1);
        ctx.beginPath();
        ctx.moveTo(x0, yOf(Math.max(p0.actual, p0.baseline)));
        ctx.lineTo(x1, yOf(Math.max(p1.actual, p1.baseline)));
        ctx.lineTo(x1, yOf(p1.baseline));
        ctx.lineTo(x0, yOf(p0.baseline));
        ctx.closePath();
        ctx.fill();
      }
    }

    // Baseline (shadow building): dashed graphite
    ctx.strokeStyle = cv("--chart-baseline");
    ctx.setLineDash([4, 3]);
    ctx.lineWidth = 1.25;
    ctx.beginPath();
    for (let i = 0; i < points.length; i++) {
      const x = xOf(i), y = yOf(points[i].baseline);
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    ctx.stroke();

    ctx.setLineDash([]);
    // Actual load: measured blue
    ctx.strokeStyle = cv("--chart-actual");
    ctx.lineWidth = bucketHours > 1 ? 1.2 : 1.5;
    ctx.beginPath();
    for (let i = 0; i < points.length; i++) {
      const x = xOf(i), y = yOf(points[i].actual);
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    ctx.stroke();

    // X-axis date ticks
    ctx.fillStyle = cv("--chart-text");
    ctx.textAlign = "center";
    const tickCount = Math.min(8, points.length);
    for (let t = 0; t < tickCount; t++) {
      const idx = Math.floor((t / Math.max(1, tickCount - 1)) * (points.length - 1));
      const x = xOf(idx);
      const label = points[idx].timestamp.slice(5, 10);
      ctx.fillText(label, x, cssH - 9);
    }

    // Hover crosshair
    if (state.hoverIndex >= 0 && state.hoverIndex < points.length) {
      const hi = state.hoverIndex;
      const hp = points[hi];
      const hx = Math.round(xOf(hi)) + 0.5;
      ctx.strokeStyle = cv("--chart-text");
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(hx, padT);
      ctx.lineTo(hx, padT + plotH);
      ctx.stroke();

      ctx.fillStyle = cv("--chart-baseline");
      ctx.beginPath();
      ctx.arc(hx, yOf(hp.baseline), 3.5, 0, Math.PI * 2);
      ctx.fill();

      ctx.fillStyle = hp.actual > hp.baseline + 5 ? cv("--chart-excess") : cv("--chart-actual");
      ctx.beginPath();
      ctx.arc(hx, yOf(hp.actual), 4, 0, Math.PI * 2);
      ctx.fill();
    }

    $("chartSubtitle").textContent = bucketHours > 1
      ? "İllik görünüş · 6 saatlıq ortalamalar. Saatlıq təhlil üçün ay seçin."
      : "Saatlıq dəqiqlik (" + points.length + " saat) · Faktiki sərfiyyat və gözlənilən səviyyə";
  }

  function renderEpisodesTable() {
    const tbody = $("episodesTableBody");
    tbody.innerHTML = "";

    const filtered = state.episodes.filter((ep) => {
      const st = (ep.decision && ep.decision.status) || "pending";
      return state.statusFilter === "all" || st === state.statusFilter;
    });

    if (filtered.length === 0) {
      const tr = document.createElement("tr");
      tr.innerHTML = '<td colspan="6" class="muted-note">Seçilmiş süzgəc üzrə tapıntı yoxdur.</td>';
      tbody.appendChild(tr);
      return;
    }

    for (const ep of filtered) {
      const st = (ep.decision && ep.decision.status) || "pending";
      const tr = document.createElement("tr");
      if (ep.ep_id === state.selectedEpId) tr.classList.add("selected");
      if (st === "rejected") tr.classList.add("row-rejected");

      const dateText = ep.start_date === ep.end_date
        ? ep.start_date
        : ep.start_date + " – " + ep.end_date;

      const pillClass = st === "pending" ? "status-pill--neutral" : "status-pill--" + st;

      tr.innerHTML =
        "<td><strong>" + ep.row_no + "</strong></td>" +
        "<td>" + escapeHtml(dateText) + "</td>" +
        "<td>" + escapeHtml(ep.part_of_day) + "</td>" +
        '<td class="num"><strong>' + fmtNum2.format(ep.excess_kwh) + "</strong></td>" +
        '<td class="cause-cell">' + escapeHtml(ep.cause) + "</td>" +
        '<td><span class="status-pill ' + pillClass + '">' + STATUS_LABELS[st] + "</span></td>";

      const open = document.createElement("button");
      Engineering.badge(tr.querySelector(".cause-cell"),ep);
      open.className = "row-open";
      open.type = "button";
      open.textContent = tr.cells[0].textContent;
      open.setAttribute("aria-label", "Tapıntını aç " + ep.ep_id);
      tr.cells[0].replaceChildren(open);
      tr.addEventListener("click", () => {
        if (document.activeElement === open) {
          $("inspTitle").tabIndex = -1;
          $("inspTitle").focus({preventScroll:true});
        }
        selectEpisode(ep.ep_id, true);
      });
      tbody.appendChild(tr);
    }
  }

  async function selectEpisode(epId, redrawChart) {
    const original = state.currentAnalysisId;
    const originalUser = state.currentUserId;
    Engineering.clear();
    state.selectedEpId = epId;
    renderEpisodesTable();
    if (redrawChart) {
      renderTelemetryChart();
    }

    let detail = state.episodeDetailsCache[epId];
    if (!detail && state.mode === "live" && state.currentAnalysisId) {
      try {
        const res = await apiFetch(
          "/api/analyses/" + encodeURIComponent(state.currentAnalysisId) + "/episodes/" + encodeURIComponent(epId)
        );
        detail = await res.json();
          if (state.currentAnalysisId !== original || state.currentUserId !== originalUser || state.selectedEpId !== epId) return;
        state.episodeDetailsCache[epId] = detail;
      } catch (err) {
        handleApiError(err, "Epizod təfərrüatı yüklənmədi");
        return;
      }
    }

    if (detail) {
      renderEpisodeInspector(detail);
    }
  }

  function renderEpisodeInspector(ep) {
    Engineering.inspect(ep);
    $("inspRowBadge").textContent = "Sətir #" + ep.row_no;
    const range = ep.start_date === ep.end_date ? ep.start_date : ep.start_date + " – " + ep.end_date;
    $("inspTitle").textContent = range;
    $("inspExcessKwh").textContent = formatKwh(ep.excess_kwh, 2);
    $("inspPartOfDay").textContent = ep.part_of_day;
    $("inspCompMethod").textContent = ep.comparison_method || "Eyni saat və rejim üzrə oxşar normal saatlar";

    const isChronicAnnual = ep.kind === "nonwork_uplift" || (ep.part_of_day === "qeyri-iş günü" && ep.start_date.slice(5) === "01-01" && ep.end_date.slice(5) === "12-31");
    const chrEl = $("inspChronicNote");
    if (ep.comparison_note || isChronicAnnual) {
      chrEl.textContent = ep.comparison_note ||
        "İllik xroniki sətir: qeyri-iş günü saatları uyğun temperaturlu iş günü gecə baza saatları ilə müqayisə olunub.";
      chrEl.classList.remove("hidden");
    } else {
      chrEl.classList.add("hidden");
    }

    const peerCount = Number(ep.peer_count || (ep.peer_hours ? ep.peer_hours.length : 0));
    const warnEl = $("inspLowPeerWarning");
    if (peerCount < 15) {
      warnEl.textContent =
        "Məhdud müqayisə xəbərdarlığı: bu epizod üçün yalnız " + peerCount +
        " oxşar normal saat tapılıb (<15). Nəticəni alt-sayğacla əlavə yoxlayın.";
      warnEl.classList.remove("hidden");
    } else {
      warnEl.classList.add("hidden");
    }

    // Explanation block
    const expl = ep.explanation || {};
    const srcBadge = $("explSourceBadge");
    if (expl.source === "local_llm") {
      srcBadge.textContent = "Lokal LLM (Qwen3)";
      srcBadge.className = "status-pill status-pill--live";
    } else {
      srcBadge.textContent = "Deterministik şablon";
      srcBadge.className = "status-pill status-pill--neutral";
    }
    $("explLatencyBadge").textContent = (expl.latency_ms !== undefined ? expl.latency_ms : 1) + " ms";
    $("explText").textContent = expl.text_az || ep.evidence || "—";

    const chips = $("explStepChips");
    chips.innerHTML = "";
    for (const code of expl.step_codes || []) {
      const span = document.createElement("span");
      span.className = "step-chip";
      span.textContent = STEP_CODE_LABELS[code] ? code + " · " + STEP_CODE_LABELS[code] : code;
      chips.appendChild(span);
    }

    const stepList = $("explStepList");
    stepList.innerHTML = "";
    if (Array.isArray(expl.steps_az) && expl.steps_az.length > 0) {
      stepList.classList.remove("hidden");
      for (const s of expl.steps_az) {
        const li = document.createElement("li");
        li.textContent = s;
        stepList.appendChild(li);
      }
    } else {
      stepList.classList.add("hidden");
    }

    // Reference hour & Peer hours
    $("peerCountBadge").textContent = "n = " + peerCount;
    $("peerTableCount").textContent = String(peerCount);
    const peers = ep.peer_hours || [];
    const ref = ep.reference_hour;

    if (ref) {
      const peerVals = peers.map((p) => Number(p.actual)).sort((a, b) => a - b);
      const med = peerVals.length > 0 ? peerVals[Math.floor(peerVals.length / 2)] : ref.baseline;
      const delta = Number(ref.actual) - med;
      $("refHourBox").innerHTML =
        "<strong>İstinad pik saatı:</strong> " + escapeHtml(ref.timestamp.slice(0, 16).replace("T", " ")) +
        " · Fakt: <strong>" + fmtNum.format(ref.actual) + " kVt·s</strong>" +
        " · Oxşar median: <strong>" + fmtNum.format(med) + " kVt·s</strong>" +
        " (+" + fmtNum.format(delta) + " kVt·s) · " +
        fmtNum.format(ref.temperature) + " °C, " + fmtInt.format(ref.occupancy) + " nəfər";
    } else {
      $("refHourBox").textContent = ep.evidence || "İstinad saatı məlumatı yoxdur.";
    }

    drawPeerStrip(ref, peers);

    const peerBody = $("peerTableBody");
    peerBody.innerHTML = "";
    for (const p of peers) {
      const tr = document.createElement("tr");
      tr.innerHTML =
        "<td>" + escapeHtml(p.timestamp.slice(0, 16).replace("T", " ")) + "</td>" +
        '<td class="num">' + fmtNum.format(p.actual) + "</td>" +
        '<td class="num">' + fmtNum.format(p.baseline) + "</td>" +
        '<td class="num">' + fmtNum.format(p.temperature) + " °C</td>" +
        '<td class="num">' + fmtInt.format(p.occupancy) + "</td>";
      peerBody.appendChild(tr);
    }

    // Decision form & history
    const curVer = ep.decision ? Number(ep.decision.version) : 0;
    $("decisionVersionBadge").textContent = "Versiya v" + curVer;
    if (ep.decision) {
      $("decisionStatusSelect").value = ep.decision.status;
      $("decisionReasonInput").value = ep.decision.reason || "";
      $("decisionNoteInput").value = ep.decision.note || "";
    } else {
      $("decisionStatusSelect").value = state.currentRole === "operator" ? "needs_check" : "approved";
      $("decisionReasonInput").value = "";
      $("decisionNoteInput").value = "";
    }

    renderDecisionHistory(ep.decision_history || []);
  }

  function drawPeerStrip(ref, peers) {
    const canvas = $("peerStripCanvas");
    const ctx = canvas.getContext("2d");
    const rect = canvas.getBoundingClientRect();
    const cssW = Math.max(280, Math.floor(rect.width || 380));
    const cssH = 68;
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.floor(cssW * dpr);
    canvas.height = Math.floor(cssH * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, cssW, cssH);

    if (!ref || peers.length === 0) {
      ctx.fillStyle = cv("--chart-text");
      ctx.font = '12px ' + FONT;
      ctx.fillText("Oxşar saat paylanması mövcud deyil.", 14, 38);
      return;
    }

    const vals = peers.map((p) => Number(p.actual));
    const sorted = vals.slice().sort((a, b) => a - b);
    const med = sorted[Math.floor(sorted.length / 2)];
    const minV = Math.min(sorted[0], Number(ref.actual)) * 0.9;
    const maxV = Math.max(sorted[sorted.length - 1], Number(ref.actual)) * 1.06;
    const span = Math.max(1, maxV - minV);

    const padL = 18, padR = 18, midY = 32;
    const xOf = (v) => padL + ((v - minV) / span) * (cssW - padL - padR);

    // Axis track
    ctx.strokeStyle = cv("--chart-grid");
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(padL, midY);
    ctx.lineTo(cssW - padR, midY);
    ctx.stroke();

    // Peer dots
    ctx.fillStyle = cv("--chart-peer");
    for (const v of vals) {
      ctx.beginPath();
      ctx.arc(xOf(v), midY, 4.5, 0, Math.PI * 2);
      ctx.fill();
    }

    // Median marker
    const mx = xOf(med);
    ctx.strokeStyle = cv("--chart-actual");
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(mx, midY - 12);
    ctx.lineTo(mx, midY + 12);
    ctx.stroke();

    // Reference peak hour diamond
    const rx = xOf(Number(ref.actual));
    ctx.fillStyle = cv("--chart-excess");
    ctx.beginPath();
    ctx.moveTo(rx, midY - 9);
    ctx.lineTo(rx + 8, midY);
    ctx.lineTo(rx, midY + 9);
    ctx.lineTo(rx - 8, midY);
    ctx.closePath();
    ctx.fill();

    ctx.font = '11px ' + FONT;
    ctx.fillStyle = cv("--chart-actual");
    ctx.textAlign = "left";
    ctx.fillText("Normal median: " + fmtNum.format(med) + " kVt·s", padL, 58);

    ctx.fillStyle = cv("--chart-excess");
    ctx.textAlign = "right";
    ctx.fillText("İstinad pik: " + fmtNum.format(ref.actual) + " kVt·s", cssW - padR, 58);
  }

  function renderDecisionHistory(history) {
    const wrap = $("decisionHistoryList");
    wrap.innerHTML = "";
    if (!history || history.length === 0) {
      wrap.innerHTML = '<p class="muted-note">Bu sətir üzrə hələ mühəndis qərarı qeydə alınmayıb.</p>';
      return;
    }

    const rev = history.slice().reverse();
    for (const h of rev) {
      const div = document.createElement("div");
      div.className = "history-item";
      const pillClass = "status-pill--" + h.status;
      const ts = (h.timestamp || "").slice(0, 19).replace("T", " ");
      div.innerHTML =
        '<div class="history-item-head">' +
        '<span><strong>v' + h.version + '</strong> · ' + escapeHtml(h.user_id) + ' · <span class="status-pill ' + pillClass + '">' + STATUS_LABELS[h.status] + "</span></span>" +
        '<span class="mono-tag">' + escapeHtml(ts) + "</span>" +
        "</div>" +
        "<div>" + escapeHtml(h.reason) + (h.note ? " — <em>" + escapeHtml(h.note) + "</em>" : "") + "</div>";
      wrap.appendChild(div);
    }
  }

  async function submitDecision() {
    const ep = state.episodeDetailsCache[state.selectedEpId] ||
      state.episodes.find((e) => e.ep_id === state.selectedEpId);
    if (!ep) return;

    const status = $("decisionStatusSelect").value;
    const reason = $("decisionReasonInput").value.trim();
    const note = $("decisionNoteInput").value.trim();
    if (!reason) {
      showBanner("warn", "Əsaslandırma tələb olunur", "Mühəndis qərarını qeydə almaq üçün qısa səbəb daxil edin.");
      $("decisionReasonInput").focus();
      return;
    }

    const curVersion = ep.decision ? Number(ep.decision.version) : 0;
    const payload = {
      status: status,
      reason: reason,
      note: note,
      version: curVersion
    };

    if (state.mode === "demo") {
      if (!(state.currentRole === "engineer" || (state.currentRole === "operator" && status === "needs_check"))) {
        showBanner(
          "error",
          "403 — İcazə rədd edildi",
          "Cari rol (" + state.currentRole + ") «" + STATUS_LABELS[status] + "» qərarı verə bilməz."
        );
        return;
      }
      const record = {
        status: status,
        reason: reason,
        note: note,
        version: curVersion + 1,
        user_id: state.currentUserId,
        timestamp: new Date(Date.now() + 4 * 3600000).toISOString().slice(0, 19) + "+04:00",
        sha256: state.summary.sha256,
        model_version: state.summary.model_version
      };
      ep.decision = record;
      ep.decision_history = ep.decision_history || [];
      ep.decision_history.push(record);
      renderKpiStrip();
      renderEpisodesTable();
      renderEpisodeInspector(ep);
      showBanner("ok", "Demo qərarı (v" + record.version + ")", "Qərar yalnız bu səhifədə görünür. Yenilədikdə silinəcək.");
      return;
    }

    try {
      const res = await apiFetch(
        "/api/analyses/" + encodeURIComponent(state.currentAnalysisId) +
        "/episodes/" + encodeURIComponent(ep.ep_id) + "/decision",
        { method: "POST", body: payload }
      );
      const saved = await res.json();

      // Update summary row & reload detail
      const rowInList = state.episodes.find((e) => e.ep_id === ep.ep_id);
      if (rowInList) rowInList.decision = saved;
      Engineering.summary();
      delete state.episodeDetailsCache[ep.ep_id];
      renderKpiStrip();
      await selectEpisode(ep.ep_id, false);
      showBanner("ok", "Qərar serverdə təsdiqləndi (v" + saved.version + ")", "Sətir #" + ep.row_no + " üzrə dəyişiklik SQLite audit cədvəlinə yazıldı.");
    } catch (err) {
      if (err.status === 409) {
        delete state.episodeDetailsCache[ep.ep_id];
        await loadLiveAnalysis(state.currentAnalysisId);
        showBanner("warn", "409 — Köhnəlmiş versiya aşkarlandı", "Bu epizod üzrə başqa qərar yazılıb. Cədvəl son versiyaya yeniləndi.");
        return;
      }
      if (!err.status) {
        showBanner("error", "Qərarın saxlanması təsdiqlənmədi", "Əlaqəni bərpa edin və yenidən göndərməzdən əvvəl qərar tarixçəsini yoxlayın.");
        return;
      }
      handleApiError(err, "Qərar qeydə alınmadı");
    }
  }

  function readSimInputs() {
    const delay = Math.max(0, parseInt($("simDelayInput").value || "3", 10));
    const capturePct = Number($("simCaptureInput").value || 50);
    const chronicPct = Number($("simChronicInput").value || 50);
    const reboundPct = Number($("simReboundInput").value || 10);
    const buildingCount = Math.max(1, parseInt($("simBuildingCount").value || "20", 10));
    const tariff = Math.max(0.01, Number($("simTariffInput").value || 0.125));
    const license = Math.max(0, Number($("simLicenseInput").value || 15000));
    const escoPct = Math.min(100, Math.max(0, Number($("simEscoShareInput").value || 25)));
    const integrationPerBld = Math.max(0, Number($("simIntegrationInput").value || 0));

    $("simDelayOut").textContent = delay + " saat";
    $("simCaptureOut").textContent = capturePct + "%";
    $("simChronicOut").textContent = chronicPct + "%";
    $("simReboundOut").textContent = reboundPct + "%";

    return {
      delay_hours: delay,
      capture_rate: capturePct / 100,
      chronic_share: chronicPct / 100,
      rebound: reboundPct / 100,
      tariff: tariff,
      commercial_mode: state.commercialMode,
      building_count: buildingCount,
      annual_license_azn: license,
      integration_cost_per_building_azn: integrationPerBld,
      esco_share: escoPct / 100
    };
  }

  function simulateLocally(opts) {
    const sb = state.summary && state.summary.sim_base;
    if (!sb) return null;

    let activeCombined = 0;
    let activeOffPotRoom = 0;
    const rows = sb.active_rows || [];
    for (let i = 0; i < rows.length; i++) {
      // [is_off, age, excess, hvac, light, ahu, potential]
      const r = rows[i];
      const isOff = r[0] === 1;
      const age = r[1];
      const ex = r[2];
      const hvac = r[3];
      const light = r[4];
      const ahu = r[5];
      const pot = r[6];

      const rawAct = age >= opts.delay_hours ? ex * opts.capture_rate : 0;
      const action = Math.min(rawAct, hvac);
      const comb = light + action + Math.min(ahu, hvac - action);
      activeCombined += comb;
      if (isOff) {
        activeOffPotRoom += Math.max(0, pot - comb);
      }
    }

    const totalCombined = Number(sb.clean_combined_sum || 0) + activeCombined;
    const totalOffRoom = Number(sb.clean_off_pot_sum || 0) + activeOffPotRoom;
    const extra = Math.min(totalOffRoom, opts.chronic_share * Number(sb.chronic_rem_base || 0));
    const energyPerBuilding = (1 - opts.rebound) * (totalCombined + extra);

    const gross = energyPerBuilding * opts.tariff * opts.building_count;
    const fee = opts.commercial_mode === "esco"
      ? gross * opts.esco_share
      : opts.annual_license_azn;
    const integration = opts.integration_cost_per_building_azn * opts.building_count;

    return {
      annual_kwh_per_building: energyPerBuilding,
      gross_azn: gross,
      fee_azn: fee,
      integration_azn: integration,
      first_year_net_azn: gross - fee - integration,
      recurring_net_azn: gross - fee
    };
  }

  function triggerSimulation() {
    const revision = ++state.simRevision;
    const analysis = state.currentAnalysisId;
    const stale = () => revision !== state.simRevision || analysis !== state.currentAnalysisId;
    const opts = readSimInputs();
    if (state.simTimer) clearTimeout(state.simTimer);

    if (state.mode === "demo") {
      const hasEq = state.summary && state.summary.equipment && state.summary.equipment.length > 0;
      if (!hasEq && (!state.summary || !state.summary.sim_base || !state.summary.sim_base.active_rows.length)) {
        setSimEquipmentMissing(true);
        return;
      }
      setSimEquipmentMissing(false);
      const res = simulateLocally(opts);
      if (res) renderSimulationResult(res, opts);
      return;
    }

    state.simTimer = setTimeout(async () => {
      if (!analysis || stale()) return;
      try {
        const res = await apiFetch(
          "/api/analyses/" + encodeURIComponent(state.currentAnalysisId) + "/simulate",
          { method: "POST", body: opts }
        );
        const data = await res.json();
        if (stale()) return;
        setSimEquipmentMissing(false);
        renderSimulationResult(data, opts);
      } catch (err) {
        if (stale()) return;
        if (err.code === "equipment_required") {
          setSimEquipmentMissing(true);
          return;
        }
        state.lastSimResult = null;
        document.querySelector(".sim-results-pane").classList.add("hidden");
        $("kpiSimPerBuilding").textContent = "Hesablanmadı";
        $("kpiSimSubtitle").textContent = "Əlaqəni yoxlayıb ssenarini yenidən seçin";
        handleApiError(err, "Simulyasiya hesablanmadı");
      }
    }, 90);
  }

  function setSimEquipmentMissing(missing) {
    state.equipmentMissingForSim = missing;
    $("simEquipmentWarning").classList.toggle("hidden", !missing);
    $("simBodyWrap").classList.toggle("hidden", missing);
    if (missing) {
      $("kpiSimPerBuilding").textContent = "Alt-sayğac tələb olunur";
      $("kpiSimSubtitle").textContent = "6 qruplu avadanlıq faylını əlavə edin";
    }
  }

  function renderSimulationResult(res, opts) {
    document.querySelector(".sim-results-pane").classList.remove("hidden");
    state.lastSimResult = res;
    const kwh1 = Number(res.annual_kwh_per_building || 0);
    const azn1 = kwh1 * opts.tariff;
    const totalKwhPortfolio = kwh1 * opts.building_count;

    $("kpiSimPerBuilding").textContent = formatAzn(azn1, 0) + " / il";
    $("kpiSimSubtitle").textContent =
      fmtInt.format(kwh1) + " kVt·saat · " +
      (opts.commercial_mode === "esco" ? "ESCO (" + Math.round(opts.esco_share * 100) + "%)" : "Portfel (" + opts.building_count + " bina)");

    $("simOutKwhBuilding").textContent = formatKwh(kwh1, 0);
    $("simOutAznBuilding").textContent = "Maliyyə dəyəri: " + formatAzn(azn1, 2) + " / bina";

    $("simOutGrossAzn").textContent = formatAzn(res.gross_azn, 0);
    $("simOutTotalKwhPortfolio").textContent =
      opts.building_count + " bina üzrə cəmi " + fmtInt.format(totalKwhPortfolio) + " kVt·saat";

    $("simOutFirstYearNet").textContent = formatAzn(res.first_year_net_azn, 0);
    $("simOutFirstYearNet").style.color = res.first_year_net_azn >= 0 ? cv("--ink-primary") : cv("--signal-danger");
    $("simOutIntegrationNote").textContent =
      "Xidmət haqqı (" + formatAzn(res.fee_azn, 0) + ") və inteqrasiya (" + formatAzn(res.integration_azn, 0) + ") çıxıldıqdan sonra";

    $("simOutRecurringNet").textContent = formatAzn(res.recurring_net_azn, 0);
    $("simOutRecurringNet").style.color = res.recurring_net_azn >= 0 ? cv("--signal-verified") : cv("--signal-danger");

    if (res.integration_azn > 0 && res.recurring_net_azn > 0) {
      const months = (res.integration_azn / res.recurring_net_azn) * 12;
      $("simOutPaybackNote").textContent = "İnteqrasiya xərcinin geri dönüşü: ~" + fmtNum.format(months) + " ay";
    } else if (res.recurring_net_azn <= 0) {
      $("simOutPaybackNote").textContent = "Xəbərdarlıq: sabit lisenziya qənaəti üstələyir (bina sayını artırın və ya ESCO seçin)";
    } else {
      $("simOutPaybackNote").textContent = "İlkin inteqrasiya xərci yoxdur — 1-ci aydan müsbət xalis axın";
    }

    $("simOutServiceFee").textContent = formatAzn(res.fee_azn, 0) + " / il";
    $("simOutIntegrationTotal").textContent = formatAzn(res.integration_azn, 0);

    const targetMetric = opts.commercial_mode === "esco" ? res.fee_azn : res.recurring_net_azn;
    if (targetMetric >= 100000) {
      $("simOutThresholdStatus").textContent = "Keçildi (" + formatAzn(targetMetric, 0) + ")";
      $("simOutThresholdStatus").style.color = cv("--signal-verified");
    } else {
      const perBldUnit = opts.commercial_mode === "esco" ? azn1 * opts.esco_share : azn1;
      const needed = opts.commercial_mode === "esco"
        ? Math.ceil(100000 / Math.max(1, perBldUnit))
        : Math.ceil((100000 + opts.annual_license_azn) / Math.max(1, azn1));
      $("simOutThresholdStatus").textContent = "Min. " + needed + " oxşar bina lazımdır";
      $("simOutThresholdStatus").style.color = cv("--ink-secondary");
    }

    const grossPos = Math.max(1, Number(res.gross_azn || 0));
    const totalDeduction = Math.min(grossPos, Math.max(0, Number(res.fee_azn || 0)));
    const clientSharePct = Math.max(0, Math.min(100, ((grossPos - totalDeduction) / grossPos) * 100));
    const feeSharePct = 100 - clientSharePct;

    $("splitClientFill").style.width = clientSharePct.toFixed(1) + "%";
    $("splitFeeFill").style.width = feeSharePct.toFixed(1) + "%";
    $("splitClientLabel").textContent = "Sifarişçi xalis payı (2+ il): " + fmtNum.format(clientSharePct) + "%";
    $("splitFeeLabel").textContent = "Energy360 xidmət payı: " + fmtNum.format(feeSharePct) + "%";
  }

  function setCommercialMode(mode) {
    state.commercialMode = mode;
    $("modePortfolioBtn").classList.toggle("active", mode === "portfolio");
    $("modeEscoBtn").classList.toggle("active", mode === "esco");
    $("simLicenseWrap").classList.toggle("hidden", mode === "esco");
    $("simEscoShareWrap").classList.toggle("hidden", mode !== "esco");
    triggerSimulation();
  }

  function applySimPreset(key) {
    const p = SIM_PRESETS[key];
    if (!p) return;
    $("simDelayInput").value = p.delay_hours;
    $("simCaptureInput").value = p.capture_pct;
    $("simChronicInput").value = p.chronic_pct;
    $("simReboundInput").value = p.rebound_pct;
    $("simBuildingCount").value = p.building_count;
    $("simLicenseInput").value = p.annual_license_azn;
    $("simIntegrationInput").value = p.integration_cost_per_building_azn;
    $("simEscoShareInput").value = p.esco_pct;

    document.querySelectorAll(".sim-preset").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.preset === key);
    });
    setCommercialMode(p.commercial_mode);
  }

  async function exportFindings(format) {
    const includeRejected = $("includeRejectedToggle").checked;

    if (state.mode === "live" && state.currentAnalysisId) {
      try {
        const url =
          "/api/analyses/" + encodeURIComponent(state.currentAnalysisId) +
          "/export?format=" + encodeURIComponent(format) +
          "&include_rejected=" + String(includeRejected);
        const res = await apiFetch(url);
        const blob = await res.blob();
        triggerBlobDownload(blob, "Energy360_" + state.currentBuildingId + "." + format);
        showBanner("ok", "İxrac tamamlandı", "Rəsmi 7 sütunlu " + format.toUpperCase() + " faylı endirildi.");
      } catch (err) {
        handleApiError(err, "Fayl ixracı zamanı xəta");
      }
      return;
    }

    // Demo mode offline export
    const rows = [];
    for (const ep of state.episodes) {
      const st = ep.decision && ep.decision.status;
      if (!includeRejected && st === "rejected") continue;
      rows.push([
        rows.length + 1,
        ep.start_date,
        ep.end_date,
        ep.part_of_day,
        Number(ep.excess_kwh).toFixed(2),
        ep.cause,
        ep.evidence
      ]);
    }

    if (format === "xlsx") {
      showBanner(
        "warn",
        "Müstəqil demo rejimində CSV aktivdir",
        "İkili .xlsx faylı FastAPI (exporter.py) üzərindən yaradılır. Excel-in birbaşa açdığı UTF-8 BOM CSV faylı endirilir."
      );
    }

    const csvLines = [OFFICIAL_COLUMNS, ...rows].map((r) =>
      r.map((cell) => '"' + String(cell).replace(/"/g, '""') + '"').join(",")
    );
    const bomCsv = "\uFEFF" + csvLines.join("\r\n") + "\r\n";
    const blob = new Blob([bomCsv], { type: "text/csv;charset=utf-8" });
    triggerBlobDownload(blob, "Energy360_" + state.currentBuildingId + ".csv");
  }

  function triggerBlobDownload(blob, filename) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1500);
  }

  async function handleCreateBuilding(ev) {
    ev.preventDefault();
    const payload = {
      name: $("newBldName").value.trim(),
      floors: parseInt($("newBldFloors").value, 10),
      rooms_per_floor: parseInt($("newBldRooms").value, 10),
      area: Number($("newBldArea").value),
      common_ratio: Number($("newBldCommon").value),
      tariff: Number($("newBldTariff").value),
      protected_rooms: parseInt($("newBldProtected").value, 10)
    };

    if (state.mode === "demo") {
      if (!["engineer", "analyst"].includes(state.currentRole)) {
        $("buildingDialog").close();
        showBanner("error", "403 — İcazə rədd edildi", "Yeni bina yalnız mühəndis və ya analitik tərəfindən yaradıla bilər.");
        return;
      }
      const newId = "b_demo_" + (state.knownBuildings.length + 1);
      const created = Object.assign({ building_id: newId }, payload);
      state.knownBuildings.push(created);
      state.allowedBuildingIds.push(newId);
      $("buildingDialog").close();
      renderBuildingSelect();
      loadDemoBuilding(newId);
      showBanner("ok", "Yeni bina əlavə olundu", created.name + " yaradıldı.");
      return;
    }

    try {
      const res = await apiFetch("/api/buildings", { method: "POST", body: payload });
      const created = await res.json();
      mergeKnownBuildings([created]);
      // Refresh /api/me so allowedBuildingIds includes newly created building
      const meRes = await apiFetch("/api/me");
      applyMeProfile(await meRes.json());
      $("buildingDialog").close();
      $("newBldName").value = "";
      renderBuildingSelect();
      await loadBuildingAnalyses(created.building_id);
      showBanner("ok", "Yeni bina yaradıldı", created.name + " bazaya əlavə olundu.");
    } catch (err) {
      $("buildingDialog").close();
      handleApiError(err, "Bina yaradılmadı");
    }
  }

  async function handleUploadWorkbook(ev) {
    ev.preventDefault();
    const fb = $("uploadFeedbackBox");
    fb.className = "callout hidden";

    const hourlyFile = $("uploadHourlyInput").files[0];
    const eqFile = $("uploadEquipmentInput").files[0];
    if (!hourlyFile) return;

    if (state.mode === "demo") {
      fb.className = "callout callout--warn";
      fb.textContent = "Müstəqil demo rejimində canlı Excel emalı üçün FastAPI serverini işə salın (python -m uvicorn backend.main:app --app-dir Energy360 --port 8765).";
      return;
    }

    const fd = new FormData();
    fd.append("building_id", state.currentBuildingId);
    fd.append("hourly", hourlyFile);
    if (eqFile) {
      fd.append("equipment", eqFile);
    }

    const submitBtn = $("uploadSubmitBtn");
    submitBtn.disabled = true;
    submitBtn.textContent = "Analiz edilir…";

    try {
      const res = await apiFetch("/api/analyses/upload", { method: "POST", body: fd });
      const meta = await res.json();
      $("uploadDialog").close();
      const msg = meta.reused
        ? "SHA-256 heşi üst-üstə düşdü (" + meta.sha256.slice(0, 12) + "…) — təkrar hesablama aparılmadan mövcud analiz yükləndi."
        : "Yeni analiz tamamlandı: " + meta.episode_count + " sətir, " + formatKwh(meta.excess_kwh, 2) + " artıq sərfiyyat.";
      showBanner("ok", meta.reused ? "Dublikat fayl tanındı" : "Excel analizi hazırdır", msg);
      await loadBuildingAnalyses(state.currentBuildingId);
    } catch (err) {
      const rowSuffix = err.rows && err.rows.length > 0
        ? " (Xətalı Excel sətirləri: " + err.rows.slice(0, 12).join(", ") + ")"
        : "";
      fb.className = "callout callout--error";
      fb.textContent = (err.message || "Fayl yoxlaması uğursuz oldu") + rowSuffix;
    } finally {
      submitBtn.disabled = false;
      submitBtn.textContent = "Yoxla və analiz et";
    }
  }

  function handleApiError(err, fallbackTitle) {
    const rowSuffix = err.rows && err.rows.length > 0
      ? " (Sətirlər: " + err.rows.slice(0, 10).join(", ") + ")"
      : "";
    if (err.status === 403) {
      showBanner("error", "403 — İcazə rədd edildi", "Cari istifadəçi (" + state.currentUserId + ") bu əməliyyat üçün səlahiyyətli deyil.");
    } else {
      showBanner("error", fallbackTitle + " (" + (err.status || "xəta") + ")", (err.message || err.code) + rowSuffix);
    }
  }

  let chatContext = null;
  let chatEpoch = 0;
  function clearChat() {
    chatEpoch++;
    chatContext = null;
    $("askLog").replaceChildren();
    $("askInput").value = "";
    $("askSend").disabled = false;
  }

  async function askEnergy(event) {
    event.preventDefault();
    const question = $("askInput").value.trim();
    if (question.length < 2 || $("askSend").disabled || state.mode !== "live") return;
    const epoch = chatEpoch, id = state.currentAnalysisId;
    const log = $("askLog");
    const add = (tag, text) => {
      const node = document.createElement(tag);
      node.textContent = text;
      log.append(node);
      return node;
    };
    add("strong",question);
    const answer = add("p","Lokal model sualı təhlil edir…");
    $("askInput").value = "";
    $("askSend").disabled = true;
    try {
      const res = await apiFetch("/api/analyses/"+encodeURIComponent(id)+"/ask",
        {method:"POST",body:{question,context:chatContext}});
      const data = await res.json();
      if (epoch !== chatEpoch || state.currentAnalysisId !== id) return;
      chatContext = data.context;
      answer.textContent = data.text;
      data.steps.forEach((s,i)=>add("div",(i+1)+". "+s));
      for (const num of data.episode_ids) {
        const button = add("button","Tapıntı #"+num);
        button.type="button";
        button.onclick = async () => {
          await selectEpisode(num,true);
          $("inspTitle").scrollIntoView({block:"center"});
        };
      }
      add("small",data.source==="rules" ? "Qayda rejimi · lokal model cavab vermədi" : "Sualın təhlili · "+data.source+"  /  Hesablama · Energy360");
    } catch (_) {
      answer.textContent = "Cavab alınmadı. Server bağlantısını yoxlayın.";
    } finally {
      if (epoch === chatEpoch) {
        $("askSend").disabled = false;
        log.scrollTop = log.scrollHeight;
      }
    }
  }

  function bindEvents() {
    $("askForm").addEventListener("submit",askEnergy);
    $("askClear").onclick = clearChat;
    $("askExamples").querySelectorAll("button").forEach(button => {
      button.onclick = () => {
        if ($("askSend").disabled) return;
        chatContext = null;
        $("askInput").value = button.textContent;
        $("askForm").requestSubmit();
      };
    });
    $("bannerCloseBtn").addEventListener("click", hideBanner);

    $("userSelect").addEventListener("change", async (e) => {
      state.currentUserId = e.target.value;
      hideBanner();
      if (state.mode === "live") {
        try {
          const meRes = await apiFetch("/api/me");
          applyMeProfile(await meRes.json());
          const bRes = await apiFetch("/api/buildings");
          mergeKnownBuildings((await bRes.json()).items || []);
          updateRoleHints();
          renderBuildingSelect();
          await loadBuildingAnalyses(state.currentBuildingId);
        } catch (err) {
          handleApiError(err, "Profil dəyişdirilmədi");
        }
      } else {
        const prof = state.profiles.find((p) => p.user_id === state.currentUserId);
        if (prof) {
          state.currentRole = prof.role;
          state.allowedBuildingIds = prof.building_ids || [];
        }
        updateRoleHints();
        renderBuildingSelect();
        loadDemoBuilding(state.currentBuildingId);
      }
    });

    $("buildingSelect").addEventListener("change", (e) => {
      hideBanner();
      loadBuildingAnalyses(e.target.value);
    });

    $("analysisSelect").addEventListener("change", (e) => {
      if (state.mode === "live") {
        loadLiveAnalysis(e.target.value);
      }
    });

    $("openBuildingModalBtn").addEventListener("click", () => {
      $("buildingDialog").showModal();
    });

    $("openUploadModalBtn").addEventListener("click", () => {
      $("uploadFeedbackBox").className = "callout hidden";
      $("uploadDialog").showModal();
    });

    $("emptyStateUploadBtn").addEventListener("click", () => {
      $("uploadFeedbackBox").className = "callout hidden";
      $("uploadDialog").showModal();
    });

    document.querySelectorAll(".modal-close").forEach((btn) => {
      btn.addEventListener("click", () => {
        const dlg = $(btn.dataset.close);
        if (dlg) dlg.close();
      });
    });

    $("buildingForm").addEventListener("submit", handleCreateBuilding);
    $("uploadForm").addEventListener("submit", handleUploadWorkbook);

    $("exportXlsxBtn").addEventListener("click", () => exportFindings("xlsx"));
    $("exportCsvBtn").addEventListener("click", () => exportFindings("csv"));

    $("focusEpisodeBtn").addEventListener("click", () => {
      state.focusEpisode = !state.focusEpisode;
      $("focusEpisodeBtn").classList.toggle("btn-primary", state.focusEpisode);
      $("focusEpisodeBtn").classList.toggle("btn-secondary", !state.focusEpisode);
      updateMonthTabActive();
      renderTelemetryChart();
    });

    // Canvas hover interaction
    const canvas = $("telemetryCanvas");
    const tooltip = $("chartTooltip");
    canvas.addEventListener("mousemove", (ev) => {
      const pts = state.chartViewPoints;
      if (!pts || pts.length === 0) return;
      const rect = canvas.getBoundingClientRect();
      const padL = 54, padR = 18;
      const plotW = Math.max(1, rect.width - padL - padR);
      const relX = Math.max(0, Math.min(plotW, ev.clientX - rect.left - padL));
      const idx = Math.round((relX / plotW) * (pts.length - 1));
      if (idx !== state.hoverIndex) {
        state.hoverIndex = idx;
        renderTelemetryChart();
      }
      const p = pts[idx];
      const diff = p.actual - p.baseline;
      const sign = diff >= 0 ? "+" : "";
      tooltip.innerHTML =
        "<div><strong>" + escapeHtml(p.timestamp.slice(0, 16).replace("T", " ")) + "</strong> · " + escapeHtml(p.regime) + "</div>" +
        "<div>Fakt: <strong>" + fmtNum.format(p.actual) + "</strong> · Baza: <strong>" + fmtNum.format(p.baseline) + " kVt·s</strong></div>" +
        "<div>Fərq: <strong>" + sign + fmtNum.format(diff) + " kVt·s</strong></div>" +
        "<div>Hava: " + fmtNum.format(p.temperature) + " °C · Doluluq: " + fmtInt.format(p.occupancy) + " nəfər</div>";
      tooltip.classList.remove("hidden");

      const tipLeft = Math.min(rect.width - 225, Math.max(10, ev.clientX - rect.left + 14));
      tooltip.style.left = tipLeft + "px";
      tooltip.style.top = "14px";
    });

    canvas.addEventListener("mouseleave", () => {
      state.hoverIndex = -1;
      tooltip.classList.add("hidden");
      renderTelemetryChart();
    });

    window.addEventListener("resize", () => {
      renderTelemetryChart();
      const ep = state.episodeDetailsCache[state.selectedEpId];
      if (ep) drawPeerStrip(ep.reference_hour, ep.peer_hours || []);
    });

    // Status filter pills
    $("statusFilterGroup").querySelectorAll(".pill").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.statusFilter = btn.dataset.filter;
        $("statusFilterGroup").querySelectorAll(".pill").forEach((b) => b.classList.toggle("active", b === btn));
        renderEpisodesTable();
      });
    });

    // Reason quick presets
    $("reasonPresets").querySelectorAll(".chip-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        $("decisionReasonInput").value = btn.dataset.reason;
      });
    });

    $("decisionSubmitBtn").addEventListener("click", submitDecision);

    // Simulator bindings
    $("modePortfolioBtn").addEventListener("click", () => setCommercialMode("portfolio"));
    $("modeEscoBtn").addEventListener("click", () => setCommercialMode("esco"));

    document.querySelectorAll(".sim-preset").forEach((btn) => {
      btn.addEventListener("click", () => applySimPreset(btn.dataset.preset));
    });

    const simInputIds = [
      "simDelayInput",
      "simCaptureInput",
      "simChronicInput",
      "simReboundInput",
      "simBuildingCount",
      "simTariffInput",
      "simLicenseInput",
      "simEscoShareInput",
      "simIntegrationInput"
    ];
    for (const id of simInputIds) {
      $(id).addEventListener("input", () => {
        document.querySelectorAll(".sim-preset").forEach((b) => b.classList.remove("active"));
        triggerSimulation();
      });
    }
  }

  function escapeHtml(str) {
    return String(str == null ? "" : str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  document.addEventListener("DOMContentLoaded", initApp);
})();
