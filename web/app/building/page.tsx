"use client";

import dynamic from "next/dynamic";
import { useMemo, useState } from "react";
import { num } from "@/lib/format";
import { useApp } from "@/lib/store";
import { Empty, Segmented, Skeleton } from "@/components/ui";
import { buildScene, startHour } from "@/components/building/data";
import { TimeBar } from "@/components/building/TimeBar";
import { SYSTEMS_NOTE, Systems } from "@/components/building/Systems";
import { FLOW_NOTE, Flow } from "@/components/building/Flow";
import { SIGNATURE_NOTE, Signature } from "@/components/building/Signature";

// WebGL views load only in the browser, and only when opened
const Day = dynamic(() => import("@/components/building/Day"), { ssr: false, loading: () => <Skeleton className="h-full w-full" /> });
const Tower = dynamic(() => import("@/components/building/Tower"), { ssr: false, loading: () => <Skeleton className="h-full w-full" /> });

const DAY_NOTE =
  "Binanın görünüşü məlum deyil: bu, simvoldur; mərtəbə və hər mərtəbədəki otaq sayı bina qeydindəndir (hər pəncərə bir otaq). Hərəkət edən hər şey həmin saatın məlumatıdır: günəş həmin gün və saatda Bakının səmasında olduğu yerdədir (qışda alçaq və qısa, yayda hündür və uzun), işıq və kölgə ona uyğundur; yanan otaqlar sayğacdır (hamısı yanırsa, ilin pik saatı); mərcan otaqlar tapıntının artıq sərfidir; qapıdan girib-çıxan insanlar binadakı insan sayının dəyişməsidir; damdakı soyutma qurğularının pərləri sayğacla fırlanır; ağaclar aya, çəmənlikdəki şaxta temperatura uyğundur. Oynat düyməsi ilə günlər axır.";
const TOWER_NOTE =
  "Qüllənin 24 mərtəbəsi sutkanın saatlarıdır (00:00 aşağıda), dörd üzündəki 52 sütun ilin həftələridir, hər üz bir fəsil. Hər pəncərə həmin həftənin həmin saatının real orta sərfidir: daha parlaq = daha çox kVt·saat; mərcan = tapıntının saatlarında gözləniləndən artıq sərf. Çəkərək fırladın, pəncərəyə basın: vaxt ora keçir.";

type View = "token" | "tower" | "surface" | "systems" | "flow";
const VIEWS: { value: View; label: string; note: string }[] = [
  { value: "token", label: "Bina", note: DAY_NOTE },
  { value: "tower", label: "İlin binası", note: TOWER_NOTE },
  { value: "surface", label: "Kölgə bina", note: SIGNATURE_NOTE },
  { value: "systems", label: "Sistemlər", note: SYSTEMS_NOTE },
  { value: "flow", label: "Enerji axını", note: FLOW_NOTE },
];

export default function BuildingPage() {
  const { summary, episodes, loading } = useApp();
  const scene = useMemo(() => (summary ? buildScene(summary, episodes) : null), [summary, episodes]);
  const [view, setView] = useState<View>("token");
  const [picked, setT] = useState<number | null>(null);

  if (loading && !summary) return <Skeleton className="h-[640px] w-full" />;
  if (!summary || !scene) return <Empty title="Bina üçün təhlil lazımdır" body="Əvvəlcə sayğac faylını yükləyin və ya demo məlumatını açın." />;

  const t = Math.min(picked ?? startHour(scene), scene.series.length - 1);
  const b = summary.building;
  return (
    <div>
      <div className="mb-5 flex flex-wrap items-end justify-between gap-x-10 gap-y-4">
        <div>
          <h1 className="display text-[34px] text-ink sm:text-[40px]">{b.name}</h1>
          <p className="mt-1 text-[14.5px] text-ink-3">
            {num(b.area)} m² · {b.floors} mərtəbə · ilin hər saatı
          </p>
        </div>
        <Segmented value={view} onChange={setView} options={VIEWS} />
      </div>
      {/* the viewer: picture and player fit one screen */}
      <div className={view === "tower" || view === "token" ? "h-[460px] md:h-[clamp(360px,calc(100svh-330px),640px)]" : "md:h-[clamp(360px,calc(100svh-330px),640px)]"}>
        {view === "token" && <Day scene={scene} t={t} floors={b.floors} rooms={b.rooms_per_floor} />}
        {view === "tower" && <Tower scene={scene} t={t} setT={setT} />}
        {view === "surface" && <Signature scene={scene} t={t} setT={setT} />}
        {view === "systems" && <Systems scene={scene} t={t} />}
        {view === "flow" && <Flow scene={scene} t={t} />}
      </div>
      <TimeBar scene={scene} t={t} setT={setT} />
      <p className="mt-6 max-w-[900px] border-t border-line pt-4 text-[13px] leading-relaxed text-ink-4">{VIEWS.find((v) => v.value === view)!.note}</p>
    </div>
  );
}
