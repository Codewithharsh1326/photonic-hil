"use strict";

const http = require("http");
const path = require("path");
const express = require("express");
const { WebSocketServer } = require("ws");

const PORT = Number(process.env.PORT || 3000);
const TICK_MS = 50; // 20 Hz real-time telemetry stream
const NUM_MZIS = 28;
const PUBLIC_DIR = path.join(__dirname, "public");

// Verified Week 1 baseline curve from results/drift_sweep.csv (MNIST 4-class, 6-bit cos^2 QAT)
const WEEK1_DRIFT_CURVE = [
  { sigma: 0.00, noXtalk: 96.75, xtalk002: 88.02 },
  { sigma: 0.05, noXtalk: 96.64, xtalk002: 86.71 },
  { sigma: 0.10, noXtalk: 95.82, xtalk002: 83.86 },
  { sigma: 0.15, noXtalk: 94.21, xtalk002: 78.40 },
  { sigma: 0.20, noXtalk: 90.38, xtalk002: 75.65 },
  { sigma: 0.25, noXtalk: 85.52, xtalk002: 67.27 },
  { sigma: 0.30, noXtalk: 78.91, xtalk002: 64.23 },
  { sigma: 0.35, noXtalk: 72.89, xtalk002: 58.69 },
  { sigma: 0.40, noXtalk: 63.93, xtalk002: 53.50 },
  { sigma: 0.45, noXtalk: 59.12, xtalk002: 49.42 },
  { sigma: 0.50, noXtalk: 53.06, xtalk002: 42.93 },
];

// Shared HIL instrument state
const state = {
  mode: "SIMULATOR", // Automatically switches to "LIVE_HIL" on POST /api/telemetry
  lastLivePushMs: 0,
  paused: false,
  driftStd: 0.25,
  crosstalkAlpha: 0.02,
  spsaLr: 0.14,
  spsaEnabled: false,
  lutEnabled: true,
  seqId: 0,
  crcErrors: 0,
  spsaStep: 0,
  rttMs: 2.15,
  nominalTheta: Array.from({ length: NUM_MZIS }, (_, i) => +(0.38 + 2.35 * (((i * 7 + 3) % 13) / 12)).toFixed(3)),
  nominalPhi: Array.from({ length: NUM_MZIS }, (_, i) => +(0.45 + 5.30 * (((i * 11 + 5) % 17) / 16)).toFixed(3)),
  thermalDrift: Array.from({ length: NUM_MZIS }, () => 0),
  spsaBias: Array.from({ length: NUM_MZIS }, () => 0),
  faultOffsets: Array.from({ length: NUM_MZIS }, () => 0),
  opticalShock: 0,
  accuracy: 96.75,
  adcVolts: 2.15,
  activeLutCode: 32,
  classProbs: [0.92, 0.03, 0.03, 0.02],
  predictedClass: 0,
  targetClass: 0,
};

function gaussianNoise() {
  let u = 0;
  let v = 0;
  while (u === 0) u = Math.random();
  while (v === 0) v = Math.random();
  return Math.sqrt(-2.0 * Math.log(u)) * Math.cos(2.0 * Math.PI * v);
}

function crc16Ccitt(bytes) {
  let crc = 0xffff;
  for (let i = 0; i < bytes.length; i++) {
    crc ^= bytes[i] << 8;
    for (let b = 0; b < 8; b++) {
      if (crc & 0x8000) {
        crc = ((crc << 1) ^ 0x1021) & 0xffff;
      } else {
        crc = (crc << 1) & 0xffff;
      }
    }
  }
  return crc;
}

// Builds exact 64-byte binary frame matching pc_sim/protocol.py
function buildHilFrameBytes() {
  const frame = new Uint8Array(64);
  frame[0] = 0xaa;
  frame[1] = 0x55;
  frame[2] = state.spsaEnabled ? 0x03 : 0x01; // SPSA_BIAS or PHASE_CMD
  frame[3] = state.seqId & 0xff;

  for (let i = 0; i < NUM_MZIS; i++) {
    const effTh = Math.max(0, Math.min(Math.PI, state.nominalTheta[i] + state.spsaBias[i]));
    const effPh = Math.max(0, Math.min(2 * Math.PI, state.nominalPhi[i]));
    frame[4 + i] = Math.round((effTh / Math.PI) * 63) & 0x3f;
    frame[32 + i] = Math.round((effPh / (2 * Math.PI)) * 63) & 0x3f;
  }

  const flags = (state.lutEnabled ? 0x0001 : 0x0000) | (state.spsaEnabled ? 0x0002 : 0x0000);
  frame[60] = flags & 0xff;
  frame[61] = (flags >> 8) & 0xff;

  const crc = crc16Ccitt(frame.subarray(0, 62));
  frame[62] = crc & 0xff;
  frame[63] = (crc >> 8) & 0xff;
  return Array.from(frame);
}

function interpolateAccuracy(effSigma, effAlpha) {
  const clamped = Math.max(0, Math.min(0.5, effSigma));
  let lo = WEEK1_DRIFT_CURVE[0];
  let hi = WEEK1_DRIFT_CURVE[WEEK1_DRIFT_CURVE.length - 1];
  for (let i = 0; i < WEEK1_DRIFT_CURVE.length - 1; i++) {
    if (clamped >= WEEK1_DRIFT_CURVE[i].sigma && clamped <= WEEK1_DRIFT_CURVE[i + 1].sigma) {
      lo = WEEK1_DRIFT_CURVE[i];
      hi = WEEK1_DRIFT_CURVE[i + 1];
      break;
    }
  }
  const t = hi.sigma === lo.sigma ? 0 : (clamped - lo.sigma) / (hi.sigma - lo.sigma);
  const accNoX = lo.noXtalk + t * (hi.noXtalk - lo.noXtalk);
  const accX02 = lo.xtalk002 + t * (hi.xtalk002 - lo.xtalk002);
  const alphaRatio = Math.max(0, Math.min(2.5, effAlpha / 0.02));
  const acc = accNoX - alphaRatio * (accNoX - accX02);
  return Math.max(25.0, Math.min(98.0, acc));
}

function updateReadoutDistribution(accuracyPct) {
  // Cycle target digit slowly so the 4-class ESP32-S3 INT8 readout bar feels alive
  if (state.seqId % 40 === 0) {
    state.targetClass = (state.targetClass + 1) % 4;
  }
  const pTarget = Math.max(0.28, Math.min(0.97, accuracyPct / 100.0 + gaussianNoise() * 0.015));
  const rem = Math.max(0.01, 1.0 - pTarget);
  const raw = [0, 1, 2, 3].map((c) => {
    if (c === state.targetClass) return pTarget;
    return rem * (0.22 + Math.random() * 0.25);
  });
  const sum = raw.reduce((a, b) => a + b, 0);
  state.classProbs = raw.map((v) => +(v / sum).toFixed(3));
  let best = 0;
  for (let i = 1; i < 4; i++) {
    if (state.classProbs[i] > state.classProbs[best]) best = i;
  }
  state.predictedClass = best;
}

function applyControl(data) {
  const events = [];
  if (typeof data.driftStd === "number") {
    state.driftStd = Math.max(0, Math.min(0.5, data.driftStd));
  }
  if (typeof data.crosstalkAlpha === "number") {
    state.crosstalkAlpha = Math.max(0, Math.min(0.05, data.crosstalkAlpha));
  }
  if (typeof data.spsaLr === "number") {
    state.spsaLr = Math.max(0.03, Math.min(0.35, data.spsaLr));
  }
  if (typeof data.spsaEnabled === "boolean" && data.spsaEnabled !== state.spsaEnabled) {
    state.spsaEnabled = data.spsaEnabled;
    events.push(`SPSA closed-loop controller ${state.spsaEnabled ? "ENGAGED" : "DISENGAGED"}`);
  }
  if (typeof data.lutEnabled === "boolean" && data.lutEnabled !== state.lutEnabled) {
    state.lutEnabled = data.lutEnabled;
    events.push(`ForgeFPGA BRAM Inv-Cos LUT ${state.lutEnabled ? "ENABLED" : "BYPASSED"}`);
  }
  if (typeof data.paused === "boolean") {
    state.paused = data.paused;
    events.push(state.paused ? "Telemetry stream PAUSED" : "Telemetry stream RESUMED");
  }
  if (data.action === "shock") {
    state.opticalShock = 0.78;
    events.push("Injected transient thermal shock + laser droop (+0.78 rad)");
  }
  if (data.action === "reset") {
    state.thermalDrift.fill(0);
    state.spsaBias.fill(0);
    state.faultOffsets.fill(0);
    state.opticalShock = 0;
    state.spsaStep = 0;
    events.push("Reset all 28 MZI phase states and SPSA bias registers");
  }
  if (data.action === "faultMzi" && Number.isInteger(data.mziIndex)) {
    const idx = data.mziIndex;
    if (idx >= 0 && idx < NUM_MZIS) {
      state.faultOffsets[idx] = state.faultOffsets[idx] === 0 ? 0.55 : 0;
      events.push(
        state.faultOffsets[idx] > 0
          ? `Injected +0.55 rad heater fault on MZI M${idx}`
          : `Cleared heater fault on MZI M${idx}`
      );
    }
  }
  if (data.preset) {
    if (data.preset === "clean") {
      state.driftStd = 0.0;
      state.crosstalkAlpha = 0.0;
      state.spsaEnabled = false;
      state.lutEnabled = true;
      state.faultOffsets.fill(0);
      state.thermalDrift.fill(0);
      state.spsaBias.fill(0);
      events.push("Preset loaded: Clean Baseline (0.00 rad, alpha=0)");
    } else if (data.preset === "failure") {
      state.driftStd = 0.50;
      state.crosstalkAlpha = 0.02;
      state.spsaEnabled = false;
      state.lutEnabled = true;
      events.push("Preset loaded: Thermal Drift Collapse (0.50 rad + crosstalk)");
    } else if (data.preset === "spsa_lock") {
      state.driftStd = 0.50;
      state.crosstalkAlpha = 0.02;
      state.spsaEnabled = true;
      state.lutEnabled = true;
      events.push("Preset loaded: Closed-Loop SPSA Lock-In (0.50 rad + SPSA ON)");
    } else if (data.preset === "lut_bypass") {
      state.driftStd = 0.15;
      state.crosstalkAlpha = 0.01;
      state.spsaEnabled = false;
      state.lutEnabled = false;
      events.push("Preset loaded: ForgeFPGA BRAM LUT Bypassed");
    }
  }
  return events;
}

const app = express();
app.use(express.json({ limit: "128kb" }));
app.use(express.static(PUBLIC_DIR));

const server = http.createServer(app);
const wss = new WebSocketServer({ server, path: "/ws" });

function broadcastJson(obj) {
  const raw = JSON.stringify(obj);
  for (const client of wss.clients) {
    if (client.readyState === 1) {
      client.send(raw);
    }
  }
}

wss.on("connection", (ws) => {
  ws.send(
    JSON.stringify({
      type: "event",
      ts: Date.now(),
      message: "Connected to Hybrid Photonic HIL WebSocket telemetry server",
    })
  );

  ws.on("message", (msg) => {
    try {
      const data = JSON.parse(msg.toString());
      const events = applyControl(data);
      for (const message of events) {
        broadcastJson({ type: "event", ts: Date.now(), message });
      }
    } catch (_) {
      // Ignore malformed client messages
    }
  });
});

// REST control endpoint
app.post("/api/control", (req, res) => {
  const events = applyControl(req.body || {});
  for (const message of events) {
    broadcastJson({ type: "event", ts: Date.now(), message });
  }
  res.json({ ok: true, state: { driftStd: state.driftStd, crosstalkAlpha: state.crosstalkAlpha, spsaEnabled: state.spsaEnabled, lutEnabled: state.lutEnabled } });
});

// Week 4 live hardware telemetry ingest (called from pc_sim/hil_host.py)
app.post("/api/telemetry", (req, res) => {
  const data = req.body || {};
  const wasSim = state.mode !== "LIVE_HIL";
  state.mode = "LIVE_HIL";
  state.lastLivePushMs = Date.now();

  if (typeof data.accuracy === "number") state.accuracy = data.accuracy;
  if (typeof data.rttMs === "number") state.rttMs = data.rttMs;
  if (typeof data.seqId === "number") state.seqId = data.seqId & 0xff;
  if (typeof data.crcErrors === "number") state.crcErrors = data.crcErrors;
  if (typeof data.adcVolts === "number") state.adcVolts = data.adcVolts;
  if (Array.isArray(data.thermalDrift) && data.thermalDrift.length === NUM_MZIS) {
    state.thermalDrift = data.thermalDrift;
  }
  if (Array.isArray(data.spsaBias) && data.spsaBias.length === NUM_MZIS) {
    state.spsaBias = data.spsaBias;
  }
  if (Array.isArray(data.classProbs) && data.classProbs.length === 4) {
    state.classProbs = data.classProbs;
  }

  if (wasSim) {
    broadcastJson({ type: "event", ts: Date.now(), message: "Switched to LIVE_HIL hardware stream" });
  }

  const rms = typeof data.rmsResidual === "number" ? data.rmsResidual : 0;
  broadcastTelemetry(rms);
  res.json({ ok: true });
});

function broadcastTelemetry(rmsResidual) {
  const frameBytes = buildHilFrameBytes();
  broadcastJson({
    type: "telemetry",
    ts: Date.now(),
    mode: state.mode,
    paused: state.paused,
    driftStd: state.driftStd,
    crosstalkAlpha: state.crosstalkAlpha,
    spsaLr: state.spsaLr,
    spsaEnabled: state.spsaEnabled,
    lutEnabled: state.lutEnabled,
    seqId: state.seqId,
    crcErrors: state.crcErrors,
    spsaStep: state.spsaStep,
    rttMs: state.rttMs,
    fps: +(1000 / TICK_MS).toFixed(1),
    accuracy: state.accuracy,
    rmsResidual: +rmsResidual.toFixed(4),
    adcVolts: state.adcVolts,
    adcCounts: Math.round((state.adcVolts / 3.3) * 4095),
    activeLutCode: state.activeLutCode,
    nominalTheta: state.nominalTheta,
    nominalPhi: state.nominalPhi,
    thermalDrift: state.thermalDrift.map((v) => +v.toFixed(3)),
    spsaBias: state.spsaBias.map((v) => +v.toFixed(3)),
    faultOffsets: state.faultOffsets,
    classProbs: state.classProbs,
    targetClass: state.targetClass,
    predictedClass: state.predictedClass,
    frameBytes,
  });
}

function stepSimulator() {
  if (state.paused) return;

  const now = Date.now();
  if (state.mode === "LIVE_HIL" && now - state.lastLivePushMs > 3000) {
    state.mode = "SIMULATOR";
    broadcastJson({ type: "event", ts: now, message: "Live HIL timeout (>3s): returned to SIMULATOR mode" });
  }
  if (state.mode === "LIVE_HIL") return;

  state.seqId = (state.seqId + 1) & 0xff;
  state.rttMs = +(1.75 + Math.random() * 1.15).toFixed(2);
  state.opticalShock *= 0.92;
  state.activeLutCode = Math.round(31.5 + 29 * Math.sin(now * 0.0014));

  let residualSqSum = 0;
  for (let i = 0; i < NUM_MZIS; i++) {
    const targetDrift =
      state.driftStd * Math.sin(0.62 * i + now * 0.00022) * 1.25 +
      state.opticalShock * (0.45 + 0.25 * Math.cos(i)) +
      state.faultOffsets[i];

    state.thermalDrift[i] =
      0.89 * state.thermalDrift[i] +
      0.11 * targetDrift +
      gaussianNoise() * state.driftStd * 0.055;

    const left = i > 0 ? state.nominalTheta[i - 1] : 0;
    const right = i < NUM_MZIS - 1 ? state.nominalTheta[i + 1] : 0;
    const xtalkErr = state.crosstalkAlpha * (left + right) * 0.35;
    const totalErr = state.thermalDrift[i] + xtalkErr + state.spsaBias[i];

    if (state.spsaEnabled) {
      const perturbNoise = gaussianNoise() * (0.012 + state.spsaLr * 0.025);
      state.spsaBias[i] = Math.max(
        -1.4,
        Math.min(1.4, state.spsaBias[i] - state.spsaLr * totalErr + perturbNoise)
      );
    } else {
      state.spsaBias[i] *= 0.93;
    }

    const postErr = state.thermalDrift[i] + xtalkErr + state.spsaBias[i];
    residualSqSum += postErr * postErr;
  }

  if (state.spsaEnabled) {
    state.spsaStep += 1;
  }

  const rmsResidual = Math.sqrt(residualSqSum / NUM_MZIS);
  const effAlpha = state.spsaEnabled ? state.crosstalkAlpha * 0.16 : state.crosstalkAlpha;
  const lutPenalty = state.lutEnabled ? 0.0 : 7.4;
  const rawAcc = interpolateAccuracy(rmsResidual, effAlpha) - lutPenalty + gaussianNoise() * 0.42;
  state.accuracy = +Math.max(25.0, Math.min(97.5, rawAcc)).toFixed(2);
  updateReadoutDistribution(state.accuracy);

  const targetV = 2.15;
  const droop = state.opticalShock * 0.88 + state.driftStd * 0.44;
  const compensatedDroop = state.spsaEnabled ? droop * 0.11 : droop;
  const v = targetV - compensatedDroop + gaussianNoise() * 0.022;
  state.adcVolts = +Math.max(0.05, Math.min(3.28, v)).toFixed(3);

  broadcastTelemetry(rmsResidual);
}

setInterval(stepSimulator, TICK_MS);

server.listen(PORT, () => {
  console.log(`Hybrid Photonic Accelerator HIL Benchtop UI running at http://localhost:${PORT}`);
});
