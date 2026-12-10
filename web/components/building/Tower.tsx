"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { buildFacade } from "@/components/Facade";
import { type Scene, onThemeChange, themeColors } from "./data";

/** "İlin binası": the year as a tower. 24 floors = the hours of the day (00 at the bottom), 52 window columns around
 *  the four sides = the weeks (each side a season). Every window is that week-and-hour's real average: brighter =
 *  more kWh, mercan = hours inside a finding above the expected load. Same numbers as the facade, folded into 3D. */

const COLS = 13; // weeks per side
const PITCH = 1; // window column spacing
const FLOOR = 0.75;
const HALF = (COLS * PITCH) / 2;
const SEASONS = ["Qış · yanvar–mart", "Yaz · aprel–iyun", "Yay · iyul–sentyabr", "Payız · oktyabr–dekabr"];

/** Position and facing of week w's window column (side = floor(w / 13)), going round the tower. */
function place(w: number) {
  const side = Math.floor(w / COLS);
  const k = w % COLS;
  const along = -HALF + PITCH / 2 + k * PITCH;
  const out = HALF + 0.02;
  switch (side) {
    case 0:
      return { x: along, z: out, ry: 0 };
    case 1:
      return { x: out, z: -along, ry: Math.PI / 2 };
    case 2:
      return { x: -along, z: -out, ry: Math.PI };
    default:
      return { x: -out, z: along, ry: -Math.PI / 2 };
  }
}

function label(text: string, color: string, px = 44) {
  const c = document.createElement("canvas");
  const ctx = c.getContext("2d")!;
  const font = `400 ${px}px Lexend, system-ui, sans-serif`;
  ctx.font = font;
  c.width = Math.ceil(ctx.measureText(text).width) + 16;
  c.height = px + 20;
  ctx.font = font;
  ctx.fillStyle = color;
  ctx.textBaseline = "middle";
  ctx.fillText(text, 8, c.height / 2);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, transparent: true, depthWrite: false }));
  s.scale.set(c.width / 90, c.height / 90, 1);
  return s;
}

export default function Tower({ scene, t, setT }: { scene: Scene; t: number; setT: (i: number) => void }) {
  const host = useRef<HTMLDivElement>(null);
  const api = useRef<{ mark: (t: number, follow: boolean) => void } | null>(null);
  const [follow, setFollow] = useState(true);
  const followRef = useRef(true);
  const setTRef = useRef(setT);
  useEffect(() => {
    setTRef.current = setT;
  }, [setT]);
  const facade = useMemo(() => buildFacade(scene.series, scene.episodes), [scene]);
  const [theme, setTheme] = useState(0);
  useEffect(() => onThemeChange(() => setTheme((x) => x + 1)), []);

  useEffect(() => {
    const el = host.current!;
    const col = themeColors();
    const W = el.clientWidth;
    const H = el.clientHeight;
    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setPixelRatio(Math.min(2, window.devicePixelRatio));
    renderer.setSize(W, H);
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    el.appendChild(renderer.domElement);
    const sc = new THREE.Scene();
    const cam = new THREE.PerspectiveCamera(32, W / H, 0.1, 400);
    cam.position.set(19, 15, 44);
    const controls = new OrbitControls(cam, renderer.domElement);
    controls.target.set(0, 8.6, 0);
    controls.enableDamping = true;
    controls.enablePan = false;
    controls.minDistance = 22;
    controls.maxDistance = 70;
    controls.maxPolarAngle = Math.PI * 0.55;
    controls.addEventListener("start", () => {
      followRef.current = false;
      setFollow(false);
    });

    // core and roof
    const glass = new THREE.Color(col.light ? "#a9b9bc" : "#0f222b");
    const coreMat = new THREE.MeshBasicMaterial({ color: new THREE.Color(col.light ? "#d4dfe0" : "#0a171d") });
    const core = new THREE.Mesh(new THREE.BoxGeometry(COLS * PITCH, 24 * FLOOR + 0.6, COLS * PITCH), coreMat);
    core.position.y = (24 * FLOOR + 0.6) / 2;
    sc.add(core);
    const edges = new THREE.LineSegments(new THREE.EdgesGeometry(core.geometry), new THREE.LineBasicMaterial({ color: new THREE.Color(col.ink), transparent: true, opacity: 0.18 }));
    edges.position.copy(core.position);
    sc.add(edges);
    const grid = new THREE.GridHelper(60, 30, new THREE.Color(col.ink), new THREE.Color(col.ink));
    (grid.material as THREE.Material).transparent = true;
    (grid.material as THREE.Material).opacity = 0.06;
    sc.add(grid);

    // windows
    const geo = new THREE.PlaneGeometry(PITCH * 0.72, FLOOR * 0.62);
    const mat = new THREE.MeshBasicMaterial({ color: 0xffffff });
    const mesh = new THREE.InstancedMesh(geo, mat, facade.cells.length);
    const lit = new THREE.Color(col.light ? "#e7b54a" : "#efe3bf");
    const hot = new THREE.Color(col.mercan);
    const m = new THREE.Matrix4();
    const q = new THREE.Quaternion();
    const c = new THREE.Color();
    facade.cells.forEach((cell, i) => {
      const p = place(cell.w);
      q.setFromEuler(new THREE.Euler(0, p.ry, 0));
      m.compose(new THREE.Vector3(p.x, 0.5 + cell.h * FLOOR, p.z), q, new THREE.Vector3(1, 1, 1));
      mesh.setMatrixAt(i, m);
      const f = Math.pow(Math.min(1, cell.actual / facade.max), 0.85);
      c.copy(glass).lerp(lit, f * 0.95);
      if (cell.ep !== null && cell.waste > 0.03) c.lerp(hot, Math.min(1, 0.45 + cell.waste * 3));
      mesh.setColorAt(i, c);
    });
    mesh.instanceMatrix.needsUpdate = true;
    if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
    sc.add(mesh);

    // labels: seasons on the ground in front of each side, hours up one corner
    SEASONS.forEach((s, side) => {
      const sp = label(s, col.ink3, 40);
      const d = HALF + 3.2;
      const pos = [new THREE.Vector3(0, 0.4, d), new THREE.Vector3(d, 0.4, 0), new THREE.Vector3(0, 0.4, -d), new THREE.Vector3(-d, 0.4, 0)][side];
      sp.position.copy(pos);
      sc.add(sp);
    });
    [0, 6, 12, 18, 23].forEach((hh) => {
      const sp = label(String(hh).padStart(2, "0") + ":00", col.ink4, 34);
      sp.position.set(-HALF - 1.6, 0.5 + hh * FLOOR, HALF + 0.6);
      sc.add(sp);
    });

    // the current hour: a frame on its window, a ring round its floor, a line up its week
    const lineMat = new THREE.LineBasicMaterial({ color: new THREE.Color(col.ink), transparent: true, opacity: 0.9 });
    const frame = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.PlaneGeometry(PITCH * 0.96, FLOOR * 0.92)), lineMat);
    sc.add(frame);
    const ringGeo = new THREE.BufferGeometry().setFromPoints([
      new THREE.Vector3(-HALF - 0.05, 0, HALF + 0.05),
      new THREE.Vector3(HALF + 0.05, 0, HALF + 0.05),
      new THREE.Vector3(HALF + 0.05, 0, -HALF - 0.05),
      new THREE.Vector3(-HALF - 0.05, 0, -HALF - 0.05),
    ]);
    const ring = new THREE.LineLoop(ringGeo, new THREE.LineBasicMaterial({ color: new THREE.Color(col.ink), transparent: true, opacity: 0.35 }));
    sc.add(ring);
    const colGeo = new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(0, 0, 0), new THREE.Vector3(0, 24 * FLOOR + 0.6, 0)]);
    const colLine = new THREE.Line(colGeo, new THREE.LineBasicMaterial({ color: new THREE.Color(col.ink), transparent: true, opacity: 0.35 }));
    sc.add(colLine);

    let wantAz: number | null = null;
    const mark = (ti: number, fol: boolean) => {
      const w = facade.hourWeek[ti] ?? 0;
      const hh = Number(scene.series[ti].timestamp.slice(11, 13));
      const p = place(w);
      frame.position.set(p.x * 1.002, 0.5 + hh * FLOOR, p.z * 1.002);
      frame.rotation.set(0, p.ry, 0);
      ring.position.y = 0.5 + hh * FLOOR;
      colLine.position.set(p.x * 1.004, 0, p.z * 1.004);
      if (fol) wantAz = p.ry;
    };
    api.current = { mark };

    // click a window → that week and hour
    const ray = new THREE.Raycaster();
    const ptr = new THREE.Vector2();
    let down = { x: 0, y: 0 };
    const onDown = (e: PointerEvent) => (down = { x: e.clientX, y: e.clientY });
    const onUp = (e: PointerEvent) => {
      if (Math.hypot(e.clientX - down.x, e.clientY - down.y) > 4) return;
      const r = renderer.domElement.getBoundingClientRect();
      ptr.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
      ray.setFromCamera(ptr, cam);
      const hit = ray.intersectObject(mesh)[0];
      if (hit?.instanceId === undefined) return;
      const cell = facade.cells[hit.instanceId];
      const i = Math.min(scene.series.length - 1, cell.w * 168 + cell.h);
      setTRef.current(i);
    };
    renderer.domElement.addEventListener("pointerdown", onDown);
    renderer.domElement.addEventListener("pointerup", onUp);

    let raf = 0;
    const loop = () => {
      if (wantAz !== null) {
        // turn the camera round the tower to face the current week's side
        const off = cam.position.clone().sub(controls.target);
        const az = Math.atan2(off.x, off.z);
        let d = wantAz + 0.35 - az;
        d = Math.atan2(Math.sin(d), Math.cos(d));
        if (Math.abs(d) < 0.003) wantAz = null;
        else {
          const r = Math.hypot(off.x, off.z);
          const a = az + d * 0.08;
          cam.position.set(controls.target.x + r * Math.sin(a), cam.position.y, controls.target.z + r * Math.cos(a));
        }
      }
      controls.update();
      renderer.render(sc, cam);
      raf = requestAnimationFrame(loop);
    };
    loop();
    const ro = new ResizeObserver(() => {
      const w = el.clientWidth;
      const h = el.clientHeight;
      renderer.setSize(w, h);
      cam.aspect = w / h;
      cam.updateProjectionMatrix();
    });
    ro.observe(el);
    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
      controls.dispose();
      renderer.domElement.removeEventListener("pointerdown", onDown);
      renderer.domElement.removeEventListener("pointerup", onUp);
      sc.traverse((o) => {
        const any = o as THREE.Mesh;
        any.geometry?.dispose?.();
        const mm = any.material as THREE.Material | THREE.Material[] | undefined;
        (Array.isArray(mm) ? mm : mm ? [mm] : []).forEach((x) => {
          (x as THREE.SpriteMaterial).map?.dispose();
          x.dispose();
        });
      });
      renderer.dispose();
      el.removeChild(renderer.domElement);
      api.current = null;
    };
  }, [facade, scene, theme]);

  useEffect(() => {
    api.current?.mark(t, followRef.current);
  }, [t, theme]);

  return (
    <div className="relative h-full">
      <div ref={host} className="absolute inset-0 cursor-grab active:cursor-grabbing" aria-label="İlin binası: 3D qüllə, sürüşdürərək fırladın" role="img" />
      {!follow && (
        <button
          type="button"
          className="hit absolute bottom-3 right-3 text-[13.5px] text-ink underline decoration-line-strong underline-offset-4 hover:decoration-mercan"
          onClick={() => {
            followRef.current = true;
            setFollow(true);
            api.current?.mark(t, true);
          }}
        >
          Cari həftəyə dön
        </button>
      )}
    </div>
  );
}

