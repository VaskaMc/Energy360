"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { del, get, post, setApiUser } from "./api";
import type { AnalysisMeta, Building, Episode, Me, Summary } from "./types";

interface AppState {
  me: Me | null;
  buildings: Building[];
  buildingId: string | null;
  analyses: AnalysisMeta[];
  analysisId: string | null;
  summary: Summary | null;
  episodes: Episode[];
  loading: boolean;
  error: string | null;
  uploadOpen: boolean;
  setUploadOpen: (v: boolean) => void;
  /** "sample": the dialog starts the bundled organizers' file as soon as it opens */
  uploadIntent: "file" | "sample";
  openUpload: (intent?: "file" | "sample") => void;
  setUser: (id: string) => void;
  setBuilding: (id: string) => void;
  setAnalysis: (id: string) => void;
  reloadEpisodes: () => Promise<void>;
  reloadAll: (analysisId?: string) => Promise<void>;
  removeAnalysis: (analysisId: string) => Promise<void>;
  createBuilding: (b: Partial<Building> & { name: string }) => Promise<string>;
  upload: (buildingId: string, hourly: File, equipment: File | null, progressId?: string) => Promise<string>;
  runSample: (buildingId: string, progressId?: string) => Promise<string>;
}

const Ctx = createContext<AppState | null>(null);

const LS = {
  user: "e360.user",
  building: "e360.building",
  analysis: "e360.analysis",
  /** set when this browser ran the demo: only then is the demo analysis listed for it */
  demo: "e360.demo",
};

/** The demo is per visitor (see backend listing). Read at call time: the flag changes when the demo runs. */
export const demoQuery = () => (typeof window !== "undefined" && localStorage.getItem(LS.demo) ? "&demo=1" : "");

export function AppProvider({ children }: { children: React.ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [buildings, setBuildings] = useState<Building[]>([]);
  const [buildingId, setBuildingId] = useState<string | null>(null);
  const [analyses, setAnalyses] = useState<AnalysisMeta[]>([]);
  const [analysisId, setAnalysisId] = useState<string | null>(null);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [episodes, setEpisodes] = useState<Episode[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [uploadIntent, setUploadIntent] = useState<"file" | "sample">("file");
  const [userId, setUserId] = useState<string | null>(null);

  // 1. who am I
  useEffect(() => {
    const id = localStorage.getItem(LS.user) ?? "u_engineer";
    setApiUser(id);
    setUserId(id);
  }, []);

  useEffect(() => {
    if (!userId) return;
    let alive = true;
    (async () => {
      try {
        setLoading(true);
        const m = await get<Me>("/api/me");
        const b = await get<{ items: Building[] }>("/api/buildings");
        if (!alive) return;
        setMe(m);
        setBuildings(b.items);
        const saved = localStorage.getItem(LS.building);
        const pick = b.items.find((x) => x.building_id === saved)?.building_id ?? b.items[0]?.building_id ?? null;
        setBuildingId(pick);
        setError(null);
      } catch (e) {
        if (alive) setError(e instanceof Error ? e.message : String(e));
      } finally {
        if (alive) setLoading(false);
      }
    })();
    return () => {
      alive = false;
    };
  }, [userId]);

  // 2. analyses of the building
  useEffect(() => {
    if (!buildingId) return;
    let alive = true;
    (async () => {
      try {
        const r = await get<{ items: AnalysisMeta[] }>(`/api/analyses?building_id=${buildingId}${demoQuery()}`);
        if (!alive) return;
        const items = [...r.items].sort((a, b) => b.created_at.localeCompare(a.created_at));
        setAnalyses(items);
        const saved = localStorage.getItem(LS.analysis);
        const pick = items.find((x) => x.analysis_id === saved)?.analysis_id ?? items[0]?.analysis_id ?? null;
        setAnalysisId(pick);
        if (!pick) {
          setSummary(null);
          setEpisodes([]);
          setLoading(false);
        }
      } catch (e) {
        if (alive) setError(e instanceof Error ? e.message : String(e));
      }
    })();
    return () => {
      alive = false;
    };
  }, [buildingId]);

  const loadAnalysis = useCallback(async (id: string) => {
    setLoading(true);
    try {
      const [s, e] = await Promise.all([
        get<Summary>(`/api/analyses/${id}/summary`),
        get<{ items: Episode[] }>(`/api/analyses/${id}/episodes`),
      ]);
      setSummary(s);
      setEpisodes(e.items);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, []);

  // 3. the analysis itself
  useEffect(() => {
    if (analysisId) loadAnalysis(analysisId);
  }, [analysisId, loadAnalysis]);

  const reloadEpisodes = useCallback(async () => {
    if (!analysisId) return;
    const e = await get<{ items: Episode[] }>(`/api/analyses/${analysisId}/episodes`);
    setEpisodes(e.items);
  }, [analysisId]);

  const reloadAll = useCallback(
    async (id?: string) => {
      if (!buildingId) return;
      const r = await get<{ items: AnalysisMeta[] }>(`/api/analyses?building_id=${buildingId}${demoQuery()}`);
      const items = [...r.items].sort((a, b) => b.created_at.localeCompare(a.created_at));
      setAnalyses(items);
      const next = id ?? analysisId;
      if (next) {
        localStorage.setItem(LS.analysis, next);
        if (next === analysisId) await loadAnalysis(next);
        else setAnalysisId(next);
      }
    },
    [buildingId, analysisId, loadAnalysis],
  );

  /** Delete an analysis on the server; show the next one, or the empty page when none is left. */
  const removeAnalysis = useCallback(
    async (id: string) => {
      // the demo is per visitor: "deleting" it only hides it here; another visitor may be looking at it
      if (analyses.find((a) => a.analysis_id === id)?.sample) localStorage.removeItem(LS.demo);
      else await del(`/api/analyses/${id}`);
      if (!buildingId) return;
      const r = await get<{ items: AnalysisMeta[] }>(`/api/analyses?building_id=${buildingId}${demoQuery()}`);
      const items = [...r.items].sort((a, b) => b.created_at.localeCompare(a.created_at));
      setAnalyses(items);
      const next = items[0]?.analysis_id ?? null;
      if (next) localStorage.setItem(LS.analysis, next);
      else {
        localStorage.removeItem(LS.analysis);
        setSummary(null);
        setEpisodes([]);
      }
      setAnalysisId(next);
    },
    [buildingId, analyses],
  );

  /** After an upload or sample run: select that building and analysis and load it. */
  const adopt = useCallback(
    async (bid: string, r: AnalysisMeta) => {
      // the server may have named the building from the workbook ("Obyektin adı")
      get<{ items: Building[] }>("/api/buildings")
        .then((list) => setBuildings(list.items))
        .catch(() => {});
      localStorage.setItem(LS.building, bid);
      localStorage.setItem(LS.analysis, r.analysis_id);
      if (bid !== buildingId) setBuildingId(bid);
      else {
        const list = await get<{ items: AnalysisMeta[] }>(`/api/analyses?building_id=${bid}${demoQuery()}`);
        setAnalyses([...list.items].sort((a, b) => b.created_at.localeCompare(a.created_at)));
        if (r.analysis_id === analysisId) await loadAnalysis(r.analysis_id);
        else setAnalysisId(r.analysis_id);
      }
      return r.analysis_id;
    },
    [buildingId, analysisId, loadAnalysis],
  );

  const value = useMemo<AppState>(
    () => ({
      me,
      buildings,
      buildingId,
      analyses,
      analysisId,
      summary,
      episodes,
      loading,
      error,
      uploadOpen,
      setUploadOpen: (v) => {
        setUploadOpen(v);
        if (!v) setUploadIntent("file");
      },
      uploadIntent,
      openUpload: (intent = "file") => {
        setUploadIntent(intent);
        setUploadOpen(true);
      },
      setUser: (id) => {
        localStorage.setItem(LS.user, id);
        setApiUser(id);
        setUserId(id);
      },
      setBuilding: (id) => {
        localStorage.setItem(LS.building, id);
        setBuildingId(id);
      },
      setAnalysis: (id) => {
        localStorage.setItem(LS.analysis, id);
        setAnalysisId(id);
      },
      reloadEpisodes,
      reloadAll,
      removeAnalysis,
      createBuilding: async (b) => {
        const r = await post<Building>("/api/buildings", b);
        const list = await get<{ items: Building[] }>("/api/buildings");
        setBuildings(list.items);
        return r.building_id;
      },
      upload: async (bid, hourly, equipment, progressId) => {
        const fd = new FormData();
        fd.append("building_id", bid);
        fd.append("hourly", hourly);
        if (equipment) fd.append("equipment", equipment);
        if (progressId) fd.append("progress_id", progressId);
        return adopt(bid, await post<AnalysisMeta>("/api/analyses/upload", fd));
      },
      runSample: async (bid, progressId) => {
        const r = await post<AnalysisMeta>("/api/analyses/sample", { building_id: bid, progress_id: progressId });
        localStorage.setItem(LS.demo, "1");
        return adopt(bid, r);
      },
    }),
    [me, buildings, buildingId, analyses, analysisId, summary, episodes, loading, error, uploadOpen, uploadIntent, reloadEpisodes, reloadAll, removeAnalysis, adopt],
  );

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useApp() {
  const v = useContext(Ctx);
  if (!v) throw new Error("useApp outside AppProvider");
  return v;
}

export const ROLE_LABEL: Record<string, string> = {
  engineer: "Baş mühəndis",
  operator: "BMS operatoru",
  analyst: "Analitik",
  executive: "Rəhbərlik",
};

export const ROLE_HINT: Record<string, string> = {
  engineer: "Tapıntıları təsdiq və rədd edir, müdaxilə qeyd edir",
  operator: "Yalnız birinci bina; yoxlama tələb edə bilər",
  analyst: "Fayl yükləyir, modelləri müqayisə edir",
  executive: "Yalnız baxış",
};
