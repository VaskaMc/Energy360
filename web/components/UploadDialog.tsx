"use client";

import { useState } from "react";
import { useApp } from "@/lib/store";
import { Button, Dialog, Label, Notice, cx } from "./ui";

function FilePick({
  id,
  label,
  hint,
  file,
  onFile,
  required,
}: {
  id: string;
  label: string;
  hint: string;
  file: File | null;
  onFile: (f: File | null) => void;
  required?: boolean;
}) {
  const [over, setOver] = useState(false);
  return (
    <div>
      <Label htmlFor={id}>
        {label} {!required && <span className="font-normal text-ink-4">(istəyə bağlı)</span>}
      </Label>
      <label
        htmlFor={id}
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setOver(false);
          onFile(e.dataTransfer.files?.[0] ?? null);
        }}
        className={cx(
          "flex cursor-pointer items-center gap-3 rounded-[var(--radius-control)] border border-dashed px-4 py-3.5 transition-colors",
          over ? "border-accent bg-accent-weak" : "border-line-strong hover:bg-sunken",
        )}
      >
        <svg width="20" height="20" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.6" className="shrink-0 text-ink-3" aria-hidden>
          <path d="M5 2.5h6.5L15.5 6.5V17a.5.5 0 01-.5.5H5a.5.5 0 01-.5-.5V3a.5.5 0 01.5-.5z" />
          <path d="M11.5 2.5v4h4" />
        </svg>
        <span className="min-w-0">
          <span className="block truncate text-[14px] font-medium text-ink">{file ? file.name : "Faylı seçin və ya bura atın"}</span>
          <span className="block text-[12.5px] text-ink-3">{file ? `${Math.round(file.size / 1024)} KB` : hint}</span>
        </span>
      </label>
      <input id={id} type="file" accept=".xlsx" className="sr-only" onChange={(e) => onFile(e.target.files?.[0] ?? null)} />
    </div>
  );
}

export function UploadDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { buildings, buildingId, upload, createBuilding } = useApp();
  const [hourly, setHourly] = useState<File | null>(null);
  const [equipment, setEquipment] = useState<File | null>(null);
  const [target, setTarget] = useState<string>("current");
  const [newName, setNewName] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const submit = async () => {
    if (!hourly) return;
    setBusy(true);
    setErr(null);
    try {
      let bid = target === "current" ? buildingId : target;
      if (target === "new") bid = await createBuilding({ name: newName.trim() || "Yeni bina" });
      if (!bid) throw new Error("Bina seçilməyib");
      await upload(bid, hourly, equipment);
      setHourly(null);
      setEquipment(null);
      onClose();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open={open} onClose={onClose} title="Sayğac faylını yüklə">
      <div className="space-y-4">
        <FilePick
          id="up-hourly"
          label="Saatlıq sayğac faylı"
          hint="Excel (.xlsx): tarix, saat, kVt·saat, temperatur, doluluq"
          file={hourly}
          onFile={setHourly}
          required
        />
        <FilePick
          id="up-equipment"
          label="Avadanlıq üzrə illik sərfiyyat"
          hint="Səbəbi avadanlığa bağlamaq və simulyator üçün"
          file={equipment}
          onFile={setEquipment}
        />
        <div>
          <Label htmlFor="up-building">Bina</Label>
          <select id="up-building" className="select w-full" value={target} onChange={(e) => setTarget(e.target.value)}>
            <option value="current">{buildings.find((b) => b.building_id === buildingId)?.name ?? "Cari bina"}</option>
            {buildings
              .filter((b) => b.building_id !== buildingId)
              .map((b) => (
                <option key={b.building_id} value={b.building_id}>
                  {b.name}
                </option>
              ))}
            <option value="new">+ Yeni bina</option>
          </select>
          {target === "new" && (
            <input className="field mt-2" placeholder="Binanın adı" value={newName} onChange={(e) => setNewName(e.target.value)} />
          )}
        </div>
        {err && <Notice tone="error">{err}</Notice>}
        <p className="text-[13px] text-ink-3">
          Təhlil təxminən 10 saniyə çəkir. Fayl strukturu fərqli olsa da (başlıq sətri yerini dəyişib, saatlar çatışmır) oxunur və düzəlişlər göstərilir.
        </p>
        <div className="flex justify-end gap-2 pt-1">
          <Button variant="ghost" onClick={onClose} disabled={busy}>
            Ləğv et
          </Button>
          <Button variant="primary" onClick={submit} disabled={!hourly || busy}>
            {busy ? "Təhlil edilir…" : "Təhlil et"}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}
