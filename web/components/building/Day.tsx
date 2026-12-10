"use client";

import { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { EffectComposer } from "three/examples/jsm/postprocessing/EffectComposer.js";
import { RenderPass } from "three/examples/jsm/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "three/examples/jsm/postprocessing/UnrealBloomPass.js";
import { OutputPass } from "three/examples/jsm/postprocessing/OutputPass.js";
import type { Scene } from "./data";

/** "Binanın bir günü": the building living through the chosen hours. Its look is unknown (a symbol): floors and rooms
 *  per floor come from the building record (organisers: 12 × 55). Everything that moves is data:
 *  - the sun stands where it stood over Baku on that date and hour (solar position for 40.4° N, 49.9° E, UTC+4), so
 *    winter days are short and low, summer days long and high; sky, light and shadows follow it, moon and stars at night;
 *  - lit rooms = the meter as a share of the year's peak hour; mercan rooms = excess inside a finding;
 *  - people walking in and out of the door = the change in occupancy;
 *  - the rooftop cooling units turn with the meter; trees follow the month, the grass frosts below 0 °C.
 *  Values glide between hours. */

const FW = 0.9; // window pitch
const FH = 1.1; // floor height
const LAT = (40.4 * Math.PI) / 180;
const LON = 49.9;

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

/** Sun direction for a local (UTC+4) day of year and fractional hour: x east, y up, z south. */
function sunDir(doy: number, hour: number, out: THREE.Vector3) {
  const dec = ((23.44 * Math.PI) / 180) * Math.sin((2 * Math.PI * (284 + doy)) / 365);
  const solar = hour + (LON - 60) / 15; // local clock → mean solar time
  const H = ((solar - 12) * 15 * Math.PI) / 180;
  const sinAlt = Math.sin(LAT) * Math.sin(dec) + Math.cos(LAT) * Math.cos(dec) * Math.cos(H);
  const alt = Math.asin(sinAlt);
  const az = Math.atan2(Math.sin(H), Math.cos(H) * Math.sin(LAT) - Math.tan(dec) * Math.cos(LAT)); // from south, + west
  return out.set(-Math.sin(az) * Math.cos(alt), sinAlt, Math.cos(az) * Math.cos(alt));
}

function dayOfYear(iso: string) {
  const d = new Date(iso.slice(0, 10) + "T00:00:00Z");
  return Math.floor((d.getTime() - Date.UTC(d.getUTCFullYear(), 0, 0)) / 86400000);
}

function glow(inner: string, outer: string) {
  const c = document.createElement("canvas");
  c.width = c.height = 128;
  const g = c.getContext("2d")!;
  const r = g.createRadialGradient(64, 64, 0, 64, 64, 64);
  r.addColorStop(0, inner);
  r.addColorStop(0.18, inner);
  r.addColorStop(0.3, outer);
  r.addColorStop(1, "rgba(0,0,0,0)");
  g.fillStyle = r;
  g.fillRect(0, 0, 128, 128);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

const smooth = (a: number, b: number, x: number) => {
  const t = Math.max(0, Math.min(1, (x - a) / (b - a)));
  return t * t * (3 - 2 * t);
};

export default function Day({ scene, t, floors: rawFloors, rooms: rawRooms }: { scene: Scene; t: number; floors: number; rooms: number }) {
  const host = useRef<HTMLDivElement>(null);
  const target = useRef({ t });
  const [noGl, setNoGl] = useState(false);
  useEffect(() => {
    target.current.t = t;
  }, [t]);

  useEffect(() => {
    const el = host.current!;
    const floors = Math.max(3, Math.min(30, rawFloors || 12));
    const rooms = Math.max(8, Math.min(120, rawRooms || 55));
    // rooms per floor around the perimeter: two long faces, two short ones (55 → 18 + 10 + 18 + 9)
    const long = Math.round((rooms * 18) / 55);
    const s1 = Math.ceil((rooms - 2 * long) / 2);
    const s2 = rooms - 2 * long - s1;
    const W = long * FW; // x
    const D = Math.max(s1, s2) * FW; // z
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
    sc.fog = new THREE.Fog(0x000000, 90, 230);
    const cam = new THREE.PerspectiveCamera(32, el.clientWidth / el.clientHeight, 0.1, 900);
    cam.position.set(30, 17, 44);
    const controls = new OrbitControls(cam, renderer.domElement);
    controls.target.set(0, Hb * 0.45, 0);
    controls.enableDamping = true;
    controls.enablePan = false;
    controls.minDistance = 24;
    controls.maxDistance = 120;
    controls.maxPolarAngle = Math.PI * 0.49;

    // sky: a dome whose zenith and horizon colours follow the sun
    const skyU = { top: { value: new THREE.Color() }, hor: { value: new THREE.Color() } };
    const sky = new THREE.Mesh(
      new THREE.SphereGeometry(400, 32, 16),
      new THREE.ShaderMaterial({
        uniforms: skyU,
        side: THREE.BackSide,
        depthWrite: false,
        fog: false,
        vertexShader: "varying vec3 p; void main(){ p = normalize(position); gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }",
        fragmentShader:
          "uniform vec3 top; uniform vec3 hor; varying vec3 p; void main(){ float k = pow(clamp(p.y,0.0,1.0), 0.55); gl_FragColor = vec4(mix(hor, top, k), 1.0); }",
      }),
    );
    sky.renderOrder = -2;
    sc.add(sky);
    const NIGHT_TOP = new THREE.Color("#03070d");
    const NIGHT_HOR = new THREE.Color("#0b1824");
    const DAY_TOP = new THREE.Color("#2f6fae");
    const DAY_HOR = new THREE.Color("#b9d3e3");
    const DUSK_HOR = new THREE.Color("#e3925e");
    const DUSK_TOP = new THREE.Color("#253a5e");

    // stars (fade with daylight)
    const starGeo = new THREE.BufferGeometry();
    const sp: number[] = [];
    const rnd = perm(4000, 7);
    for (let i = 0; i < 900; i++) {
      const u = (rnd[i] / 4000) * Math.PI * 2;
      const v = Math.acos(1 - (rnd[i + 1000] / 4000) * 0.95);
      sp.push(Math.sin(v) * Math.cos(u) * 380, Math.cos(v) * 380, Math.sin(v) * Math.sin(u) * 380);
    }
    starGeo.setAttribute("position", new THREE.Float32BufferAttribute(sp, 3));
    const starMat = new THREE.PointsMaterial({ color: 0xffffff, size: 1.3, sizeAttenuation: false, transparent: true, fog: false, depthWrite: false });
    sc.add(new THREE.Points(starGeo, starMat));

    // sun and moon discs
    const sunSprite = new THREE.Sprite(
      new THREE.SpriteMaterial({ map: glow("rgba(255,250,235,1)", "rgba(255,214,150,0.35)"), fog: false, depthWrite: false, transparent: true, toneMapped: false }),
    );
    sunSprite.scale.setScalar(70);
    const moonSprite = new THREE.Sprite(
      new THREE.SpriteMaterial({ map: glow("rgba(230,236,245,1)", "rgba(180,200,230,0.12)"), fog: false, depthWrite: false, transparent: true }),
    );
    moonSprite.scale.setScalar(30);
    sc.add(sunSprite, moonSprite);

    // light: the sun, a sky fill, a faint moon
    const hemi = new THREE.HemisphereLight(0xbcd3da, 0x3a3a30, 0.4);
    sc.add(hemi);
    const sun = new THREE.DirectionalLight(0xfff1d6, 2);
    sun.castShadow = true;
    sun.shadow.mapSize.set(2048, 2048);
    Object.assign(sun.shadow.camera, { left: -45, right: 45, top: 45, bottom: -45, near: 1, far: 260 });
    sun.shadow.bias = -0.0004;
    sc.add(sun, sun.target);
    const moon = new THREE.DirectionalLight(0x9fb4d8, 0.12);
    sc.add(moon);

    // ground, plaza, path to the door
    const groundMat = new THREE.MeshStandardMaterial({ color: 0x6f7c68, roughness: 1 });
    const ground = new THREE.Mesh(new THREE.PlaneGeometry(700, 700), groundMat);
    ground.rotation.x = -Math.PI / 2;
    ground.receiveShadow = true;
    sc.add(ground);
    const plazaMat = new THREE.MeshStandardMaterial({ color: 0x9c9a92, roughness: 0.95 });
    const plaza = new THREE.Mesh(new THREE.PlaneGeometry(W + 10, D + 10), plazaMat);
    plaza.rotation.x = -Math.PI / 2;
    plaza.position.y = 0.01;
    plaza.receiveShadow = true;
    const path = new THREE.Mesh(new THREE.PlaneGeometry(3.2, 30), plazaMat);
    path.rotation.x = -Math.PI / 2;
    path.position.set(0, 0.012, D / 2 + 15);
    path.receiveShadow = true;
    sc.add(plaza, path);

    // the building
    const bodyMat = new THREE.MeshStandardMaterial({ color: 0xd8d2c4, roughness: 0.85, metalness: 0.02 });
    const body = new THREE.Mesh(new THREE.BoxGeometry(W, Hb, D), bodyMat);
    body.position.y = Hb / 2;
    body.castShadow = body.receiveShadow = true;
    sc.add(body);
    const plinth = new THREE.Mesh(new THREE.BoxGeometry(W + 0.3, 1.2, D + 0.3), new THREE.MeshStandardMaterial({ color: 0x5d625f, roughness: 0.9 }));
    plinth.position.y = 0.6;
    plinth.castShadow = plinth.receiveShadow = true;
    const parapet = new THREE.Mesh(new THREE.BoxGeometry(W + 0.2, 0.35, D + 0.2), bodyMat);
    parapet.position.y = Hb + 0.17;
    parapet.castShadow = true;
    sc.add(plinth, parapet);

    // rooftop plant: a stair/lift box and cooling units whose fans turn with the meter
    const plantMat = new THREE.MeshStandardMaterial({ color: 0x8b918f, roughness: 0.7, metalness: 0.2, side: THREE.DoubleSide });
    const core = new THREE.Mesh(new THREE.BoxGeometry(3.2, 1.6, 2.4), bodyMat);
    core.position.set(-W / 2 + 2.6, Hb + 0.8, -D / 2 + 1.8);
    core.castShadow = true;
    sc.add(core);
    const fans: THREE.Group[] = [];
    const bladeMat = new THREE.MeshStandardMaterial({ color: 0x2b3134, roughness: 0.6 });
    for (let k = 0; k < 4; k++) {
      const unit = new THREE.Group();
      const housing = new THREE.Mesh(new THREE.CylinderGeometry(0.75, 0.8, 0.9, 24, 1, true), plantMat);
      housing.castShadow = true;
      const base = new THREE.Mesh(new THREE.BoxGeometry(1.8, 0.35, 1.8), plantMat);
      base.position.y = -0.55;
      base.castShadow = true;
      const blades = new THREE.Group();
      for (let b = 0; b < 3; b++) {
        const blade = new THREE.Mesh(new THREE.BoxGeometry(1.3, 0.04, 0.28), bladeMat);
        blade.rotation.y = (b * Math.PI) / 3;
        blade.rotation.x = 0.25;
        blades.add(blade);
      }
      blades.position.y = 0.3;
      const hub = new THREE.Mesh(new THREE.CylinderGeometry(0.14, 0.14, 0.12, 12), bladeMat);
      hub.position.y = 0.32;
      unit.add(housing, base, blades, hub);
      unit.position.set(W / 2 - 2 - k * 2.2, Hb + 0.9, D / 2 - 2);
      sc.add(unit);
      fans.push(blades);
    }

    // door
    const doorMat = new THREE.MeshStandardMaterial({ color: 0x111111, emissive: new THREE.Color(0xf3e2b6), emissiveIntensity: 0.2 });
    const door = new THREE.Mesh(new THREE.PlaneGeometry(2, 1.05), doorMat);
    door.position.set(0, 0.53, D / 2 + 0.17);
    sc.add(door);

    // a room = a window: every floor has `rooms` of them around the four faces
    const N = floors * rooms;
    const winGeo = new THREE.PlaneGeometry(FW * 0.6, FH * 0.55);
    const winMat = new THREE.MeshBasicMaterial({ color: 0xffffff, toneMapped: false });
    const wins = new THREE.InstancedMesh(winGeo, winMat, N);
    const m4 = new THREE.Matrix4();
    const q = new THREE.Quaternion();
    const one = new THREE.Vector3(1, 1, 1);
    const faces: [number, number][] = [
      [long, 0], // south (+z), facing the camera and the door
      [s1, Math.PI / 2], // east (+x)
      [long, Math.PI], // north
      [s2, -Math.PI / 2], // west
    ];
    let idx = 0;
    for (let f = 0; f < floors; f++) {
      const y = 1.2 + f * FH + FH / 2;
      for (const [n, rot] of faces) {
        const len = rot === 0 || rot === Math.PI ? W : D;
        const pitch = len / n;
        for (let c = 0; c < n; c++) {
          const a = -len / 2 + pitch / 2 + c * pitch;
          let p: THREE.Vector3;
          if (rot === 0) p = new THREE.Vector3(a, y, D / 2 + 0.02);
          else if (rot === Math.PI) p = new THREE.Vector3(-a, y, -D / 2 - 0.02);
          else if (rot > 0) p = new THREE.Vector3(W / 2 + 0.02, y, -a);
          else p = new THREE.Vector3(-W / 2 - 0.02, y, a);
          q.setFromEuler(new THREE.Euler(0, rot, 0));
          m4.compose(p, q, one);
          wins.setMatrixAt(idx, m4);
          wins.setColorAt(idx, new THREE.Color(0x0e1b21));
          idx++;
        }
      }
    }
    sc.add(wins);
    const order = perm(N, 11); // which rooms light first: scattered over the floors, the same every time

    // trees around the plaza: leaves follow the month
    const trunkMat = new THREE.MeshStandardMaterial({ color: 0x4a3b2c, roughness: 1 });
    const leafMat = new THREE.MeshStandardMaterial({ color: 0x4f7a3a, roughness: 0.9 });
    const leaves: THREE.Mesh[] = [];
    const spots: [number, number][] = [];
    for (let i = 0; i < 6; i++) spots.push([-W / 2 - 3 + (i * (W + 6)) / 5, D / 2 + 8]);
    for (let i = 0; i < 4; i++) spots.push([W / 2 + 8, -D / 2 + (i * D) / 3], [-W / 2 - 8, -D / 2 + (i * D) / 3]);
    spots.forEach(([x, z], i) => {
      if (Math.abs(x) < 3 && z > 0) return; // keep the path clear
      const s = 0.85 + ((i * 37) % 10) / 25;
      const trunk = new THREE.Mesh(new THREE.CylinderGeometry(0.12 * s, 0.18 * s, 1.6 * s, 8), trunkMat);
      trunk.position.set(x, 0.8 * s, z);
      trunk.castShadow = true;
      const crown = new THREE.Mesh(new THREE.IcosahedronGeometry(1.25 * s, 1), leafMat);
      crown.position.set(x, 2.3 * s, z);
      crown.castShadow = true;
      sc.add(trunk, crown);
      leaves.push(crown);
    });
    const LEAF = [0x6e6a52, 0x6e6a52, 0x7c8a4a, 0x6f9a45, 0x4f8a3a, 0x477a36, 0x4a7534, 0x56743a, 0x7a7a3a, 0xa0703a, 0x8a6a45, 0x6e6a52];

    // street lamps along the path, bright after dark
    const lampMat = new THREE.MeshBasicMaterial({ color: 0xffd9a0, toneMapped: false });
    const poleMat = new THREE.MeshStandardMaterial({ color: 0x3a4044 });
    for (const z of [D / 2 + 6, D / 2 + 14, D / 2 + 22])
      for (const x of [-2.6, 2.6]) {
        const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.06, 2.6, 6), poleMat);
        pole.position.set(x, 1.3, z);
        pole.castShadow = true;
        const bulb = new THREE.Mesh(new THREE.SphereGeometry(0.16, 10, 8), lampMat);
        bulb.position.set(x, 2.65, z);
        sc.add(pole, bulb);
      }

    // people: figures that walk from the street to the door (in) or from the door to the street (out)
    const PEOPLE = 160;
    const people = new THREE.InstancedMesh(new THREE.CapsuleGeometry(0.13, 0.3, 3, 6), new THREE.MeshStandardMaterial({ color: 0x27343a }), PEOPLE);
    people.castShadow = true;
    const walkers = Array.from({ length: PEOPLE }, () => ({ s: -1, dir: 1, x: 0, speed: 0 }));
    const hide = new THREE.Matrix4().makeScale(0, 0, 0);
    for (let i = 0; i < PEOPLE; i++) people.setMatrixAt(i, hide);
    sc.add(people);

    // bloom for the lit rooms and lamps at night
    const composer = new EffectComposer(renderer);
    composer.addPass(new RenderPass(sc, cam));
    const bloom = new UnrealBloomPass(new THREE.Vector2(el.clientWidth, el.clientHeight), 0.5, 0.45, 0.82);
    composer.addPass(bloom);
    composer.addPass(new OutputPass());

    const warmNight = new THREE.Color(0xffe1a0);
    const warmDay = new THREE.Color(0xf2dc9a);
    const hot = new THREE.Color(0xff5a3c);
    const glassNight = new THREE.Color(0x0d171c);
    const glassDay = new THREE.Color(0x58717d);
    const bodyNight = new THREE.Color(0x1d262b);
    const bodyDay = new THREE.Color(0xd8d2c4);
    const grassNight = new THREE.Color(0x0b120f);
    const grassDay = new THREE.Color(0x6f7c68);
    const frost = new THREE.Color(0xdfe7ea);
    const plazaNight = new THREE.Color(0x1a1c1d);
    const plazaDay = new THREE.Color(0x9c9a92);
    const col = new THREE.Color();
    const warm = new THREE.Color();
    const glass = new THREE.Color();
    const dir = new THREE.Vector3();
    const shown = new Float32Array(N); // 0 dark … 1 lit, per room, eased
    const heat = new Float32Array(N); // 0 … 1 mercan
    let cur = target.current.t; // continuous time in hours
    let lastOcc = scene.series[Math.floor(cur)].occupancy;
    let queue = 0; // walkers still to send in (+) or out (−)
    let fanA = 0;
    let raf = 0;
    let last = performance.now();
    const frame = () => {
      const now = performance.now();
      const dt = Math.min(0.1, (now - last) / 1000);
      last = now;
      // glide towards the chosen hour (jumps of more than a day snap)
      const goal = target.current.t;
      if (Math.abs(goal - cur) > 30) {
        cur = goal;
        lastOcc = scene.series[Math.max(0, Math.min(scene.series.length - 1, Math.floor(goal)))].occupancy; // a jump sends nobody
        queue = 0;
      }
      else cur += (goal - cur) * Math.min(1, dt * 6);
      const i0 = Math.max(0, Math.min(scene.series.length - 1, Math.floor(cur)));
      const i1 = Math.min(scene.series.length - 1, i0 + 1);
      const fr = cur - Math.floor(cur);
      const h0 = scene.series[i0];
      const h1 = scene.series[i1];
      const actual = h0.actual + (h1.actual - h0.actual) * fr;
      const excess = scene.excess[i0] + (scene.excess[i1] - scene.excess[i0]) * fr;
      const temp = h0.temperature + (h1.temperature - h0.temperature) * fr;
      const hour = Number(h0.timestamp.slice(11, 13)) + fr + 0.5; // the middle of the metered hour

      // sun over Baku on that date and hour
      sunDir(dayOfYear(h0.timestamp), hour, dir);
      const alt = dir.y;
      const dayness = smooth(-0.06, 0.25, alt);
      const dusk = alt > -0.15 ? Math.exp(-((alt - 0.02) ** 2) / 0.006) : 0;
      skyU.top.value.copy(NIGHT_TOP).lerp(DAY_TOP, dayness).lerp(DUSK_TOP, dusk * 0.5);
      skyU.hor.value.copy(NIGHT_HOR).lerp(DAY_HOR, dayness).lerp(DUSK_HOR, dusk * 0.75);
      (sc.fog as THREE.Fog).color.copy(skyU.hor.value);
      starMat.opacity = 1 - smooth(-0.12, 0.02, alt);
      sunSprite.position.copy(dir).multiplyScalar(330);
      sunSprite.visible = alt > -0.08;
      sunSprite.material.color.setRGB(1, 0.75 + 0.25 * smooth(0, 0.3, alt), 0.55 + 0.45 * smooth(0, 0.35, alt));
      moonSprite.position.set(-dir.x * 330, Math.max(60, -dir.y * 330), -dir.z * 330);
      moonSprite.visible = alt < 0.05;
      sun.position.copy(dir).multiplyScalar(130);
      sun.intensity = smooth(-0.02, 0.2, alt) * 2.6;
      sun.color.setRGB(1, 0.78 + 0.22 * smooth(0, 0.35, alt), 0.6 + 0.4 * smooth(0, 0.4, alt));
      moon.position.copy(moonSprite.position).normalize().multiplyScalar(130);
      moon.intensity = 0.18 * (1 - dayness);
      hemi.intensity = 0.12 + dayness * 0.75;
      bloom.strength = 0.12 + 0.6 * (1 - dayness);

      bodyMat.color.copy(bodyNight).lerp(bodyDay, 0.25 + 0.75 * dayness);
      const fz = smooth(1.5, -2, temp); // frost on the grass below about 0 °C
      groundMat.color.copy(grassNight).lerp(grassDay, dayness).lerp(frost, fz * (0.25 + 0.6 * dayness));
      plazaMat.color.copy(plazaNight).lerp(plazaDay, dayness);
      const month = Number(h0.timestamp.slice(5, 7)) - 1;
      leafMat.color.setHex(LEAF[month]).multiplyScalar(0.25 + 0.75 * dayness);
      leaves.forEach((l) => (l.visible = month >= 2 && month <= 10)); // bare trees in winter
      lampMat.color.setRGB(1, 0.85, 0.62).multiplyScalar(0.25 + 2.2 * (1 - dayness));

      // rooms
      warm.copy(warmNight).lerp(warmDay, dayness);
      glass.copy(glassNight).lerp(glassDay, dayness);
      const lit = Math.min(N, Math.round((N * actual) / scene.peakActual));
      const hotN = Math.min(lit, Math.round((N * excess) / scene.peakActual));
      for (let k = 0; k < N; k++) {
        const r = order[k];
        const want = r < lit ? 1 : 0;
        const wantHot = r < lit && r >= lit - hotN ? 1 : 0;
        shown[k] += (want - shown[k]) * Math.min(1, dt * 5);
        heat[k] += (wantHot - heat[k]) * Math.min(1, dt * 5);
        col.copy(glass).lerp(warm, shown[k] * (0.55 + 0.45 * (1 - dayness))).lerp(hot, heat[k]);
        wins.setColorAt(k, col);
      }
      if (wins.instanceColor) wins.instanceColor.needsUpdate = true;
      doorMat.emissiveIntensity = 0.1 + Math.min(1, h0.occupancy / Math.max(1, scene.peakOcc * 0.2)) * 0.9;

      // people: the change in occupancy sends walkers in or out (one figure ≈ peak/120 people)
      const occ = h0.occupancy + (h1.occupancy - h0.occupancy) * fr;
      const per = Math.max(1, scene.peakOcc / 120);
      queue = Math.max(-PEOPLE, Math.min(PEOPLE, queue + (occ - lastOcc) / per));
      lastOcc = occ;
      let spawn = Math.max(1, Math.round(dt * 25)); // a steady stream, not a crowd in one frame
      for (const w of walkers) {
        if (Math.abs(queue) < 0.5 || spawn <= 0) break;
        if (w.s >= 0) continue;
        w.s = 0;
        w.dir = queue > 0 ? 1 : -1;
        w.x = (Math.random() - 0.5) * 2.4;
        w.speed = 0.3 + Math.random() * 0.3;
        queue -= w.dir;
        spawn--;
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
        m4.makeTranslation(w.x * (1 - u * 0.7), 0.3, D / 2 + 29 - u * 28.6);
        people.setMatrixAt(i, m4);
      });
      people.instanceMatrix.needsUpdate = true;

      // rooftop fans turn with the meter
      fanA += dt * (0.6 + (actual / scene.peakActual) * 12);
      fans.forEach((b, k) => (b.rotation.y = fanA * (k % 2 ? -1 : 1) + k));

      controls.update();
      composer.render();
      raf = requestAnimationFrame(frame);
    };
    raf = requestAnimationFrame(frame);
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
        (Array.isArray(mm) ? mm : mm ? [mm] : []).forEach((x) => {
          (x as THREE.SpriteMaterial).map?.dispose();
          x.dispose();
        });
      });
      renderer.dispose();
      el.removeChild(renderer.domElement);
    };
  }, [scene, rawFloors, rawRooms]);

  if (noGl)
    return (
      <p className="flex h-full min-h-[420px] items-center border-y border-line text-[15px] text-ink-3">
        Bu kompüterdə 3D (WebGL) işləmir. Digər görünüşlər (Kölgə bina, Sistemlər, Enerji axını) işləyir.
      </p>
    );
  return <div ref={host} className="relative h-full min-h-[420px] w-full cursor-grab active:cursor-grabbing" role="img" aria-label="Binanın bir günü: 3D bina, saat-saat" />;
}
