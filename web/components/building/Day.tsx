"use client";

import { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { EffectComposer } from "three/examples/jsm/postprocessing/EffectComposer.js";
import { RenderPass } from "three/examples/jsm/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "three/examples/jsm/postprocessing/UnrealBloomPass.js";
import { OutputPass } from "three/examples/jsm/postprocessing/OutputPass.js";
import { type Scene, onThemeChange } from "./data";

/** "Binanın bir günü": the building living through the chosen hours. Its look is unknown (a symbol: floors from the
 *  building record). Everything that moves is the data of that hour: the sun's height and direction (time of day),
 *  lit windows (the meter, as a share of the year's peak), mercan windows (excess inside a finding), people walking in
 *  and out of the door (the change in occupancy), the roof fans (the meter). Values glide between hours. */

const COLS = 12; // windows per floor on each of the two visible faces
const FW = 0.9; // window pitch
const FH = 1.1; // floor height

function perm(n: number, seed: number) {
  const a = Array.from({ length: n }, (_, i) => i);
  let s = seed;
  for (let i = n - 1; i > 0; i--) {
    s = (s * 1103515245 + 12345) & 0x7fffffff;
    const j = s % (i + 1);
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
}

export default function Day({ scene, t, floors: rawFloors }: { scene: Scene; t: number; floors: number }) {
  const host = useRef<HTMLDivElement>(null);
  const target = useRef({ t });
  const [theme, setTheme] = useState(0);
  const [noGl, setNoGl] = useState(false);
  useEffect(() => onThemeChange(() => setTheme((x) => x + 1)), []);
  useEffect(() => {
    target.current.t = t;
  }, [t]);

  useEffect(() => {
    const el = host.current!;
    const light = document.documentElement.dataset.theme === "light";
    const floors = Math.max(4, Math.min(20, rawFloors || 12));
    const W = COLS * FW;
    const Hb = floors * FH + 1.2;
    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true });
    } catch {
      queueMicrotask(() => setNoGl(true)); // no WebGL on this machine: say so instead of a blank box
      return;
    }
    renderer.setPixelRatio(Math.min(2, window.devicePixelRatio));
    renderer.setSize(el.clientWidth, el.clientHeight);
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    el.appendChild(renderer.domElement);
    const sc = new THREE.Scene();
    const night = new THREE.Color(light ? "#9fb3b8" : "#050b0f");
    const dayc = new THREE.Color(light ? "#e9f1f2" : "#1b3640");
    sc.background = night.clone();
    sc.fog = new THREE.Fog(sc.background as THREE.Color, 60, 140);
    const cam = new THREE.PerspectiveCamera(30, el.clientWidth / el.clientHeight, 0.1, 400);
    cam.position.set(30, 18, 36);
    const controls = new OrbitControls(cam, renderer.domElement);
    controls.target.set(0, Hb * 0.42, 0);
    controls.enableDamping = true;
    controls.enablePan = false;
    controls.minDistance = 22;
    controls.maxDistance = 90;
    controls.maxPolarAngle = Math.PI * 0.49;

    // light: a sun that moves with the hour, a sky fill
    const hemi = new THREE.HemisphereLight(0xbcd3da, 0x0b1418, 0.4);
    sc.add(hemi);
    const sun = new THREE.DirectionalLight(0xfff1d6, 1.6);
    sun.castShadow = true;
    sun.shadow.mapSize.set(2048, 2048);
    Object.assign(sun.shadow.camera, { left: -40, right: 40, top: 40, bottom: -40, near: 1, far: 160 });
    sun.shadow.bias = -0.0005;
    sc.add(sun, sun.target);

    // ground and plaza
    const ground = new THREE.Mesh(new THREE.PlaneGeometry(260, 260), new THREE.MeshStandardMaterial({ color: light ? 0xc9d5d6 : 0x0c161b, roughness: 1 }));
    ground.rotation.x = -Math.PI / 2;
    ground.receiveShadow = true;
    sc.add(ground);
    const path = new THREE.Mesh(new THREE.PlaneGeometry(3, 30), new THREE.MeshStandardMaterial({ color: light ? 0xb5c3c5 : 0x13232a, roughness: 1 }));
    path.rotation.x = -Math.PI / 2;
    path.position.set(0, 0.01, W / 2 + 15);
    path.receiveShadow = true;
    sc.add(path);

    // the building
    const bodyNight = new THREE.Color(light ? 0xc3cfd1 : 0x101d23);
    const bodyDay = new THREE.Color(light ? 0xe2eaeb : 0x2a3f48);
    const bodyMat = new THREE.MeshStandardMaterial({ color: bodyNight.clone(), roughness: 0.85, metalness: 0.05 });
    const body = new THREE.Mesh(new THREE.BoxGeometry(W, Hb, W), bodyMat);
    body.position.y = Hb / 2;
    body.castShadow = body.receiveShadow = true;
    sc.add(body);
    const roof1 = new THREE.Mesh(new THREE.BoxGeometry(3.4, 1.2, 2.2), bodyMat);
    roof1.position.set(-2.4, Hb + 0.6, -1.5);
    const roof2 = new THREE.Mesh(new THREE.BoxGeometry(2.6, 0.9, 1.8), bodyMat);
    roof2.position.set(2.6, Hb + 0.45, 1.6);
    roof1.castShadow = roof2.castShadow = true;
    sc.add(roof1, roof2);
    const fans: THREE.Mesh[] = [];
    for (let k = 0; k < 3; k++) {
      const fan = new THREE.Mesh(new THREE.BoxGeometry(0.9, 0.05, 0.12), new THREE.MeshStandardMaterial({ color: 0x8aa0a6 }));
      fan.position.set(-3.4 + k * 1.0, Hb + 1.23, -1.5);
      sc.add(fan);
      fans.push(fan);
    }
    // door
    const doorMat = new THREE.MeshStandardMaterial({ color: 0x0, emissive: new THREE.Color(0xf3e2b6), emissiveIntensity: 0.2 });
    const door = new THREE.Mesh(new THREE.PlaneGeometry(1.6, 1.0), doorMat);
    door.position.set(0, 0.5, W / 2 + 0.02);
    sc.add(door);

    // windows on the two faces that face the camera (front +z, right +x)
    const N = floors * COLS * 2;
    const winGeo = new THREE.PlaneGeometry(FW * 0.62, FH * 0.55);
    const winMat = new THREE.MeshBasicMaterial({ color: 0xffffff, toneMapped: false });
    const wins = new THREE.InstancedMesh(winGeo, winMat, N);
    const m4 = new THREE.Matrix4();
    const q = new THREE.Quaternion();
    for (let i = 0; i < N; i++) {
      const face = i % 2;
      const k = Math.floor(i / 2);
      const f = Math.floor(k / COLS);
      const c = k % COLS;
      const along = -W / 2 + FW / 2 + c * FW;
      const y = 1.2 + f * FH + FH / 2;
      if (face === 0) {
        q.setFromEuler(new THREE.Euler(0, 0, 0));
        m4.compose(new THREE.Vector3(along, y, W / 2 + 0.02), q, new THREE.Vector3(1, 1, 1));
      } else {
        q.setFromEuler(new THREE.Euler(0, Math.PI / 2, 0));
        m4.compose(new THREE.Vector3(W / 2 + 0.02, y, -along), q, new THREE.Vector3(1, 1, 1));
      }
      wins.setMatrixAt(i, m4);
      wins.setColorAt(i, new THREE.Color(0x0e1b21));
    }
    sc.add(wins);
    const order = perm(N, 11); // which windows light first: scattered over the floors, the same every time

    // people: dots that walk from the street to the door (in) or from the door to the street (out)
    const PEOPLE = 160;
    const pGeo = new THREE.SphereGeometry(0.16, 8, 6);
    const pMat = new THREE.MeshStandardMaterial({ color: light ? 0x1f2f35 : 0xdbe7ea, emissive: light ? 0x000000 : 0x223036 });
    const people = new THREE.InstancedMesh(pGeo, pMat, PEOPLE);
    people.castShadow = true;
    const walkers = Array.from({ length: PEOPLE }, () => ({ s: -1, dir: 1, x: 0, speed: 0 }));
    const hide = new THREE.Matrix4().makeScale(0, 0, 0);
    for (let i = 0; i < PEOPLE; i++) people.setMatrixAt(i, hide);
    sc.add(people);

    // bloom for the lit windows
    const composer = new EffectComposer(renderer);
    composer.addPass(new RenderPass(sc, cam));
    const bloom = new UnrealBloomPass(new THREE.Vector2(el.clientWidth, el.clientHeight), 0.5, 0.45, 0.82);
    composer.addPass(bloom);
    composer.addPass(new OutputPass());

    const warm = new THREE.Color(light ? 0xf0c35a : 0xffe7a8);
    const hot = new THREE.Color(light ? 0xd2452f : 0xff5a3c);
    const dark = new THREE.Color(light ? 0x8fa2a6 : 0x0e1b21);
    const col = new THREE.Color();
    const shown = new Float32Array(N); // 0 dark … 1 lit, per window, eased
    const heat = new Float32Array(N); // 0 … 1 mercan
    let cur = target.current.t; // continuous time in hours
    let lastOcc = scene.series[Math.floor(cur)].occupancy;
    let fanA = 0;
    let raf = 0;
    let last = performance.now();
    const clock = () => {
      const now = performance.now();
      const dt = Math.min(0.1, (now - last) / 1000);
      last = now;
      // glide towards the chosen hour (jumps of more than a day snap)
      const goal = target.current.t;
      if (Math.abs(goal - cur) > 30) cur = goal;
      else cur += (goal - cur) * Math.min(1, dt * 6);
      const i0 = Math.max(0, Math.min(scene.series.length - 1, Math.floor(cur)));
      const i1 = Math.min(scene.series.length - 1, i0 + 1);
      const fr = cur - Math.floor(cur);
      const h0 = scene.series[i0];
      const h1 = scene.series[i1];
      const actual = h0.actual + (h1.actual - h0.actual) * fr;
      const excess = scene.excess[i0] + (scene.excess[i1] - scene.excess[i0]) * fr;
      const hour = Number(h0.timestamp.slice(11, 13)) + fr + 0.5;

      // sun: rises in the east (+x), south at noon (+z), sets in the west (−x)
      const alt = Math.sin((Math.PI * (hour - 6)) / 12);
      const az = (Math.PI * (hour - 6)) / 12;
      sun.position.set(Math.cos(az) * 60, Math.max(-10, alt * 55), 30 + Math.sin(az) * 25);
      sun.intensity = Math.max(0, alt) * 2.2;
      hemi.intensity = 0.15 + Math.max(0, alt) * 0.55;
      const dayness = Math.max(0, Math.min(1, alt * 1.4));
      (sc.background as THREE.Color).copy(night).lerp(dayc, dayness);
      bloom.strength = 0.15 + 0.45 * (1 - dayness); // lit windows glow at night, not at noon
      bodyMat.color.copy(bodyNight).lerp(bodyDay, dayness);
      (sc.fog as THREE.Fog).color.copy(sc.background as THREE.Color);

      // windows
      const lit = Math.min(N, Math.round((N * actual) / scene.peakActual));
      const hotN = Math.min(lit, Math.round((N * excess) / scene.peakActual));
      for (let k = 0; k < N; k++) {
        const r = order[k];
        const want = r < lit ? 1 : 0;
        const wantHot = r < lit && r >= lit - hotN ? 1 : 0;
        shown[k] += (want - shown[k]) * Math.min(1, dt * 5);
        heat[k] += (wantHot - heat[k]) * Math.min(1, dt * 5);
        col.copy(dark).lerp(warm, shown[k]).lerp(hot, heat[k]);
        wins.setColorAt(k, col);
      }
      if (wins.instanceColor) wins.instanceColor.needsUpdate = true;
      doorMat.emissiveIntensity = 0.1 + Math.min(1, h0.occupancy / 300) * 0.9;

      // people: the change in occupancy sends walkers in or out (one dot ≈ peak/120 people)
      const occ = h0.occupancy + (h1.occupancy - h0.occupancy) * fr;
      const per = Math.max(1, scene.peakOcc / 120);
      let delta = (occ - lastOcc) / per;
      lastOcc = occ;
      for (const w of walkers) {
        if (Math.abs(delta) < 0.5) break;
        if (w.s >= 0) continue;
        w.s = 0;
        w.dir = delta > 0 ? 1 : -1;
        w.x = (Math.random() - 0.5) * 2.2;
        w.speed = 0.35 + Math.random() * 0.25;
        delta -= w.dir;
      }
      walkers.forEach((w, i) => {
        if (w.s < 0) return;
        w.s += dt * w.speed;
        if (w.s >= 1) {
          w.s = -1;
          people.setMatrixAt(i, hide);
          return;
        }
        const u = w.dir > 0 ? w.s : 1 - w.s; // 0 street … 1 door
        m4.makeTranslation(w.x * (1 - u * 0.7), 0.17, W / 2 + 28 - u * 27.4);
        people.setMatrixAt(i, m4);
      });
      people.instanceMatrix.needsUpdate = true;

      // roof fans turn with the meter
      fanA += dt * (1 + (actual / scene.peakActual) * 14);
      fans.forEach((f, k) => (f.rotation.y = fanA + k));

      controls.update();
      composer.render();
      raf = requestAnimationFrame(clock);
    };
    raf = requestAnimationFrame(clock);
    const ro = new ResizeObserver(() => {
      renderer.setSize(el.clientWidth, el.clientHeight);
      composer.setSize(el.clientWidth, el.clientHeight);
      cam.aspect = el.clientWidth / el.clientHeight;
      cam.updateProjectionMatrix();
    });
    ro.observe(el);
    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
      controls.dispose();
      composer.dispose();
      sc.traverse((o) => {
        const any = o as THREE.Mesh;
        any.geometry?.dispose?.();
        const mm = any.material as THREE.Material | THREE.Material[] | undefined;
        (Array.isArray(mm) ? mm : mm ? [mm] : []).forEach((x) => x.dispose());
      });
      renderer.dispose();
      el.removeChild(renderer.domElement);
    };
  }, [scene, rawFloors, theme]);

  if (noGl)
    return (
      <p className="flex h-full min-h-[420px] items-center border-y border-line text-[15px] text-ink-3">
        Bu kompüterdə 3D (WebGL) işləmir. Digər görünüşlər (Kölgə bina, Sistemlər, Enerji axını) işləyir.
      </p>
    );
  return <div ref={host} className="relative h-full min-h-[420px] w-full cursor-grab active:cursor-grabbing" role="img" aria-label="Binanın bir günü: 3D bina, saat-saat" />;
}
