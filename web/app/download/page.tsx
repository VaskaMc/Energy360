"use client";

import { AppCards, useApps } from "@/components/Downloads";
import { PageHeader, Skeleton } from "@/components/ui";

const SITE = ["Komanda eyni analizdə birlikdə işləyir: rollar, qərarlar, Yoxlama", "Canlı izləmə və Telegram xəbərdarlıqları", "İnternet lazımdır"];
const APP = ["İnternetsiz işləyir", "Fayllar və analizlər yalnız bu kompüterdə qalır", "Bir kompüter: Telegram və ortaq iş yoxdur"];

export default function DownloadPage() {
  const apps = useApps();
  return (
    <div>
      <PageHeader
        title="Proqramı yükləyin"
        sub={
          <>
            Energy360 kompüterdə internetsiz də işləyir: eyni mühərrik, eyni hesabatlar.
            {apps?.list.version && <> Versiya {apps.list.version}.</>}
          </>
        }
      />
      {apps === undefined ? (
        <Skeleton className="h-[280px] w-full" />
      ) : apps ? (
        <AppCards apps={apps} />
      ) : (
        <p className="max-w-[820px] border-y border-line py-10 text-[17px] font-light text-ink-2">
          Bu, artıq Energy360 proqramıdır. Başqa kompüter və ya telefon üçün faylları saytdan yükləyin:{" "}
          <span className="text-ink">energy360.artoghrul.com/download</span>
        </p>
      )}

      <section className="mt-20" aria-labelledby="which-title">
        <h2 id="which-title" className="text-[28px] font-light sm:text-[30px]">
          Sayt, yoxsa proqram?
        </h2>
        <div className="mt-6 grid gap-x-16 md:grid-cols-2">
          {[
            { title: "Sayt", items: SITE },
            { title: "Kompüter proqramı", items: APP },
          ].map((c) => (
            <div key={c.title} className="border-t border-line pt-5">
              <p className="text-[19px] text-ink">{c.title}</p>
              <ul className="mt-3 space-y-2">
                {c.items.map((x) => (
                  <li key={x} className="text-[15.5px] leading-relaxed text-ink-2">
                    {x}
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
