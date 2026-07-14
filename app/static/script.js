import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { VRMLoaderPlugin, VRMUtils } from "@pixiv/three-vrm";

const scene = document.querySelector(".scene");
const statusEl = document.getElementById("status");
const talkBtn = document.getElementById("talkBtn");
const talkBtnText = document.getElementById("talkBtnText");
const player = document.getElementById("player");
const canvas = document.getElementById("avatar-canvas");

let mediaRecorder = null;
let audioChunks = [];
let state = "idle"; // idle | listening | thinking | speaking

// مسار ملف الأفتار الثلاثي الأبعاد. لازم يكون موجود فعليًا في
// app/static/avatar.vrm (شوف الـ README لطريقة الحصول عليه).
const VRM_PATH = "/avatar.vrm";

/* ========================================================================
   1) إعداد مشهد Three.js وتحميل الأفتار VRM
   ======================================================================== */

let renderer, threeScene, camera, currentVrm, clock;

function initThree() {
  threeScene = new THREE.Scene();

  camera = new THREE.PerspectiveCamera(24, 1, 0.1, 20);
  camera.position.set(0, 1.4, 1.1);
  camera.lookAt(0, 1.38, 0);

  renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  resizeRenderer();

  const keyLight = new THREE.DirectionalLight(0xffffff, 1.4);
  keyLight.position.set(0.6, 1.6, 1.2);
  threeScene.add(keyLight);

  const rimLight = new THREE.DirectionalLight(0x7c6cff, 0.6);
  rimLight.position.set(-1, 1.2, -0.8);
  threeScene.add(rimLight);

  threeScene.add(new THREE.AmbientLight(0xffffff, 0.55));

  clock = new THREE.Clock();
  window.addEventListener("resize", resizeRenderer);
}

function resizeRenderer() {
  const wrap = document.querySelector(".avatar-wrap");
  const w = wrap.clientWidth;
  const h = wrap.clientHeight;
  if (!w || !h) return;
  renderer.setSize(w, h, false);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
  if (currentVrm) frameCameraOnVrm(currentVrm);
}

async function loadVrm() {
  const loader = new GLTFLoader();
  loader.register((parser) => new VRMLoaderPlugin(parser));

  return new Promise((resolve, reject) => {
    loader.load(
      VRM_PATH,
      (gltf) => {
        const vrm = gltf.userData.vrm;
        VRMUtils.removeUnnecessaryVertices(gltf.scene);
        VRMUtils.combineSkeletons(gltf.scene);
        // ده الفرق بين VRM0.0 وVRM1.0: نماذج VRM0.0 (زي اللي بتطلع من
        // VRoid Studio) لازم تتلف 180 درجة عشان تبص للكاميرا، أما
        // VRM1.0 بقى بيبص للكاميرا من غير أي تدوير أصلًا. كنا بنلف
        // 180 درجة يدويًا على طول، فكان ده اللي بيقلب الأفتار يبان من
        // ضهره مع موديلات VRM1.0. الدالة الرسمية دي بتتأكد من نسخة
        // الملف وتلف بس لو محتاج فعلاً.
        VRMUtils.rotateVRM0(vrm);
        setRelaxedPose(vrm);
        threeScene.add(vrm.scene);
        frameCameraOnVrm(vrm);
        resolve(vrm);
      },
      undefined,
      (err) => reject(err)
    );
  });
}

// الوضعية الافتراضية لأي أفتار VRM هي T-pose (الدراعين مفرودة بالعرض).
// هنا بنورّح الدراعين لجنب الجسم عشان تبقى واقفة بشكل طبيعي بدل ما
// تفضل حاطة إيديها زي "علامة إكس". (الإشارة كانت معكوسة قبل كده وده
// اللي خلى الدراعين تطلع لفوق بدل ما تنزل جنب الجسم).
let basePose = null;

function setRelaxedPose(vrm) {
  if (!vrm.humanoid) return;
  const setBone = (name, x, y, z) => {
    const bone = vrm.humanoid.getNormalizedBoneNode(name);
    if (bone) bone.rotation.set(x, y, z);
  };
  setBone("leftUpperArm", 0, 0, -1.42);
  setBone("rightUpperArm", 0, 0, 1.42);
  setBone("leftLowerArm", 0, 0, -0.18);
  setBone("rightLowerArm", 0, 0, 0.18);

  // بنخزّن القيم دي عشان حركة الإيد وقت الكلام (updateHandGesture)
  // تضيف فوقها بدل ما تكتبها من الأول كل فريم.
  basePose = {
    leftUpperArm: -1.42,
    rightUpperArm: 1.42,
    leftLowerArm: -0.18,
    rightLowerArm: 0.18,
  };

  // تقليل محيط الصدر شوية: مفيش في VRM حاجة اسمها "مقاس صدر" تتغيّر
  // وقت التشغيل، ده شكل الموديل نفسه اتعمل بيه في VRoid Studio (تبويب
  // Body). الحل الأدق والأنضف إنك ترجع لـ VRoid Studio وتقلل قيمة
  // "Bust" من تبويب الجسم وتصدّر الملف تاني. كحل سريع هنا، بنضغط عظمة
  // الصدر شوية بالعرض (X) عشان يبان أرفع، وده تقريبي وممكن يعمل تشوه
  // بسيط في القماش حواليها لو الموديل مختلف عن الطبيعي.
  const chest = vrm.humanoid.getNormalizedBoneNode("chest") ||
    vrm.humanoid.getNormalizedBoneNode("upperChest");
  if (chest) chest.scale.set(0.9, 1, 0.92);
}

// بتحسب حجم الموديل الفعلي وتظبط الكاميرا عشان تملي الشاشة بلقطة من
// الصدر لفوق (زي لقطة مكالمة فيديو)، مهما كان طول/حجم أفتار الـ VRM
// اللي المستخدم حطه، بدل ما تكون مسافة الكاميرا ثابتة ومرسومة بالتخمين.
function frameCameraOnVrm(vrm) {
  const box = new THREE.Box3().setFromObject(vrm.scene);
  const size = new THREE.Vector3();
  const center = new THREE.Vector3();
  box.getSize(size);
  box.getCenter(center);

  const totalHeight = size.y || 1.6;
  // نفصّص من الصدر لفوق تقريبًا: نص القسم العلوي من الموديل
  const framedSpan = totalHeight * 0.42;
  const targetY = box.max.y - framedSpan * 0.55;

  const fovRad = (camera.fov * Math.PI) / 180;
  const distance = (framedSpan / 2 / Math.tan(fovRad / 2)) * 1.15;

  camera.position.set(center.x, targetY, center.z + distance);
  camera.lookAt(center.x, targetY, center.z);
  camera.updateProjectionMatrix();
}

function animateThree() {
  requestAnimationFrame(animateThree);
  const delta = clock.getDelta();

  if (currentVrm) {
    updateIdleMotion(currentVrm, delta);
    if (state === "speaking") {
      updateLipSync(currentVrm);
      updateHandGesture(currentVrm, delta);
    } else {
      resetMouth(currentVrm);
      resetHandGesture(currentVrm, delta);
    }
    currentVrm.update(delta);
  }

  renderer.render(threeScene, camera);
}

/* ========================================================================
   2) حركة طبيعية وهي واقفة (تنفس + رمش) عشان متحسّيش إنها "فريزة"
   ======================================================================== */

let blinkTimer = 2 + Math.random() * 2;

function updateIdleMotion(vrm, delta) {
  const t = clock.elapsedTime;
  if (vrm.scene) {
    vrm.scene.position.y = Math.sin(t * 1.1) * 0.006; // تنفس بسيط
  }

  blinkTimer -= delta;
  if (blinkTimer <= 0) {
    blinkTimer = 2.5 + Math.random() * 3;
    doBlink(vrm);
  }
}

function doBlink(vrm) {
  if (!vrm.expressionManager) return;
  const em = vrm.expressionManager;
  const dur = 120; // ms
  const start = performance.now();
  function step() {
    const elapsed = performance.now() - start;
    const p = Math.min(1, elapsed / dur);
    const v = p < 0.5 ? p * 2 : (1 - p) * 2;
    em.setValue("blink", v);
    if (p < 1) requestAnimationFrame(step);
    else em.setValue("blink", 0);
  }
  step();
}

/* ========================================================================
   3) Lip-sync: بنحلل ترددات الصوت الفعلي (مش scale بسيط) ونحوّلها
   لخليط من أشكال الفم القياسية في VRM (aa / ih / ou / ee / oh) حسب
   توزيع الطاقة بين الترددات المنخفضة والمتوسطة والعالية. الطريقة دي
   تقريبية (مش دقة صوتية-لغوية كاملة زي محاذاة الفونيمات)، لكنها أدق
   بكتير من مجرد فتح/قفل الفك بشكل واحد.
   ======================================================================== */

const MOUTH_SHAPES = ["aa", "ih", "ou", "ee", "oh"];
const smoothed = { aa: 0, ih: 0, ou: 0, ee: 0, oh: 0 };

function updateLipSync(vrm) {
  if (!vrm.expressionManager || !analyser) return;

  const data = new Uint8Array(analyser.frequencyBinCount);
  analyser.getByteFrequencyData(data);

  const n = data.length;
  const lowEnd = Math.floor(n * 0.15);
  const midEnd = Math.floor(n * 0.5);

  const avg = (from, to) => {
    let s = 0;
    for (let i = from; i < to; i++) s += data[i];
    return s / Math.max(1, to - from);
  };

  const low = avg(0, lowEnd);
  const mid = avg(lowEnd, midEnd);
  const high = avg(midEnd, n);

  const volume = (low + mid + high) / 3;
  const openness = Math.min(1, Math.max(0, (volume - 10) / 90));

  const total = low + mid + high + 1;
  const lowRatio = low / total;
  const midRatio = mid / total;
  const highRatio = high / total;

  // ترددات منخفضة غالبة → فم مفتوح واسع (aa)
  // ترددات متوسطة غالبة → فم مدور (oh/ou)
  // ترددات عالية غالبة → فم مشدود ضيق (ih/ee)
  const target = {
    aa: openness * lowRatio * 1.6,
    oh: openness * midRatio * 1.3,
    ou: openness * midRatio * 0.6,
    ih: openness * highRatio * 1.1,
    ee: openness * highRatio * 0.7,
  };

  for (const shape of MOUTH_SHAPES) {
    smoothed[shape] += (target[shape] - smoothed[shape]) * 0.35;
    vrm.expressionManager.setValue(shape, Math.min(1, Math.max(0, smoothed[shape])));
  }
}

function resetMouth(vrm) {
  if (!vrm.expressionManager) return;
  for (const shape of MOUTH_SHAPES) {
    if (smoothed[shape] > 0.001) {
      smoothed[shape] += (0 - smoothed[shape]) * 0.3;
      vrm.expressionManager.setValue(shape, smoothed[shape]);
    }
  }
}

/* ========================================================================
   3ب) حركة الإيدين وقت الكلام: مش hand-tracking أو gesture حقيقي مربوط
   بمعنى الكلام (ده محتاج موديل حركة منفصل)، لكن حركة تلقائية طبيعية
   (procedural) بتتزامن مع علو الصوت الفعلي وقت الكلام، فبتحس إنها
   بتتكلم بإيديها زي أي حد بيتكلم في مكالمة، مش واقفة فريزة.
   ======================================================================== */

const gestureSmoothed = { leftUpperArm: 0, rightUpperArm: 0, leftLowerArm: 0, rightLowerArm: 0 };

function updateHandGesture(vrm, delta) {
  if (!vrm.humanoid || !basePose || !analyser) return;

  const data = new Uint8Array(analyser.frequencyBinCount);
  analyser.getByteFrequencyData(data);
  let sum = 0;
  for (let i = 0; i < data.length; i++) sum += data[i];
  const volume = sum / data.length;
  const energy = Math.min(1, Math.max(0, (volume - 10) / 90));

  const t = clock.elapsedTime;
  // حركة إيد شمال ويمين بإيقاع مختلف شوية عشان متبقاش متطابقة زي
  // المرآة (ده اللي بيخليها تحس صناعية)، وكل ده بيتضخّم مع علو الصوت.
  const target = {
    rightUpperArm: Math.sin(t * 1.7) * 0.22 * energy,
    rightLowerArm: Math.sin(t * 2.3 + 0.6) * 0.28 * energy,
    leftUpperArm: Math.sin(t * 1.3 + 1.4) * 0.14 * energy,
    leftLowerArm: Math.sin(t * 1.9 + 2.1) * 0.18 * energy,
  };

  applyGesture(vrm, target, 0.12);
}

function resetHandGesture(vrm, delta) {
  if (!vrm.humanoid || !basePose) return;
  applyGesture(vrm, { leftUpperArm: 0, rightUpperArm: 0, leftLowerArm: 0, rightLowerArm: 0 }, 0.08);
}

function applyGesture(vrm, target, lerpFactor) {
  for (const name of Object.keys(target)) {
    gestureSmoothed[name] += (target[name] - gestureSmoothed[name]) * lerpFactor;
    const bone = vrm.humanoid.getNormalizedBoneNode(name);
    if (bone) bone.rotation.z = basePose[name] + gestureSmoothed[name];
  }
}

/* ========================================================================
   4) نفس منطق التسجيل والإرسال اللي كان موجود قبل كده، غيّرنا فيه بس
   الجزء اللي بيتحكم في حركة الفم عشان يشتغل على الأفتار الجديد.
   ======================================================================== */

let audioCtx = null;
let analyser = null;
let sourceNode = null;

function ensureAudioGraph() {
  if (audioCtx) return;
  audioCtx = new (window.AudioContext || window.webkitAudioContext)();
  sourceNode = audioCtx.createMediaElementSource(player);
  analyser = audioCtx.createAnalyser();
  analyser.fftSize = 256;
  sourceNode.connect(analyser);
  analyser.connect(audioCtx.destination);
}

function pickMimeType() {
  const candidates = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/webm"];
  for (const type of candidates) {
    if (MediaRecorder.isTypeSupported(type)) return type;
  }
  return "";
}

function setState(next, statusText) {
  state = next;
  scene.dataset.state = next;
  if (statusText !== undefined) statusEl.textContent = statusText;
}

async function startListening() {
  ensureAudioGraph();
  if (audioCtx.state === "suspended") audioCtx.resume();

  try {
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
        channelCount: 1,
      },
    });

    audioChunks = [];
    const mimeType = pickMimeType();
    mediaRecorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream);

    mediaRecorder.ondataavailable = (e) => {
      if (e.data.size > 0) audioChunks.push(e.data);
    };

    mediaRecorder.onstop = async () => {
      stream.getTracks().forEach((t) => t.stop());
      const audioBlob = new Blob(audioChunks, { type: mediaRecorder.mimeType || "audio/webm" });
      await sendToAgent(audioBlob);
    };

    mediaRecorder.start();
    setState("listening", "قولي اللي عايزاه... بسمعك");
    talkBtnText.textContent = "إنهاء المكالمة";
    talkBtn.classList.add("danger-hover");
  } catch (err) {
    console.error(err);
    setState("idle", "محتاج إذن المايكروفون عشان يشتغل المشروع");
  }
}

function stopListening() {
  if (mediaRecorder && mediaRecorder.state !== "inactive") {
    mediaRecorder.stop();
  }
  talkBtn.disabled = true;
  setState("thinking", "بفكر في الرد...");
  talkBtnText.textContent = "بفكر...";
}

async function sendToAgent(audioBlob) {
  try {
    const formData = new FormData();
    formData.append("audio", audioBlob, "input.webm");

    const res = await fetch("/api/chat", { method: "POST", body: formData });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `السيرفر رجع خطأ (${res.status})`);
    }
    const data = await res.json();

    setState("speaking", "بتتكلم...");
    talkBtnText.textContent = "بتتكلم...";

    player.src = "data:audio/mp3;base64," + data.audio_base64;
    player.hidden = false;

    ensureAudioGraph();
    player.onplay = () => {
      if (audioCtx.state === "suspended") audioCtx.resume();
    };
    player.onended = () => resetToIdle();
    player.onerror = () => resetToIdle();
    await player.play();
  } catch (err) {
    console.error(err);
    setState("idle", err.message || "حصل خطأ، جرب تاني");
    resetButton();
  }
}

function resetToIdle() {
  setState("idle", "اضغط على الزرار وابدأ الكلام");
  resetButton();
}

function resetButton() {
  talkBtn.disabled = false;
  talkBtn.classList.remove("danger-hover");
  talkBtnText.textContent = "ابدأ الكلام";
}

talkBtn.addEventListener("click", () => {
  if (state === "idle") {
    startListening();
  } else if (state === "listening") {
    stopListening();
  }
});

// فحص سريع وقت التحميل: لو المفاتيح مش متظبطة، نقول للمستخدم بوضوح
// بدل ما يكتشف بس لما يضغط الزرار ويحصل خطأ غامض.
async function checkHealthOnLoad() {
  try {
    const res = await fetch("/health");
    const data = await res.json();
    if (!data.google_api_key_set || !data.groq_api_key_set) {
      setState("idle", "المفاتيح ناقصة في ملف .env، شوف الـ README");
      talkBtn.disabled = true;
    }
  } catch (err) {
    // لو /health نفسه فشل، السيرفر أصلًا مش شغال، سيبه على رسالة البداية
  }
}

/* ========================================================================
   5) البدء الفعلي
   ======================================================================== */

async function boot() {
  initThree();
  animateThree();
  setState("idle", "بتحمّل الأفتار...");
  talkBtn.disabled = true;

  try {
    currentVrm = await loadVrm();
    setState("idle", "اضغط على الزرار وابدأ الكلام");
    talkBtn.disabled = false;
    checkHealthOnLoad();
  } catch (err) {
    console.error(err);
    setState(
      "idle",
      "مقدرتش أحمّل ملف الأفتار (avatar.vrm). تأكد إنه موجود في app/static/ زي ما موضح في الـ README"
    );
  }
}

boot();