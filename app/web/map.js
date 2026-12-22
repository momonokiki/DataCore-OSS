// DataCore 共通地図部品。
// 地図が要るページだけが <script src="/web/map.js"></script> で読み込む。
//
// 持つもの: Webメルカトル投影、タイルの読み込みと描画、
// ドラッグ移動、ホイール／ピンチのズーム、出典表示。
// 持たないもの: データの意味。点や線の描き方はページ側が onDraw で書く。
//
// タイルはローカルに置いたもの（既定 /web/tiles/{z}/{x}/{y}.png）を
// 画面に見えている範囲だけ取りに行く。無い場所は白地になる。
// 取得は scripts/download_gsi_tiles.py。

"use strict";

const DataCoreMap = (() => {
  const TILE_SIZE = 256;

  // 緯度経度 -> Webメルカトルの正規化座標（0..1）。
  function toWorld(lat, lon) {
    const latRad = (Math.max(-85.05112878, Math.min(85.05112878, lat)) * Math.PI) / 180;
    return {
      x: (lon + 180) / 360,
      y: (1 - Math.asinh(Math.tan(latRad)) / Math.PI) / 2,
    };
  }

  function create(canvas, options = {}) {
    const ctx = canvas.getContext("2d");
    const tileUrl = options.tileUrl || "/web/tiles/{z}/{x}/{y}.png";
    const attribution = options.attribution || "国土地理院";
    const minZoom = options.minZoom ?? 9;
    const maxZoom = options.maxZoom ?? 14;
    const onDraw = options.onDraw || (() => {});

    // 表示状態。中心は正規化座標、ズームは小数も取る。
    // タイルの段は minZoom..maxZoom の整数に丸め、差は拡大縮小で吸収する。
    // 初期表示で全地点を入れるため、ズーム自体は minZoom より下も許す。
    let center = toWorld(35.3, 138.9);
    let zoom = 12;
    let width = 0;
    let height = 0;
    const tileCache = new Map(); // "z/x/y" -> Image | null（取得失敗）

    function worldScale() {
      return TILE_SIZE * Math.pow(2, zoom);
    }

    function project(lat, lon) {
      const w = toWorld(lat, lon);
      const scale = worldScale();
      return {
        x: (w.x - center.x) * scale + width / 2,
        y: (w.y - center.y) * scale + height / 2,
      };
    }

    function unproject(px, py) {
      const scale = worldScale();
      return {
        x: center.x + (px - width / 2) / scale,
        y: center.y + (py - height / 2) / scale,
      };
    }

    function tileImage(z, x, y) {
      const key = z + "/" + x + "/" + y;
      if (tileCache.has(key)) return tileCache.get(key);
      const img = new Image();
      img.onload = () => redraw();
      img.onerror = () => {
        tileCache.set(key, null);
      };
      img.src = tileUrl
        .replace("{z}", z)
        .replace("{x}", x)
        .replace("{y}", y);
      tileCache.set(key, img);
      return img;
    }

    function drawTiles() {
      const tileZoom = Math.max(minZoom, Math.min(maxZoom, Math.round(zoom)));
      const tileScale = Math.pow(2, zoom - tileZoom);
      const drawn = TILE_SIZE * tileScale;
      const topLeft = unproject(0, 0);
      const n = Math.pow(2, tileZoom);
      const x0 = Math.floor(topLeft.x * n);
      const y0 = Math.floor(topLeft.y * n);
      const x1 = Math.floor((topLeft.x + width / worldScale()) * n);
      const y1 = Math.floor((topLeft.y + height / worldScale()) * n);
      for (let tx = x0; tx <= x1; tx++) {
        for (let ty = y0; ty <= y1; ty++) {
          if (ty < 0 || ty >= n) continue;
          const wrappedX = ((tx % n) + n) % n;
          const img = tileImage(tileZoom, wrappedX, ty);
          if (!img || !img.complete || img.naturalWidth === 0) continue;
          const px = (tx / n - center.x) * worldScale() + width / 2;
          const py = (ty / n - center.y) * worldScale() + height / 2;
          ctx.drawImage(img, px, py, drawn, drawn);
        }
      }
    }

    function redraw() {
      if (width === 0 || height === 0) return;
      ctx.fillStyle = "#f7f5f0";
      ctx.fillRect(0, 0, width, height);
      drawTiles();
      onDraw(ctx, project);
      if (attribution) {
        ctx.font = "11px system-ui, sans-serif";
        const w = ctx.measureText(attribution).width + 12;
        ctx.fillStyle = "rgba(255,255,255,0.75)";
        ctx.fillRect(width - w, height - 20, w, 20);
        ctx.fillStyle = "#555";
        ctx.fillText(attribution, width - w + 6, height - 6);
      }
    }

    function resize() {
      const rect = canvas.getBoundingClientRect();
      const dpr = window.devicePixelRatio || 1;
      width = Math.max(1, Math.round(rect.width));
      height = Math.max(1, Math.round(rect.height));
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      redraw();
    }

    function fitBounds(minLat, minLon, maxLat, maxLon, padding = 40) {
      const a = toWorld(maxLat, minLon);
      const b = toWorld(minLat, maxLon);
      center = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
      const dx = Math.max(b.x - a.x, 1e-9);
      const dy = Math.max(b.y - a.y, 1e-9);
      const zx = Math.log2(Math.max(width - padding * 2, 1) / (TILE_SIZE * dx));
      const zy = Math.log2(Math.max(height - padding * 2, 1) / (TILE_SIZE * dy));
      zoom = Math.min(maxZoom, Math.min(zx, zy));
      redraw();
    }

    function zoomAt(px, py, nextZoom) {
      const before = unproject(px, py);
      zoom = Math.max(minZoom - 4, Math.min(maxZoom, nextZoom));
      const after = unproject(px, py);
      center.x += before.x - after.x;
      center.y += before.y - after.y;
      redraw();
    }

    // --- 操作: ドラッグ移動、ホイール／ピンチのズーム ---
    const pointers = new Map();
    let pinchDistance = null;

    canvas.style.touchAction = "none";
    canvas.addEventListener("pointerdown", (e) => {
      canvas.setPointerCapture(e.pointerId);
      pointers.set(e.pointerId, { x: e.offsetX, y: e.offsetY });
      pinchDistance = null;
    });
    canvas.addEventListener("pointermove", (e) => {
      if (!pointers.has(e.pointerId)) return;
      const prev = pointers.get(e.pointerId);
      pointers.set(e.pointerId, { x: e.offsetX, y: e.offsetY });
      if (pointers.size === 1) {
        const scale = worldScale();
        center.x -= (e.offsetX - prev.x) / scale;
        center.y -= (e.offsetY - prev.y) / scale;
        redraw();
      } else if (pointers.size === 2) {
        const [p, q] = [...pointers.values()];
        const dist = Math.hypot(p.x - q.x, p.y - q.y);
        if (pinchDistance) {
          zoomAt((p.x + q.x) / 2, (p.y + q.y) / 2,
                 zoom + Math.log2(dist / pinchDistance));
        }
        pinchDistance = dist;
      }
    });
    const endPointer = (e) => {
      pointers.delete(e.pointerId);
      pinchDistance = null;
    };
    canvas.addEventListener("pointerup", endPointer);
    canvas.addEventListener("pointercancel", endPointer);
    canvas.addEventListener("wheel", (e) => {
      e.preventDefault();
      zoomAt(e.offsetX, e.offsetY, zoom - Math.sign(e.deltaY) * 0.5);
    }, { passive: false });

    window.addEventListener("resize", resize);
    resize();

    return { fitBounds, project, redraw, resize };
  }

  return { create };
})();
