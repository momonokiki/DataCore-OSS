"use strict";

const API = "/api/v1/addon-app/receipt-review";
let items = [];
let filtered = [];
let index = 0;

const el = (id) => document.getElementById(id);

function showError(message) {
  el("message").textContent = message;
}

async function fetchJson(path) {
  const res = await fetch(path);
  if (res.status === 401) {
    location.href = "/web/login.html?next=" + encodeURIComponent(location.pathname);
    throw new Error("ログインが必要です");
  }
  if (!res.ok) throw new Error("取得に失敗しました (" + res.status + ")");
  return res.json();
}

function buildFilter() {
  const counts = {};
  for (const item of items) counts[item.status] = (counts[item.status] || 0) + 1;
  const select = el("status-filter");
  select.innerHTML = "";
  for (const status of Object.keys(counts).sort()) {
    const opt = document.createElement("option");
    opt.value = status;
    opt.textContent = status + " (" + counts[status] + ")";
    select.appendChild(opt);
  }
  // 金額違いから見るのが既定。無ければ先頭。
  const preferred = "同日に明細あり（金額違いの弱い疑い）";
  if (counts[preferred]) select.value = preferred;
}

function applyFilter() {
  const status = el("status-filter").value;
  filtered = items.filter((item) => item.status === status);
  index = 0;
  render();
}

async function render() {
  const detail = el("detail");
  if (!filtered.length) {
    detail.hidden = true;
    el("position").textContent = "0件";
    return;
  }
  const item = filtered[index];
  el("position").textContent = (index + 1) + " / " + filtered.length;
  detail.hidden = false;

  const img = el("receipt-image");
  img.classList.remove("zoomed");
  img.src = "/api/v1/files/" + item.file_hash + "/image?preview=1";

  const rows = [
    ["区分", item.status],
    ["決済日時（抽出）", item.transaction_at || "（なし）"],
    ["突合金額（抽出）", item.total_amount != null ? item.total_amount + "円" : "（なし）"],
    ["合計金額", item.receipt_total != null ? item.receipt_total + "円" : "（なし）"],
    ["支払方法の行", item.payment_line || "（なし）"],
    ["同日の明細", item.same_day_jcb || "（なし）"],
    ["元ファイル名", item.original_filename || "（なし）"],
    ["file_hash", item.file_hash],
  ];
  el("summary").innerHTML = rows
    .map(([k, v]) => "<dt>" + k + "</dt><dd></dd>")
    .join("");
  [...el("summary").querySelectorAll("dd")].forEach((dd, i) => {
    dd.textContent = rows[i][1];
  });

  el("ocr-lines").innerHTML = "";
  try {
    const data = await fetchJson(API + "/detail/" + item.file_hash);
    for (const line of data.lines) {
      const li = document.createElement("li");
      li.textContent = line.line_text;
      if (line.spans) {
        const span = document.createElement("span");
        span.className = "spans";
        span.textContent = line.spans;
        li.appendChild(span);
      }
      el("ocr-lines").appendChild(li);
    }
  } catch (e) {
    showError(e.message);
  }
  window.scrollTo(0, 0);
}

async function runSearch() {
  const q = el("search-q").value.trim();
  if (!q) return;
  try {
    const data = await fetchJson(API + "/search?q=" + encodeURIComponent(q));
    const hashes = new Set(data.file_hashes);
    filtered = items.filter((item) => hashes.has(item.file_hash));
    index = 0;
    el("search-clear").hidden = false;
    showError(filtered.length ? "" : "検索結果はありません");
    render();
  } catch (e) {
    showError(e.message);
  }
}

el("search-button").addEventListener("click", runSearch);
el("search-q").addEventListener("keydown", (e) => {
  if (e.key === "Enter") runSearch();
});
el("search-clear").addEventListener("click", () => {
  el("search-q").value = "";
  el("search-clear").hidden = true;
  showError("");
  applyFilter();
});
el("status-filter").addEventListener("change", applyFilter);
el("prev").addEventListener("click", () => {
  if (index > 0) { index -= 1; render(); }
});
el("next").addEventListener("click", () => {
  if (index < filtered.length - 1) { index += 1; render(); }
});
el("receipt-image").addEventListener("click", (e) => {
  e.target.classList.toggle("zoomed");
});

(async () => {
  try {
    const data = await fetchJson(API + "/list");
    items = data.items;
    buildFilter();
    applyFilter();
  } catch (e) {
    showError(e.message);
  }
})();
