"use client";

import dynamic from "next/dynamic";
import { useMemo, useState } from "react";
import { num } from "@/lib/format";
import { useApp } from "@/lib/store";
import { Empty, Skeleton } from "@/components/ui";
import { buildScene, startHour } from "@/components/building/data";
import { TimeBar } from "@/components/building/TimeBar";

// WebGL loads only in the browser. The other studies (year tower, signature, systems, energy flow) stay in
// components/building/ but are not shown: the building scene carries the page on its own.
const Day = dynamic(() => import("@/components/building/Day"), { ssr: false, loading: () => <Skeleton className="h-full w-full" /> });

const DAY_NOTE =
  "Binanın görünüşü məlum deyil: bu, simvoldur; mərtəbə və hər mərtəbədəki otaq sayı bina qeydindəndir (hər pəncərə bir otaq). Hərəkət edən hər şey həmin saatın məlumatıdır: günəş həmin gün və saatda Bakının səmasında olduğu yerdədir (qışda alçaq və qısa, yayda hündür və uzun), işıq və kölgə ona uyğundur; yanan otaqlar sayğacdır (hamısı yanırsa, ilin pik saatı); mərcan otaqlar tapıntının artıq sərfidir; qapıdan girib-çıxan insanlar binadakı insan sayının dəyişməsidir; damdakı soyutma qurğularının pərləri sayğacla fırlanır; ağaclar aya, çəmənlikdəki şaxta temperatura uyğundur. Oynat düyməsi ilə günlər axır.";

export default function BuildingPage() {
  const { summary, episodes, loading } = useApp();
  const scene = useMemo(() => (summary ? buildScene(summary, episodes) : null), [summary, episodes]);
  const [picked, setT] = useState<number | null>(null);

  if (loading && !summary) return <Skeleton className="h-[640px] w-full" />;
  if (!summary || !scene) return <Empty title="Bina üçün təhlil lazımdır" body="Əvvəlcə sayğac faylını yükləyin və ya demo məlumatını açın." />;

  const t = Math.min(picked ?? startHour(scene), scene.series.length - 1);
  const b = summary.building;
  return (
    <div>
      <div className="mb-5">
        <h1 className="display text-[34px] text-ink sm:text-[40px]">{b.name}</h1>
        <p className="mt-1 text-[14.5px] text-ink-3">
          {num(b.area)} m² · {b.floors} mərtəbə · hər mərtəbədə {b.rooms_per_floor} otaq · ilin hər saatı
        </p>
      </div>
      {/* the viewer: picture and player fit one screen */}
      <div className="h-[420px] sm:h-[480px] md:h-[clamp(360px,calc(100svh-330px),640px)]">
        <Day scene={scene} t={t} floors={b.floors} rooms={b.rooms_per_floor} />
      </div>
      <TimeBar scene={scene} t={t} setT={setT} />
      <p className="mt-6 max-w-[900px] border-t border-line pt-4 text-[13px] leading-relaxed text-ink-4">{DAY_NOTE}</p>
    </div>
  );
}
