const $ = (id) => document.getElementById(id);
let latest = null;
let graphVisible = true;
let graphSeconds = 60;
let cameraMirrored = localStorage.getItem("careCameraMirrored") !== "false";
let cameraZoom = Math.max(1, Math.min(2, Number(localStorage.getItem("careCameraZoom")) || 1));
let adminPin = "";
let adminSubmitHandler = null;
let refreshRunning = false;
let videoEnabled = true;
let frameLoading = false;
let frameTimer = null;
const FRAME_DELAY_MS = 125;  // 최대 8 FPS. 느린 브라우저는 완료 후 다음 장을 받아 밀린 프레임이 쌓이지 않음
const emotionKo = {
  happy: "기쁨", sad: "슬픔", angry: "화남", surprised: "놀람",
  neutral: "평온", unknown: "판단 중"
};
const poseKo = {
  NORMAL: "정상", CHECKING: "자세 확인 중", LYING: "누워 있음",
  "FALL SUSPECT": "낙상 의심", SUSPECT: "낙상 의심", FALL: "낙상 감지",
  "NO PERSON": "사람 없음", DISABLED: "비활성", ERROR: "오류"
};

function poseClass(state) {
  return {
    NORMAL: "normal", CHECKING: "checking", LYING: "lying",
    "FALL SUSPECT": "fall", SUSPECT: "suspect", FALL: "fall",
    "NO PERSON": "no-person", ERROR: "error"
  }[state] || "disabled";
}

function text(id, value, fallback = "--") {
  $(id).textContent = value === null || value === undefined || value === "" ? fallback : value;
}
function number(value) {
  return Number.isFinite(value) ? value.toFixed(2) : "--";
}
function service(id, online) {
  $(id).classList.toggle("online", Boolean(online));
}

function applyCameraView() {
  const image = document.querySelector("#videoWrap img");
  image.style.transform = `scale(${cameraZoom}) scaleX(${cameraMirrored ? -1 : 1})`;
  $("mirrorBtn").textContent = cameraMirrored ? "거울 모드" : "원본 방향";
  $("mirrorBtn").classList.toggle("active", cameraMirrored);
  $("mirrorBtn").setAttribute("aria-pressed", String(cameraMirrored));
  $("zoomLabel").textContent = `${Math.round(cameraZoom * 100)}%`;
  localStorage.setItem("careCameraMirrored", String(cameraMirrored));
  localStorage.setItem("careCameraZoom", String(cameraZoom));
}

async function refresh() {
  if (refreshRunning) return;
  refreshRunning = true;
  try {
    const response = await fetch("/api/state", {cache: "no-store"});
    latest = await response.json();
    render(latest);
    startVideoFrames();
  } catch (_) {
    text("micStatus", "대시보드 연결 끊김");
    ["qwenDot", "kananaDot", "typecastDot", "micDot"].forEach(id => service(id, false));
  } finally {
    refreshRunning = false;
  }
}

function scheduleFrame(delay = FRAME_DELAY_MS) {
  if (frameTimer !== null) clearTimeout(frameTimer);
  frameTimer = setTimeout(loadNextFrame, delay);
}

function loadNextFrame() {
  frameTimer = null;
  if (!videoEnabled || document.hidden || frameLoading) return;
  const image = $("cameraFeed");
  frameLoading = true;
  const finish = (delay) => {
    image.onload = null;
    image.onerror = null;
    frameLoading = false;
    if (videoEnabled && !document.hidden) scheduleFrame(delay);
  };
  image.onload = () => finish(FRAME_DELAY_MS);
  image.onerror = () => finish(500);
  image.src = `/frame.jpg?t=${Date.now()}`;
}

function stopVideoFrames() {
  if (frameTimer !== null) clearTimeout(frameTimer);
  frameTimer = null;
  const image = $("cameraFeed");
  image.onload = null;
  image.onerror = null;
  image.removeAttribute("src");
  frameLoading = false;
}

function startVideoFrames() {
  if (latest?.video_available && videoEnabled && !document.hidden && !frameLoading && frameTimer === null) loadNextFrame();
}

function render(data) {
  $("videoBtn").disabled = !data.video_available;
  $("videoWrap").classList.toggle("hidden", !data.video_available || !videoEnabled);
  const known = Boolean(data.user_id);
  text("userName", known ? data.user_name : data.identity_state);
  text("userId", known ? data.user_id : "ID 없음");
  text("userAvatar", known ? (data.user_name || data.user_id).slice(0, 1) : "?");
  text("overlayUser", known ? `${data.user_id} · ${data.user_name}` : data.identity_state);
  text("similarity", Number.isFinite(data.similarity) ? `유사도 ${data.similarity.toFixed(3)}` : "유사도 --");
  $("similarityBar").style.width = `${Math.max(0, Math.min(100, (data.similarity || 0) * 100))}%`;

  const currentEmotion = data.face_emotion || emotionKo[data.vlm_emotion] || data.vlm_emotion || "판단 중";
  const emotionTrend = String(data.emotion_state || "판단 중").replace(/^평소 대비\s*/, "");
  const changeText = Number.isFinite(data.delta)
    ? `평소 대비 ${emotionTrend} ${data.delta >= 0 ? "+" : ""}${data.delta.toFixed(2)}`
    : `표정 변화: ${emotionTrend}`;
  text("emotionState", changeText);
  text("overlayEmotion", `${currentEmotion} · ${emotionTrend}`);
  text("emotionValue", currentEmotion);
  text("valence", number(data.valence));
  text("base", number(data.base));
  text("avg", number(data.avg));
  text("delta", number(data.delta));

  const pose = data.pose || {};
  const poseState = pose.state || "DISABLED";
  const poseLabel = poseKo[poseState] || poseState;
  const poseAvailable = Boolean(pose.available);
  const people = Number.isFinite(pose.people) ? `${pose.people}명` : "--명";
  const poseFps = Number.isFinite(pose.fps) ? `${pose.fps.toFixed(1)} FPS` : "-- FPS";
  const poseMs = Number.isFinite(pose.inference_ms) ? `${pose.inference_ms.toFixed(1)} ms` : "-- ms";
  const poseStateElement = $("poseState");
  poseStateElement.textContent = poseAvailable ? poseLabel : `Pose ${poseLabel}`;
  poseStateElement.className = `pose-state ${poseClass(poseState)}`;
  const overlayPose = $("overlayPose");
  overlayPose.textContent = poseAvailable
    ? `낙상: ${poseLabel} · ${people} · ${poseFps} · TRT ${poseMs}`
    : `낙상 감지: ${poseLabel}`;
  overlayPose.className = `overlay-pose ${poseClass(poseState)}`;

  text("micStatus", data.mic_status);
  text("userText", data.user_text, "아직 인식된 문장이 없습니다.");
  text("aiText", data.ai_text, "아직 생성된 답변이 없습니다.");
  text("fallStatus", data.fall_status, "");
  $("fallStatus").classList.toggle("hidden", !data.fall_status);
  service("qwenDot", data.services.qwen);
  service("kananaDot", data.services.kanana);
  service("typecastDot", data.services.typecast);
  service("micDot", data.mic_status !== "오류");
  const allReady = data.services.qwen && data.services.kanana && data.services.typecast && data.mic_status !== "오류";
  text("overallStatus", allReady ? "모든 시스템 정상" : "일부 시스템 확인 필요");
  $("overallStatus").classList.toggle("warning", !allReady);
  $("conversationBtn").textContent = data.conversation_enabled ? "대화 일시정지" : "대화 재개";
  const registration = data.registration || {};
  const showRegistration = registration.active || registration.message;
  $("adminStatus").classList.toggle("hidden", !showRegistration);
  if (showRegistration) {
    text("adminStatusText", registration.message || "얼굴 등록 준비 중");
    const percent = registration.total ? registration.progress / registration.total * 100 : 0;
    $("adminProgress").style.width = `${Math.max(0, Math.min(100, percent))}%`;
  }
  drawGraph(data.emotion_history || [], data.user_id);
}

async function postAdminAction(action, payload) {
  const response = await fetch("/api/control", {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({...payload, action})
  });
  const data = await response.json();
  if (!response.ok || !data.ok) {
    if (response.status === 403) adminPin = "";
    throw new Error(data.error || "관리자 기능을 실행하지 못했습니다.");
  }
  return data.result;
}

async function adminRequest(action, payload = {}, pin) {
  if (pin === undefined) {
    if (!latest?.admin_available) throw new Error("Orin 대시보드의 얼굴 신규 등록에서 관리자 PIN을 먼저 설정해 주세요.");
    pin = adminPin || window.prompt("관리자 PIN을 입력해 주세요.") || "";
  }
  if (!pin) throw new Error("관리자 PIN을 입력해 주세요.");
  const result = await postAdminAction(action, {...payload, pin});
  adminPin = pin;
  return result;
}

function openAdminModal(title, html, submitText, onSubmit) {
  text("adminModalTitle", title);
  $("adminModalContent").innerHTML = html;
  $("adminModalError").classList.add("hidden");
  $("adminModalSubmit").classList.remove("hidden");
  text("adminModalSubmit", submitText || "적용");
  adminSubmitHandler = onSubmit;
  $("adminModal").classList.remove("hidden");
}
function closeAdminModal() {
  $("adminModal").classList.add("hidden");
  $("adminModalContent").innerHTML = "";
  adminSubmitHandler = null;
}
function adminError(error) {
  text("adminModalError", error.message || String(error));
  $("adminModalError").classList.remove("hidden");
}

function drawGraph(history, userId) {
  if (!graphVisible) return;
  const canvas = $("emotionGraph");
  const ratio = window.devicePixelRatio || 1;
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;
  if (canvas.width !== width * ratio || canvas.height !== height * ratio) {
    canvas.width = width * ratio; canvas.height = height * ratio;
  }
  const ctx = canvas.getContext("2d");
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  ctx.clearRect(0, 0, width, height);
  const pad = {left: 48, right: 18, top: 18, bottom: 30};
  const w = width - pad.left - pad.right;
  const h = height - pad.top - pad.bottom;
  ctx.strokeStyle = "#dce9e7"; ctx.lineWidth = 1;
  ctx.fillStyle = "#71868d"; ctx.font = "14px sans-serif";
  [-1, -.5, 0, .5, 1].forEach(v => {
    const y = pad.top + (1 - (v + 1) / 2) * h;
    ctx.beginPath(); ctx.moveTo(pad.left, y); ctx.lineTo(width - pad.right, y); ctx.stroke();
    ctx.fillText(v.toFixed(1), 8, y + 5);
  });
  const now = Date.now() / 1000;
  const points = history.filter(p => (!userId || p.user_id === userId) && now - p.t <= graphSeconds);
  function line(key, color) {
    ctx.strokeStyle = color; ctx.lineWidth = 2.5; ctx.beginPath(); let started = false;
    points.forEach(p => {
      if (!Number.isFinite(p[key])) return;
      const x = pad.left + Math.max(0, 1 - (now - p.t) / graphSeconds) * w;
      const y = pad.top + (1 - (Math.max(-1, Math.min(1, p[key])) + 1) / 2) * h;
      if (!started) { ctx.moveTo(x, y); started = true; } else ctx.lineTo(x, y);
    });
    ctx.stroke();
  }
  line("valence", "#44e3ba"); line("avg", "#52a8ff");
  ctx.fillStyle = "#71868d";
  ctx.fillText(`${graphSeconds / 60}분 전`, pad.left, height - 8);
  ctx.fillText("현재", width - 48, height - 8);
}

$("videoBtn").onclick = () => {
  videoEnabled = !videoEnabled;
  $("videoWrap").classList.toggle("hidden", !videoEnabled);
  $("videoBtn").textContent = videoEnabled ? "영상 숨기기" : "영상 보기";
  if (videoEnabled) startVideoFrames(); else stopVideoFrames();
};
$("mirrorBtn").onclick = () => { cameraMirrored = !cameraMirrored; applyCameraView(); };
$("zoomOutBtn").onclick = () => { cameraZoom = Math.max(1, Math.round((cameraZoom - .1) * 10) / 10); applyCameraView(); };
$("zoomInBtn").onclick = () => { cameraZoom = Math.min(2, Math.round((cameraZoom + .1) * 10) / 10); applyCameraView(); };
$("zoomLabel").onclick = () => { cameraZoom = 1; applyCameraView(); };
$("graphBtn").onclick = () => {
  graphVisible = !graphVisible;
  $("emotionGraph").classList.toggle("hidden", !graphVisible);
  $("graphBtn").textContent = graphVisible ? "그래프 숨기기" : "그래프 보기";
  if (graphVisible && latest) drawGraph(latest.emotion_history || [], latest.user_id);
};
document.querySelectorAll(".range").forEach(button => {
  button.onclick = () => {
    graphSeconds = Number(button.dataset.seconds);
    document.querySelectorAll(".range").forEach(item => item.classList.toggle("active", item === button));
    text("rangeLabel", `최근 ${graphSeconds / 60}분`);
    if (latest) drawGraph(latest.emotion_history || [], latest.user_id);
  };
});
$("fullscreenBtn").onclick = () => document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen();
$("conversationBtn").onclick = async () => {
  if (!latest) return;
  try {
    await adminRequest("conversation", {enabled: !latest.conversation_enabled});
    refresh();
  } catch (error) {
    window.alert(error.message);
  }
};
$("memoryBtn").onclick = async () => {
  $("memoryModal").classList.remove("hidden");
  if (!latest || !latest.user_id) {
    text("memoryTitle", "사용자 기억");
    text("memoryContent", "등록 사용자를 확인한 뒤 이용해 주세요.");
    return;
  }
  text("memoryTitle", `${latest.user_name || latest.user_id}님의 기억`);
  text("memoryContent", "기억을 불러오는 중입니다.");
  try {
    const memory = await adminRequest("read_memory", {user_id: latest.user_id});
    text("memoryContent", memory, "저장된 기억이 없습니다.");
  } catch (error) {
    text("memoryContent", error.message);
  }
};
function closeMemory() { $("memoryModal").classList.add("hidden"); }
$("memoryCloseBtn").onclick = closeMemory;
$("memoryDoneBtn").onclick = closeMemory;
$("memoryModal").onclick = (event) => { if (event.target === $("memoryModal")) closeMemory(); };

$("adminModalClose").onclick = closeAdminModal;
$("adminModalCancel").onclick = closeAdminModal;
$("adminModal").onclick = event => { if (event.target === $("adminModal")) closeAdminModal(); };
$("adminModalSubmit").onclick = async () => {
  if (!adminSubmitHandler) return;
  $("adminModalSubmit").disabled = true;
  try { await adminSubmitHandler(); }
  catch (error) { adminError(error); }
  finally { $("adminModalSubmit").disabled = false; }
};

function openFaceRegistration() {
  openAdminModal(
    "얼굴 신규 등록",
    `<div class="form-field"><label for="newUserId">사용자 ID</label><input id="newUserId" placeholder="예: user_003"></div>
     <div class="form-field"><label for="newUserName">표시 이름</label><input id="newUserName" placeholder="예: 사용자3"></div>
     <div class="form-field"><label for="faceAdminPin">관리자 PIN</label><input id="faceAdminPin" type="password" autocomplete="off"></div>
     <p class="privacy-note">등록을 시작하면 대화가 일시정지되고 얼굴 특징 15개만 저장합니다.</p>`,
    "등록 시작",
    async () => {
      await adminRequest("register_face", {
        user_id: $("newUserId").value.trim(), name: $("newUserName").value.trim(), samples: 15
      }, $("faceAdminPin").value);
      closeAdminModal();
      await refresh();
    });
}

$("registerFaceBtn").onclick = () => {
  if (latest?.admin_available) return openFaceRegistration();
  if (!latest?.admin_setup_available) {
    return openAdminModal("관리자 PIN 설정",
      "<p>Orin에서 <code>http://127.0.0.1:8090</code>을 열고 얼굴 신규 등록을 누르면 PIN을 처음 설정할 수 있어요.</p>",
      "확인", closeAdminModal);
  }
  openAdminModal(
    "관리자 PIN 처음 설정",
    `<p class="privacy-note">앞으로 얼굴을 등록할 때 사용할 숫자 6~12자리를 정해 주세요.</p>
     <div class="form-field"><label for="newAdminPin">새 PIN</label><input id="newAdminPin" type="password" inputmode="numeric" autocomplete="off" maxlength="12"></div>
     <div class="form-field"><label for="confirmAdminPin">PIN 확인</label><input id="confirmAdminPin" type="password" inputmode="numeric" autocomplete="off" maxlength="12"></div>`,
    "PIN 저장",
    async () => {
      const pin = $("newAdminPin").value;
      if (!/^[0-9]{6,12}$/.test(pin)) throw new Error("숫자 6~12자리로 입력해 주세요.");
      if (pin !== $("confirmAdminPin").value) throw new Error("새 PIN과 확인 PIN이 일치하지 않아요.");
      await postAdminAction("setup_admin_pin", {pin});
      if (!$("adminModal").classList.contains("hidden")) openFaceRegistration();
      await refresh();
    });
  $("newAdminPin").focus();
};

$("renameUserBtn").onclick = () => {
  if (!latest || !latest.user_id) {
    return openAdminModal("사용자 이름 변경", "<p>등록된 사용자를 먼저 카메라에서 확인해 주세요.</p>", "확인", async () => closeAdminModal());
  }
  openAdminModal("사용자 이름 변경",
    `<p class="muted">${latest.user_id}의 얼굴 특징은 그대로 유지됩니다.</p>
     <div class="form-field"><label for="renameValue">새 이름</label><input id="renameValue" maxlength="30"></div>`,
    "이름 변경",
    async () => {
      const result = await adminRequest("rename_user", {user_id: latest.user_id, name: $("renameValue").value.trim()});
      closeAdminModal(); await refresh(); return result;
    });
  $("renameValue").value = latest.user_name || "";
};

async function openMemoryDelete() {
  if (!latest || !latest.user_id) {
    return openAdminModal("잘못된 기억 삭제", "<p>등록된 사용자를 먼저 카메라에서 확인해 주세요.</p>", "확인", async () => closeAdminModal());
  }
  openAdminModal("잘못된 기억 삭제", "<p>기억을 불러오는 중입니다.</p>", "닫기", async () => closeAdminModal());
  try {
    const items = await adminRequest("memory_items", {user_id: latest.user_id});
    const content = $("adminModalContent"); content.innerHTML = "";
    if (!items.length) { content.innerHTML = "<p>저장된 기억이 없습니다.</p>"; return; }
    items.forEach(item => {
      const row = document.createElement("div"); row.className = "memory-item";
      const info = document.createElement("div");
      const label = document.createElement("p"); label.textContent = item.label;
      const said = document.createElement("small"); said.textContent = item.said ? `기록 근거: ${item.said}` : "";
      info.append(label, said);
      const button = document.createElement("button"); button.className = "danger"; button.textContent = "삭제";
      button.onclick = async () => {
        if (!window.confirm(`이 기억을 휴지통으로 옮길까요?\n${item.label}`)) return;
        try {
          await adminRequest("delete_memory", {user_id: latest.user_id, table: item.table, id: item.id});
          await openMemoryDelete();
        } catch (error) { adminError(error); }
      };
      row.append(info, button); content.append(row);
    });
  } catch (error) { adminError(error); }
}
$("deleteMemoryBtn").onclick = openMemoryDelete;

$("soundSettingsBtn").onclick = () => {
  openAdminModal("음량·말하기 속도",
    `<div class="form-field"><label for="volumeValue">음량 <strong id="volumeText">80%</strong></label><input id="volumeValue" type="range" min="0" max="100" value="80"></div>
     <div class="form-field"><label for="tempoValue">말하기 속도 <strong id="tempoText">0.95</strong></label><input id="tempoValue" type="range" min="0.7" max="1.2" step="0.05" value="0.95"></div>`,
    "설정 적용",
    async () => {
      await adminRequest("settings", {volume: Number($("volumeValue").value), tempo: Number($("tempoValue").value)});
      closeAdminModal();
    });
  $("volumeValue").oninput = () => text("volumeText", `${$("volumeValue").value}%`);
  $("tempoValue").oninput = () => text("tempoText", Number($("tempoValue").value).toFixed(2));
};

document.addEventListener("keydown", event => {
  if (event.key === "Escape") { closeMemory(); closeAdminModal(); }
});
document.addEventListener("visibilitychange", () => {
  if (document.hidden) stopVideoFrames(); else startVideoFrames();
});

setInterval(() => text("clock", new Date().toLocaleTimeString("ko-KR", {hour: "2-digit", minute: "2-digit", second: "2-digit"})), 1000);
setInterval(refresh, 1000);
applyCameraView();
startVideoFrames();
refresh();
