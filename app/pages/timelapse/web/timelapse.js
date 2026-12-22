"use strict";

// タイムラプス表示。
// データは /api/v1/addon-app/timelapse/data から JSON で1回取得し、
// 再生の計算と描画はブラウザの中で行う。データはメモリ上だけに保持する。

const cv = document.getElementById("cv");
const ctx = cv.getContext("2d");
const clockEl = document.getElementById("clock");
const statsEl = document.getElementById("stats");
const messageEl = document.getElementById("message");
const logEl = document.getElementById("logbody");
const slider = document.getElementById("slider");
const playBtn = document.getElementById("play");
const speedSel = document.getElementById("speed");
const fromDateEl = document.getElementById("from-date");
const toDateEl = document.getElementById("to-date");
const applyFilterBtn = document.getElementById("apply-filter");
const resetFilterBtn = document.getElementById("reset-filter");

// epoch 秒を JST の "YYYY/MM/DD HH:MM" に整形する。
const jstFormat = new Intl.DateTimeFormat("ja-JP", {
  timeZone: "Asia/Tokyo",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});
function fmt(sec) {
  return jstFormat.format(new Date(sec * 1000));
}

// 決済ログ用。曜日も付ける。
const jstWeekdayFormat = new Intl.DateTimeFormat("ja-JP", {
  timeZone: "Asia/Tokyo",
  weekday: "short",
});
function fmtWithWeekday(sec) {
  return fmt(sec) + " (" + jstWeekdayFormat.format(new Date(sec * 1000)) + ")";
}

async function loadData() {
  // apiFetch は common.js の共通処理。未ログインならログイン画面へ飛ぶ。
  const res = await apiFetch("/api/v1/addon-app/timelapse/data");
  if (!res.ok) {
    messageEl.textContent = "データの取得に失敗しました (HTTP " + res.status + ")。";
    return null;
  }
  return res.json();
}

function start(data) {
  const allStays = data.stays.map((s) => ({
    s: Date.parse(s.started_at) / 1000,
    e: Date.parse(s.ended_at) / 1000,
    lat: s.latitude,
    lon: s.longitude,
  }));
  const allPays = data.payments.map((p) => ({
    t: Date.parse(p.transaction_at) / 1000,
    amt: p.total_amount,
    line: p.total_line_text || "",
    lat: p.latitude,
    lon: p.longitude,
  }));

  if (allStays.length === 0 && allPays.length === 0) {
    messageEl.textContent = "表示できるデータがありません。";
    return;
  }

  const dataT0 = Math.min(
    ...allStays.map((s) => s.s),
    ...allPays.map((p) => p.t)
  );
  const dataT1 = Math.max(
    ...allStays.map((s) => s.e),
    ...allPays.map((p) => p.t)
  );

  // 期間の絞り込み。対象はブラウザのメモリにある全件から切り出す。
  let stays = allStays;
  let pays = allPays;
  let t0 = dataT0;
  let t1 = dataT1;
  let cur = t0;

  // epoch 秒 -> JST の "YYYY-MM-DD"（date 入力の初期値用）
  function jstDate(sec) {
    return new Intl.DateTimeFormat("en-CA", {
      timeZone: "Asia/Tokyo",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).format(new Date(sec * 1000));
  }
  fromDateEl.value = jstDate(dataT0);
  toDateEl.value = jstDate(dataT1);

  // 地図は共通部品（/web/map.js）。初期表示は全部の点が入る範囲。
  // 追従はしない。再生中も表示範囲は動かさない。
  const map = DataCoreMap.create(cv, {
    minZoom: 9,
    maxZoom: 14,
    onDraw: (ctx2, project) => drawPoints(ctx2, project),
  });
  function fitToPoints() {
    const points = [...stays, ...pays.filter((p) => p.lat != null)];
    if (points.length === 0) return;
    const lats = points.map((p) => p.lat);
    const lons = points.map((p) => p.lon);
    map.fitBounds(Math.min(...lats), Math.min(...lons),
                  Math.max(...lats), Math.max(...lons));
  }
  fitToPoints();

  function applyFilter(fromSec, toSec) {
    stays = allStays.filter((s) => s.e > fromSec && s.s < toSec);
    pays = allPays.filter((p) => p.t >= fromSec && p.t < toSec);
    t0 = fromSec;
    t1 = toSec;
    cur = t0;
    playing = false;
    playBtn.textContent = "▶ 再生";
    messageEl.textContent =
      stays.length === 0 && pays.length === 0
        ? "この期間に表示できるデータがありません。"
        : "";
    fitToPoints();
    draw();
  }

  applyFilterBtn.addEventListener("click", () => {
    if (!fromDateEl.value || !toDateEl.value) return;
    // date 入力は JST の日付として読む。終了日はその日いっぱい含める。
    const fromSec = Date.parse(fromDateEl.value + "T00:00:00+09:00") / 1000;
    const toSec =
      Date.parse(toDateEl.value + "T00:00:00+09:00") / 1000 + 86400;
    if (toSec <= fromSec) {
      messageEl.textContent = "終了日は開始日以降にしてください。";
      return;
    }
    applyFilter(fromSec, toSec);
  });
  resetFilterBtn.addEventListener("click", () => {
    fromDateEl.value = jstDate(dataT0);
    toDateEl.value = jstDate(dataT1);
    applyFilter(dataT0, dataT1);
  });

  let playing = false;
  let lastTs = null;
  // 1倍 = 絞り込んだ期間を90秒で再生する
  const baseSpeed = () => (t1 - t0) / 90;

  function drawLog(recent) {
    // レシート由来の文字列は HTML として解釈させず、textContent で入れる。
    logEl.replaceChildren();
    if (recent.length === 0) {
      const div = document.createElement("div");
      div.className = "entry noloc";
      div.textContent = "まだ決済がありません";
      logEl.appendChild(div);
      return;
    }
    for (const p of recent) {
      const div = document.createElement("div");
      div.className = "entry";

      const head = document.createElement("div");
      head.textContent = fmtWithWeekday(p.t) + "　";
      const amt = document.createElement("span");
      if (p.amt) {
        amt.className = "amt";
        amt.textContent = p.amt.toLocaleString() + "円";
      } else {
        amt.textContent = "金額なし";
      }
      head.appendChild(amt);
      if (p.lat == null) {
        const noloc = document.createElement("span");
        noloc.className = "noloc";
        noloc.textContent = "　場所なし";
        head.appendChild(noloc);
      }
      div.appendChild(head);

      if (p.line) {
        const line = document.createElement("div");
        line.className = "noloc";
        line.textContent = p.line;
        div.appendChild(line);
      }
      logEl.appendChild(div);
    }
  }

  function drawPoints(ctx, project) {
    const X = (lon, lat) => project(lat, lon).x;
    const Y = (lon, lat) => project(lat, lon).y;

    // 滞在の全地点 (文脈)
    ctx.fillStyle = "rgba(125,211,252,0.18)";
    for (const s of stays) {
      ctx.beginPath();
      ctx.arc(X(s.lon, s.lat), Y(s.lon, s.lat), 3, 0, 7);
      ctx.fill();
    }

    // 移動の軌跡 (経過した滞在を順に結ぶ)
    const visited = stays.filter((s) => s.s <= cur);
    ctx.strokeStyle = "rgba(56,189,248,0.45)";
    ctx.lineWidth = 1.2;
    ctx.beginPath();
    visited.forEach((s, i) => {
      const x = X(s.lon, s.lat);
      const y = Y(s.lon, s.lat);
      if (i) ctx.lineTo(x, y);
      else ctx.moveTo(x, y);
    });
    ctx.stroke();
    ctx.fillStyle = "rgba(125,211,252,0.75)";
    for (const s of visited) {
      ctx.beginPath();
      ctx.arc(X(s.lon, s.lat), Y(s.lon, s.lat), 3.5, 0, 7);
      ctx.fill();
    }

    // 今いる滞在
    const now = stays.find((s) => s.s <= cur && cur < s.e);
    if (now) {
      ctx.fillStyle = "#7dd3fc";
      ctx.beginPath();
      ctx.arc(X(now.lon, now.lat), Y(now.lon, now.lat), 8, 0, 7);
      ctx.fill();
      ctx.strokeStyle = "rgba(125,211,252,0.5)";
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(X(now.lon, now.lat), Y(now.lon, now.lat), 13, 0, 7);
      ctx.stroke();
    }

    // 決済 (出た順に、12時間で薄くなる)
    for (const p of pays) {
      if (p.t > cur) break;
      if (p.lat == null) continue;
      const age = (cur - p.t) / 43200;
      const alpha = Math.max(0.15, 1 - age * 0.85);
      const r = p.amt
        ? Math.min(3 + 2.4 * Math.sqrt(p.amt / 1000), 26)
        : 3.5;
      ctx.fillStyle = `rgba(251,191,36,${alpha})`;
      ctx.beginPath();
      ctx.arc(X(p.lon, p.lat), Y(p.lon, p.lat), r, 0, 7);
      ctx.fill();
    }

  }

  function draw() {
    map.redraw();
    const shownPays = pays.filter((p) => p.t <= cur);
    const shown = shownPays.length;
    const sum = shownPays.reduce((a, p) => a + (p.amt || 0), 0);
    clockEl.textContent = fmt(Math.floor(cur));
    statsEl.textContent =
      "決済 " + shown + " 件 ・ 合計 " + sum.toLocaleString() + " 円";
    slider.value = Math.round(((cur - t0) / (t1 - t0)) * 1000);
    drawLog(pays.filter((p) => p.t <= cur).slice(-12).reverse());
  }

  function tick(ts) {
    if (!playing) return;
    if (lastTs == null) lastTs = ts;
    cur += ((ts - lastTs) / 1000) * baseSpeed() * parseFloat(speedSel.value);
    lastTs = ts;
    if (cur >= t1) {
      cur = t1;
      playing = false;
      playBtn.textContent = "▶ 再生";
    }
    draw();
    if (playing) requestAnimationFrame(tick);
  }

  playBtn.addEventListener("click", () => {
    if (cur >= t1) cur = t0;
    playing = !playing;
    lastTs = null;
    playBtn.textContent = playing ? "⏸ 一時停止" : "▶ 再生";
    if (playing) requestAnimationFrame(tick);
  });
  slider.addEventListener("input", () => {
    cur = t0 + ((t1 - t0) * slider.value) / 1000;
    draw();
  });

  draw();
}

loadData()
  .then((data) => {
    if (data) start(data);
  })
  .catch(() => {
    messageEl.textContent = "サーバに接続できませんでした。";
  });
