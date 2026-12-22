"use strict";

const MAX_POINTS = 180;
const accHistory = [];
const rmsHistory = [];
const adcHistory = [];
const recordedRows = [];

let isRecording = false;
let isPaused = false;
let mziView = "net";
let selectedMzi = 0;
let mziHitBoxes = [];
let lastData = null;

// DOM references
const connLed = document.getElementById("connLed");
const modeBadge = document.getElementById("modeBadge");
const nodeFpga = document.getElementById("nodeFpga");
const nodeEsp = document.getElementById("nodeEsp");
const fpgaStageSub = document.getElementById("fpgaStageSub");
const espStageSub = document.getElementById("espStageSub");

const spsaBtn = document.getElementById("spsaBtn");
const spsaStateText = document.getElementById("spsaStateText");
const lutToggle = document.getElementById("lutToggle");
const driftSlider = document.getElementById("driftSlider");
const driftVal = document.getElementById("driftVal");
const xtalkSlider = document.getElementById("xtalkSlider");
const xtalkVal = document.getElementById("xtalkVal");
const lrSlider = document.getElementById("lrSlider");
const lrVal = document.getElementById("lrVal");
const shockBtn = document.getElementById("shockBtn");
const resetBtn = document.getElementById("resetBtn");
const recordBtn = document.getElementById("recordBtn");
const pauseBtn = document.getElementById("pauseBtn");
const exportCsvBtn = document.getElementById("exportCsvBtn");
const snapBtn = document.getElementById("snapBtn");
const faultMziBtn = document.getElementById("faultMziBtn");

const kpiAcc = document.getElementById("kpiAcc");
const kpiAccDelta = document.getElementById("kpiAccDelta");
const kpiRms = document.getElementById("kpiRms");
const lockPill = document.getElementById("lockPill");
const kpiSpsaSteps = document.getElementById("kpiSpsaSteps");
const kpiRtt = document.getElementById("kpiRtt");
const kpiCrc = document.getElementById("kpiCrc");
const kpiSeq = document.getElementById("kpiSeq");
const kpiAdc = document.getElementById("kpiAdc");
const kpiCounts = document.getElementById("kpiCounts");
const powerFill = document.getElementById("powerFill");
const predBadge = document.getElementById("predBadge");
const lutCursorMeta = document.getElementById("lutCursorMeta");
const scopeStats = document.getElementById("scopeStats");
const pktMeta = document.getElementById("pktMeta");
const hexGrid = document.getElementById("hexGrid");
const eventLog = document.getElementById("eventLog");

const accCanvas = document.getElementById("accCanvas");
const mziCanvas = document.getElementById("mziCanvas");
const lutCanvas = document.getElementById("lutCanvas");
const adcCanvas = document.getElementById("adcCanvas");

// Pre-build 64 hex cells for zero-DOM-churn updates
const hexCells = [];
for (let i = 0; i < 64; i++) {
  const el = document.createElement("span");
  el.className = "hex-byte";
  if (i < 2) el.classList.add("hx-sync");
  else if (i < 4) el.classList.add("hx-hdr");
  else if (i < 32) el.classList.add("hx-th");
  else if (i < 60) el.classList.add("hx-ph");
  else el.classList.add("hx-crc");
  el.textContent = "00";
  hexGrid.appendChild(el);
  hexCells.push(el);
}

// WebSocket connection with automatic reconnect
let ws = null;
function connectWs() {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  ws = new WebSocket(`${proto}//${location.host}/ws`);

  ws.addEventListener("open", () => {
    connLed.classList.remove("offline");
  });

  ws.addEventListener("close", () => {
    connLed.classList.add("offline");
    setTimeout(connectWs, 1200);
  });

  ws.addEventListener("message", (evt) => {
    const msg = JSON.parse(evt.data);
    if (msg.type === "event") {
      appendLog(msg.ts, msg.message);
    } else if (msg.type === "telemetry") {
      onTelemetry(msg);
    }
  });
}

function sendControl(payload) {
  if (ws && ws.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify(payload));
  } else {
    fetch("/api/control", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }).catch(() => {});
  }
}

function appendLog(ts, text) {
  const li = document.createElement("li");
  const t = new Date(ts).toLocaleTimeString("en-GB", { hour12: false });
  li.textContent = `[${t}] ${text}`;
  eventLog.prepend(li);
  while (eventLog.children.length > 24) {
    eventLog.removeChild(eventLog.lastChild);
  }
}

// HiDPI canvas helper for razor-sharp rendering on retina/4K monitors
function prepCanvas(canvas) {
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const rect = canvas.getBoundingClientRect();
  const w = Math.max(200, Math.floor(rect.width));
  const h = Math.max(120, Math.floor(rect.height));
  if (canvas.width !== w * dpr || canvas.height !== h * dpr) {
    canvas.width = w * dpr;
    canvas.height = h * dpr;
  }
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  return { ctx, w, h };
}

// Control event handlers
spsaBtn.addEventListener("click", () => {
  const next = !(lastData && lastData.spsaEnabled);
  sendControl({ spsaEnabled: next });
});

lutToggle.addEventListener("click", () => {
  const next = !(lastData && lastData.lutEnabled);
  sendControl({ lutEnabled: next });
});

driftSlider.addEventListener("input", () => {
  const v = parseFloat(driftSlider.value);
  driftVal.textContent = `${v.toFixed(2)} rad`;
  sendControl({ driftStd: v });
});

xtalkSlider.addEventListener("input", () => {
  const v = parseFloat(xtalkSlider.value);
  xtalkVal.textContent = v.toFixed(3);
  sendControl({ crosstalkAlpha: v });
});

lrSlider.addEventListener("input", () => {
  const v = parseFloat(lrSlider.value);
  lrVal.textContent = v.toFixed(2);
  sendControl({ spsaLr: v });
});

shockBtn.addEventListener("click", () => sendControl({ action: "shock" }));
resetBtn.addEventListener("click", () => sendControl({ action: "reset" }));

pauseBtn.addEventListener("click", () => {
  isPaused = !isPaused;
  pauseBtn.textContent = isPaused ? "Resume" : "Pause";
  sendControl({ paused: isPaused });
});

recordBtn.addEventListener("click", () => {
  isRecording = !isRecording;
  recordBtn.classList.toggle("recording", isRecording);
  recordBtn.textContent = isRecording ? "Stop Rec" : "Rec CSV";
  appendLog(Date.now(), isRecording ? "Started CSV telemetry capture" : `Stopped CSV capture (${recordedRows.length} rows)`);
});

exportCsvBtn.addEventListener("click", () => {
  if (!recordedRows.length) return;
  const header = "timestamp_ms,mode,drift_std_rad,crosstalk_alpha,spsa_enabled,lut_enabled,accuracy_pct,rms_residual_rad,rtt_ms,adc_volts,seq_id\n";
  const body = recordedRows.map((r) => r.join(",")).join("\n");
  const blob = new Blob([header + body], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `photonic_hil_session_${Date.now()}.csv`;
  a.click();
  URL.revokeObjectURL(url);
});

snapBtn.addEventListener("click", () => {
  const a = document.createElement("a");
  a.href = accCanvas.toDataURL("image/png");
  a.download = `photonic_hil_trace_${Date.now()}.png`;
  a.click();
});

document.querySelectorAll(".preset-btn").forEach((btn) => {
  btn.addEventListener("click", () => sendControl({ preset: btn.dataset.preset }));
});

document.querySelectorAll(".seg-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".seg-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    mziView = btn.dataset.view;
    if (lastData) drawMziSchematic(lastData);
  });
});

mziCanvas.addEventListener("click", (evt) => {
  const rect = mziCanvas.getBoundingClientRect();
  const mx = evt.clientX - rect.left;
  const my = evt.clientY - rect.top;
  for (const box of mziHitBoxes) {
    if (mx >= box.x && mx <= box.x + box.w && my >= box.y && my <= box.y + box.h) {
      selectedMzi = box.idx;
      if (lastData) {
        updateMziInspector(lastData);
        drawMziSchematic(lastData);
      }
      break;
    }
  }
});

faultMziBtn.addEventListener("click", () => {
  sendControl({ action: "faultMzi", mziIndex: selectedMzi });
});

function syncControlVisuals(d) {
  spsaBtn.classList.toggle("engaged", d.spsaEnabled);
  spsaBtn.setAttribute("aria-pressed", String(d.spsaEnabled));
  spsaStateText.textContent = d.spsaEnabled ? "ENGAGED" : "OFF";

  lutToggle.classList.toggle("on", d.lutEnabled);
  lutToggle.setAttribute("aria-pressed", String(d.lutEnabled));
  lutToggle.textContent = d.lutEnabled ? "ON" : "BYPASS";

  driftSlider.value = d.driftStd;
  driftVal.textContent = `${d.driftStd.toFixed(2)} rad`;
  xtalkSlider.value = d.crosstalkAlpha;
  xtalkVal.textContent = d.crosstalkAlpha.toFixed(3);
  lrSlider.value = d.spsaLr;
  lrVal.textContent = d.spsaLr.toFixed(2);

  nodeFpga.className = `pipe-node ${d.lutEnabled ? "active" : "warn"}`;
  fpgaStageSub.textContent = d.lutEnabled ? "BRAM Inv-Cos LUT + INT8 ReLU" : "LUT BYPASSED (Raw cos^2)";
  nodeEsp.className = `pipe-node ${d.spsaEnabled ? "active" : ""}`;
  espStageSub.textContent = d.spsaEnabled ? `INT8 Readout | SPSA Step #${d.spsaStep}` : "INT8 Readout | SPSA Standby";
}

function updateMziInspector(d) {
  // Compute layer and port pair for selectedMzi
  let idx = 0;
  let layer = 0;
  let p0 = 0;
  for (let l = 0; l < 8; l++) {
    const start = l % 2 === 0 ? 0 : 1;
    for (let p = start; p < 7; p += 2) {
      if (idx === selectedMzi) {
        layer = l;
        p0 = p;
      }
      idx++;
    }
  }
  const th = d.nominalTheta[selectedMzi] || 0;
  const ph = d.nominalPhi[selectedMzi] || 0;
  const dr = d.thermalDrift[selectedMzi] || 0;
  const bi = d.spsaBias[selectedMzi] || 0;
  const net = dr + bi;
  const q6 = Math.round((th / Math.PI) * 63);
  const hasFault = (d.faultOffsets[selectedMzi] || 0) > 0;

  document.getElementById("inspTitle").textContent = `MZI M${selectedMzi}${hasFault ? " [FAULT]" : ""}`;
  document.getElementById("inspLayer").textContent = `Layer L${layer} \u00B7 Ports (W${p0}, W${p0 + 1})`;
  document.getElementById("inspTheta").textContent = `${th.toFixed(3)} rad`;
  document.getElementById("inspPhi").textContent = `${ph.toFixed(3)} rad`;
  document.getElementById("inspQ6").textContent = `${q6} / 63`;
  document.getElementById("inspDrift").textContent = `${dr >= 0 ? "+" : ""}${dr.toFixed(3)} rad`;
  document.getElementById("inspBias").textContent = `${bi >= 0 ? "+" : ""}${bi.toFixed(3)} rad`;
  document.getElementById("inspNet").textContent = `${net >= 0 ? "+" : ""}${net.toFixed(3)} rad`;
  faultMziBtn.textContent = hasFault ? `Clear Fault on M${selectedMzi}` : `Inject Fault on M${selectedMzi} (+0.55 rad)`;
}

function drawAccuracyChart() {
  const { ctx, w, h } = prepCanvas(accCanvas);
  const pad = { l: 44, r: 16, t: 16, b: 22 };
  const pw = w - pad.l - pad.r;
  const ph = h - pad.t - pad.b;

  ctx.clearRect(0, 0, w, h);

  // Grid
  ctx.strokeStyle = "#162030";
  ctx.lineWidth = 1;
  ctx.fillStyle = "#6c7f99";
  ctx.font = "11px 'IBM Plex Mono', monospace";
  const yTicks = [100, 80, 60, 40, 20];
  yTicks.forEach((val) => {
    const y = pad.t + ((100 - val) / 80) * ph;
    ctx.beginPath();
    ctx.moveTo(pad.l, y);
    ctx.lineTo(w - pad.r, y);
    ctx.stroke();
    ctx.fillText(`${val}%`, 6, y + 4);
  });

  // Week 1 Clean & Failure Reference Lines
  const drawRef = (pct, color, label) => {
    const y = pad.t + ((100 - pct) / 80) * ph;
    ctx.save();
    ctx.setLineDash([4, 4]);
    ctx.strokeStyle = color;
    ctx.beginPath();
    ctx.moveTo(pad.l, y);
    ctx.lineTo(w - pad.r, y);
    ctx.stroke();
    ctx.fillStyle = color;
    ctx.fillText(label, pad.l + 8, y - 4);
    ctx.restore();
  };
  drawRef(96.75, "rgba(16,185,129,0.65)", "Week 1 Clean Baseline (96.75%)");
  drawRef(42.93, "rgba(239,68,68,0.55)", "0.50 rad + Crosstalk Floor (42.93%)");

  if (accHistory.length < 2) return;

  // Scaled RMS phase residual trace (0..0.6 rad mapped onto 20..100%)
  ctx.save();
  ctx.strokeStyle = "rgba(245,158,11,0.75)";
  ctx.lineWidth = 1.4;
  ctx.setLineDash([3, 3]);
  ctx.beginPath();
  rmsHistory.forEach((r, i) => {
    const x = pad.l + (i / (MAX_POINTS - 1)) * pw;
    const mapped = 20 + Math.min(1, r / 0.6) * 75;
    const y = pad.t + ((100 - mapped) / 80) * ph;
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.stroke();
  ctx.restore();

  // Accuracy area fill + crisp cyan trace
  ctx.beginPath();
  accHistory.forEach((v, i) => {
    const x = pad.l + (i / (MAX_POINTS - 1)) * pw;
    const y = pad.t + ((100 - Math.max(20, Math.min(100, v))) / 80) * ph;
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.strokeStyle = "#22d3ee";
  ctx.lineWidth = 2.2;
  ctx.stroke();

  const lastX = pad.l + ((accHistory.length - 1) / (MAX_POINTS - 1)) * pw;
  ctx.lineTo(lastX, pad.t + ph);
  ctx.lineTo(pad.l, pad.t + ph);
  ctx.closePath();
  const grad = ctx.createLinearGradient(0, pad.t, 0, pad.t + ph);
  grad.addColorStop(0, "rgba(34, 211, 238, 0.22)");
  grad.addColorStop(1, "rgba(34, 211, 238, 0.0)");
  ctx.fillStyle = grad;
  ctx.fill();
}

function drawMziSchematic(d) {
  const { ctx, w, h } = prepCanvas(mziCanvas);
  ctx.clearRect(0, 0, w, h);

  const padL = 42;
  const padR = 24;
  const padT = 24;
  const padB = 16;
  const innerW = w - padL - padR;
  const innerH = h - padT - padB;

  // Draw 8 horizontal optical waveguides (W0..W7)
  const waveY = Array.from({ length: 8 }, (_, p) => padT + ((p + 0.5) * innerH) / 8);
  ctx.font = "10px 'IBM Plex Mono', monospace";
  for (let p = 0; p < 8; p++) {
    ctx.strokeStyle = "rgba(34, 211, 238, 0.22)";
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    ctx.moveTo(padL - 8, waveY[p]);
    ctx.lineTo(w - padR + 8, waveY[p]);
    ctx.stroke();

    ctx.fillStyle = "#6c7f99";
    ctx.fillText(`W${p}`, 10, waveY[p] + 3);
  }

  // Draw 28 MZI blocks spanning their exact adjacent waveguide pairs
  const colW = innerW / 8;
  const boxW = Math.max(44, colW - 14);
  mziHitBoxes = [];
  let idx = 0;

  for (let layer = 0; layer < 8; layer++) {
    const cx = padL + layer * colW + colW / 2;
    ctx.fillStyle = "#6c7f99";
    ctx.fillText(`L${layer}`, cx - 6, 14);

    const start = layer % 2 === 0 ? 0 : 1;
    for (let p = start; p < 7; p += 2) {
      const dr = d.thermalDrift[idx] || 0;
      const bi = d.spsaBias[idx] || 0;
      const val = mziView === "drift" ? dr : mziView === "bias" ? bi : dr + bi;
      const mag = Math.min(1, Math.abs(val) / 0.55);
      const hasFault = (d.faultOffsets[idx] || 0) > 0;
      const isSelected = idx === selectedMzi;

      const x = cx - boxW / 2;
      const y = waveY[p] - 6;
      const bh = waveY[p + 1] - waveY[p] + 12;

      ctx.fillStyle =
        val >= 0
          ? `rgba(239, 68, 68, ${0.16 + 0.72 * mag})`
          : `rgba(34, 211, 238, ${0.16 + 0.72 * mag})`;
      ctx.strokeStyle = isSelected ? "#f8fafc" : hasFault ? "#f59e0b" : "#2b3b52";
      ctx.lineWidth = isSelected ? 2 : 1;

      ctx.beginPath();
      ctx.roundRect(x, y, boxW, bh, 5);
      ctx.fill();
      ctx.stroke();

      ctx.fillStyle = "#f1f5f9";
      ctx.fillText(`M${idx}`, x + 5, y + 13);
      ctx.fillStyle = "#cbd5e1";
      ctx.fillText(`${val >= 0 ? "+" : ""}${val.toFixed(2)}`, x + 5, y + bh - 6);

      mziHitBoxes.push({ idx, x, y, w: boxW, h: bh });
      idx++;
    }
  }
}

function drawLutChart(d) {
  const { ctx, w, h } = prepCanvas(lutCanvas);
  const pad = { l: 38, r: 14, t: 18, b: 24 };
  const pw = w - pad.l - pad.r;
  const ph = h - pad.t - pad.b;

  ctx.clearRect(0, 0, w, h);
  ctx.strokeStyle = "#1c2738";
  ctx.strokeRect(pad.l, pad.t, pw, ph);

  const steps = 64;
  // Raw cos^2(phi)
  ctx.strokeStyle = "#ef4444";
  ctx.lineWidth = 1.6;
  ctx.beginPath();
  for (let i = 0; i <= steps; i++) {
    const u = i / steps;
    const yv = Math.pow(Math.cos(0.5 * Math.PI * (1 - u)), 2);
    const x = pad.l + u * pw;
    const y = pad.t + (1 - yv) * ph;
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  }
  ctx.stroke();

  // Inverse-cosine BRAM LUT
  ctx.save();
  ctx.strokeStyle = "#f59e0b";
  ctx.lineWidth = 1.5;
  ctx.setLineDash([4, 3]);
  ctx.beginPath();
  for (let i = 0; i <= steps; i++) {
    const u = i / steps;
    const lutOut = 1 - (2 / Math.PI) * Math.acos(Math.sqrt(u));
    const x = pad.l + u * pw;
    const y = pad.t + (1 - lutOut) * ph;
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  }
  ctx.stroke();
  ctx.restore();

  // Linearized output
  if (d.lutEnabled) {
    ctx.strokeStyle = "#10b981";
    ctx.lineWidth = 2.0;
    ctx.beginPath();
    ctx.moveTo(pad.l, pad.t + ph);
    ctx.lineTo(pad.l + pw, pad.t);
    ctx.stroke();
  }

  // Live operating point cursor
  const uNow = d.activeLutCode / 63;
  const lutVal = 1 - (2 / Math.PI) * Math.acos(Math.sqrt(uNow));
  const lutHex = Math.round(lutVal * 255).toString(16).toUpperCase().padStart(2, "0");
  lutCursorMeta.textContent = `IN: ${String(d.activeLutCode).padStart(2, "0")} \u2192 LUT: 0x${lutHex}`;

  const cx = pad.l + uNow * pw;
  const cy = d.lutEnabled
    ? pad.t + (1 - uNow) * ph
    : pad.t + (1 - Math.pow(Math.cos(0.5 * Math.PI * (1 - uNow)), 2)) * ph;

  ctx.fillStyle = d.lutEnabled ? "#10b981" : "#ef4444";
  ctx.beginPath();
  ctx.arc(cx, cy, 4.5, 0, Math.PI * 2);
  ctx.fill();

  ctx.font = "10px 'IBM Plex Mono', monospace";
  ctx.fillStyle = "#8a9bb3";
  ctx.fillText("Drive Code (0..63)", pad.l + pw / 2 - 52, h - 6);
}

function drawAdcScope() {
  const { ctx, w, h } = prepCanvas(adcCanvas);
  const pad = { l: 38, r: 12, t: 16, b: 22 };
  const pw = w - pad.l - pad.r;
  const ph = h - pad.t - pad.b;

  ctx.clearRect(0, 0, w, h);

  // 3.0 - 3.3V clamp warning band
  const clampY = pad.t + ((3.3 - 3.0) / 3.3) * ph;
  ctx.fillStyle = "rgba(239, 68, 68, 0.08)";
  ctx.fillRect(pad.l, pad.t, pw, clampY - pad.t);

  ctx.strokeStyle = "#162030";
  ctx.fillStyle = "#6c7f99";
  ctx.font = "10px 'IBM Plex Mono', monospace";
  [3.3, 2.2, 1.1, 0.0].forEach((v) => {
    const y = pad.t + ((3.3 - v) / 3.3) * ph;
    ctx.beginPath();
    ctx.moveTo(pad.l, y);
    ctx.lineTo(w - pad.r, y);
    ctx.stroke();
    ctx.fillText(`${v.toFixed(1)}V`, 4, y + 3);
  });

  // Target setpoint
  const ry = pad.t + ((3.3 - 2.15) / 3.3) * ph;
  ctx.save();
  ctx.setLineDash([4, 4]);
  ctx.strokeStyle = "rgba(16, 185, 129, 0.5)";
  ctx.beginPath();
  ctx.moveTo(pad.l, ry);
  ctx.lineTo(w - pad.r, ry);
  ctx.stroke();
  ctx.restore();

  if (adcHistory.length < 2) return;

  let minV = 3.3;
  let maxV = 0.0;
  ctx.strokeStyle = "#10b981";
  ctx.lineWidth = 2.0;
  ctx.beginPath();
  adcHistory.forEach((v, i) => {
    if (v < minV) minV = v;
    if (v > maxV) maxV = v;
    const x = pad.l + (i / (MAX_POINTS - 1)) * pw;
    const y = pad.t + ((3.3 - v) / 3.3) * ph;
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.stroke();

  scopeStats.textContent = `Vpp: ${(maxV - minV).toFixed(2)} V`;
}

function onTelemetry(d) {
  lastData = d;
  syncControlVisuals(d);

  accHistory.push(d.accuracy);
  rmsHistory.push(d.rmsResidual);
  adcHistory.push(d.adcVolts);
  if (accHistory.length > MAX_POINTS) accHistory.shift();
  if (rmsHistory.length > MAX_POINTS) rmsHistory.shift();
  if (adcHistory.length > MAX_POINTS) adcHistory.shift();

  if (isRecording) {
    recordedRows.push([
      d.ts,
      d.mode,
      d.driftStd,
      d.crosstalkAlpha,
      d.spsaEnabled ? 1 : 0,
      d.lutEnabled ? 1 : 0,
      d.accuracy,
      d.rmsResidual,
      d.rttMs,
      d.adcVolts,
      d.seqId,
    ]);
    exportCsvBtn.disabled = false;
    exportCsvBtn.textContent = `Download CSV (${recordedRows.length})`;
  }

  // KPIs
  modeBadge.textContent = d.mode;
  modeBadge.classList.toggle("live", d.mode === "LIVE_HIL");

  kpiAcc.textContent = `${d.accuracy.toFixed(2)}%`;
  const delta = d.accuracy - 96.75;
  kpiAccDelta.textContent = `${delta >= 0 ? "+" : ""}${delta.toFixed(2)} pp`;
  kpiAccDelta.className = `kpi-delta ${delta < -4 ? "neg" : "ok"}`;

  kpiRms.textContent = `${d.rmsResidual.toFixed(3)} rad`;
  const locked = d.rmsResidual < 0.12;
  lockPill.textContent = locked ? "LOCKED" : "DRIFTING";
  lockPill.className = `lock-pill ${locked ? "locked" : "drifting"}`;
  kpiSpsaSteps.textContent = `SPSA Iterations: ${d.spsaStep} (2 evals/step)`;

  kpiRtt.textContent = `${d.rttMs.toFixed(2)} ms`;
  kpiCrc.textContent = d.crcErrors === 0 ? "CRC OK" : `ERR ${d.crcErrors}`;
  kpiSeq.textContent = `Frame #${String(d.seqId).padStart(3, "0")} | 64B | ${d.fps} Hz`;

  kpiAdc.textContent = `${d.adcVolts.toFixed(3)} V`;
  kpiCounts.textContent = `${d.adcCounts} / 4095`;
  powerFill.style.width = `${Math.min(100, (d.adcVolts / 3.3) * 100).toFixed(1)}%`;

  // 4-class ESP32-S3 INT8 readout bars
  predBadge.textContent = `PRED: ${d.predictedClass}`;
  for (let c = 0; c < 4; c++) {
    const pct = Math.round((d.classProbs[c] || 0) * 100);
    const bar = document.getElementById(`cb${c}`);
    const val = document.getElementById(`cv${c}`);
    bar.style.width = `${pct}%`;
    bar.classList.toggle("top", c === d.predictedClass);
    val.textContent = `${pct}%`;
  }

  // 64-byte wire frame hex dump
  if (Array.isArray(d.frameBytes) && d.frameBytes.length === 64) {
    for (let i = 0; i < 64; i++) {
      hexCells[i].textContent = d.frameBytes[i].toString(16).toUpperCase().padStart(2, "0");
    }
    const crcLo = d.frameBytes[62].toString(16).toUpperCase().padStart(2, "0");
    const crcHi = d.frameBytes[63].toString(16).toUpperCase().padStart(2, "0");
    pktMeta.textContent = `SEQ #${d.seqId} | CRC 0x${crcHi}${crcLo}`;
  }

  updateMziInspector(d);
  drawAccuracyChart();
  drawMziSchematic(d);
  drawLutChart(d);
  drawAdcScope();
}

window.addEventListener("resize", () => {
  if (!lastData) return;
  drawAccuracyChart();
  drawMziSchematic(lastData);
  drawLutChart(lastData);
  drawAdcScope();
});

connectWs();
