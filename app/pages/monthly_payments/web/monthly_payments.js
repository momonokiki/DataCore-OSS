// 今月の決済（ニアリアルタイム）
// レシートだけを材料に、執行済み（仮）と目標、今年のボーナス分、一覧を出す。
// 認証は httpOnly Cookie で自動で付くため、JS はトークンを扱わない。

const API = "/api/v1/addon-app/monthly-payments";
let currentMonth = null; // "YYYY-MM"
let editingManualId = null;
let currentItems = [];
let sortKey = "date";
let sortDirection = -1; // 日付は新しい順、金額は大きい順、ボーナスは該当分が先

function yen(n) {
  if (n === null || n === undefined) return "―";
  return Number(n).toLocaleString("ja-JP") + "円";
}

function fmtAt(iso) {
  return String(iso).replace("T", " ").slice(0, 16);
}

function shiftMonth(month, delta) {
  const [y, m] = month.split("-").map(Number);
  const d = new Date(y, m - 1 + delta, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

async function load() {
  const messageEl = document.getElementById("message");
  messageEl.textContent = "";
  try {
    const q = currentMonth ? `?month=${currentMonth}` : "";
    const res = await apiFetch(`${API}/summary${q}`);
    if (!res.ok) {
      messageEl.textContent = `取得に失敗しました (Status ${res.status})`;
      return;
    }
    const data = await res.json();
    currentMonth = data.month;
    document.getElementById("month-label").textContent = data.month;
    document.getElementById("executed").textContent = yen(data.executed_amount);
    document.getElementById("target").textContent = yen(data.target_amount);
    document.getElementById("remaining").textContent =
      data.target_amount === null
        ? "―"
        : yen(data.target_amount - data.executed_amount);
    document.getElementById("bonus-year").textContent = yen(data.bonus_year_total);
    document.getElementById("unextracted").textContent =
      data.unextracted_count > 0
        ? `抽出不足で未計上のレシートが ${data.unextracted_count} 枚あります`
        : "";
    document.getElementById("bonus-unknown").textContent =
      data.bonus_unknown_count > 0
        ? `日時・金額が取れず合計に入っていないボーナス印が ${data.bonus_unknown_count} 枚あります`
        : "";
    currentItems = data.items || [];
    renderItems();
    renderUnextracted(data.unextracted_items || []);
  } catch (e) {
    if (e.message !== "unauthorized") {
      messageEl.textContent = `通信に失敗しました: ${e.message}`;
    }
  }
}

function sortedItems() {
  const value = (item) => {
    if (sortKey === "amount") return Number(item.amount) || 0;
    if (sortKey === "bonus") return item.is_bonus ? 1 : 0;
    return Date.parse(item.paid_at) || 0;
  };
  return [...currentItems].sort((a, b) => {
    const diff = value(a) - value(b);
    if (diff !== 0) return diff * sortDirection;
    return (Date.parse(b.paid_at) || 0) - (Date.parse(a.paid_at) || 0);
  });
}

function renderSortButtons() {
  document.querySelectorAll(".sort-button").forEach((button) => {
    const active = button.dataset.sortKey === sortKey;
    button.setAttribute("aria-pressed", String(active));
    const label = { date: "日付", amount: "金額", bonus: "ボーナス" }[button.dataset.sortKey];
    button.textContent = active ? `${label} ${sortDirection === -1 ? "↓" : "↑"}` : label;
  });
}

function renderItems() {
  const items = sortedItems();
  renderSortButtons();
  const container = document.getElementById("items");
  container.replaceChildren();
  if (items.length === 0) {
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent = "この月の決済はありません。";
    container.appendChild(p);
    return;
  }
  items.forEach((item) => {
    const row = document.createElement("div");
    row.className = "item-row" + (item.is_bonus ? " item-bonus" : "");

    const main = document.createElement("span");
    main.className = "item-main";
    // 名前の列と印の列を分ける。手入力で入れ替えても
    // 元のレシートの最初の行が名前として残る。
    const label =
      item.first_line || item.note || (item.kind === "manual" ? "手入力" : "レシート");
    const marks = [];
    if (item.kind === "manual") marks.push(item.file_hash ? "修正" : "手入力");
    if (item.kind === "manual" && item.note && item.first_line) marks.push(item.note);
    if (item.is_bonus) marks.push("ボーナス");
    main.textContent = `${fmtAt(item.paid_at)}　${label}${marks.length ? `（${marks.join("・")}）` : ""}`;
    main.addEventListener("click", () => {
      if (item.kind === "receipt" || item.file_hash) showDetail(item.file_hash);
      else startEditManual(item);
    });

    const amount = document.createElement("span");
    amount.className = "item-amount";
    amount.textContent = yen(item.amount);

    row.append(main, amount);

    if (item.kind === "receipt") {
      const btn = document.createElement("button");
      btn.textContent = item.is_bonus ? "ボーナスを戻す" : "ボーナス";
      btn.addEventListener("click", async () => {
        await apiFetch(`${API}/bonus/${item.file_hash}`, { method: "POST" });
        load();
      });
      row.appendChild(btn);
      const fix = document.createElement("button");
      fix.textContent = "修正";
      fix.addEventListener("click", () => startSupplement(item));
      row.appendChild(fix);
    } else {
      const bonusBtn = document.createElement("button");
      bonusBtn.textContent = item.is_bonus ? "ボーナスを戻す" : "ボーナス";
      bonusBtn.addEventListener("click", async () => {
        await apiFetch(`${API}/bonus/manual/${item.id}`, { method: "POST" });
        load();
      });
      row.appendChild(bonusBtn);
      const edit = document.createElement("button");
      // レシートがあるものは「修正」、手書きだけのものは「編集」。
      // 人の意図は同じでも、内部の区別を名前で残しておく。
      edit.textContent = item.file_hash ? "修正" : "編集";
      edit.addEventListener("click", () => startEditManual(item));
      row.appendChild(edit);
      const del = document.createElement("button");
      del.textContent = "削除";
      del.addEventListener("click", async () => {
        if (!confirm("この手入力決済を削除しますか？")) return;
        await apiFetch(`${API}/manual/${item.id}`, { method: "DELETE" });
        load();
      });
      row.appendChild(del);
    }
    container.appendChild(row);
  });
}

function renderUnextracted(items) {
  const container = document.getElementById("unextracted-items");
  container.replaceChildren();
  if (items.length === 0) {
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent = "ありません。";
    container.appendChild(p);
    return;
  }
  items.forEach((item) => {
    const row = document.createElement("div");
    row.className = "item-row";
    const main = document.createElement("span");
    main.className = "item-main";
    main.textContent = `${item.paid_at ? fmtAt(item.paid_at) : "日時不明"}　${item.first_line || "レシート"}`;
    main.addEventListener("click", () => showDetail(item.file_hash));
    const amount = document.createElement("span");
    amount.className = "item-amount";
    amount.textContent = yen(item.amount);
    const btn = document.createElement("button");
    btn.textContent = "手入力で補う";
    btn.addEventListener("click", () => startSupplement(item));
    row.append(main, amount, btn);
    container.appendChild(row);
  });
}

function startSupplement(item) {
  resetManualForm();
  document.getElementById("manual-file-hash").value = item.file_hash;
  document.getElementById("manual-hash-label").textContent =
    `レシート ${item.file_hash.slice(0, 8)} に紐付け`;
  if (item.paid_at) {
    document.getElementById("manual-at").value = String(item.paid_at).slice(0, 16);
  }
  if (item.amount) {
    document.getElementById("manual-amount").value = item.amount;
  }
  document.getElementById("manual-amount").focus();
  showDetail(item.file_hash);
}

async function showDetail(fileHash) {
  const card = document.getElementById("detail-card");
  card.hidden = false;
  const img = document.getElementById("detail-image");
  img.src = `/api/v1/files/${fileHash}/image?preview=1`;
  img.onclick = () => window.open(`/api/v1/files/${fileHash}/image`, "_blank");
  const res = await apiFetch(`${API}/detail/${fileHash}`);
  const linesEl = document.getElementById("detail-lines");
  if (!res.ok) {
    linesEl.textContent = `OCR結果の取得に失敗しました (Status ${res.status})`;
    return;
  }
  const data = await res.json();
  linesEl.textContent = (data.lines || [])
    .map((l) => l.line_text + (l.spans ? `\n  [${l.spans}]` : ""))
    .join("\n");
  card.scrollIntoView();
}

function startEditManual(item) {
  editingManualId = item.id;
  document.getElementById("manual-at").value = String(item.paid_at).slice(0, 16);
  document.getElementById("manual-amount").value = item.amount;
  document.getElementById("manual-note").value = item.note || "";
  document.getElementById("manual-bonus").checked = !!item.is_bonus;
  document.getElementById("manual-file-hash").value = item.file_hash || "";
  document.getElementById("manual-hash-label").textContent = item.file_hash
    ? `レシート ${item.file_hash.slice(0, 8)} に紐付け`
    : "";
  document.getElementById("manual-save").textContent = "保存";
  document.getElementById("manual-cancel").hidden = false;
  if (item.file_hash) showDetail(item.file_hash);
}

function resetManualForm() {
  editingManualId = null;
  document.getElementById("manual-at").value = "";
  document.getElementById("manual-amount").value = "";
  document.getElementById("manual-note").value = "";
  document.getElementById("manual-bonus").checked = false;
  document.getElementById("manual-file-hash").value = "";
  document.getElementById("manual-hash-label").textContent = "";
  document.getElementById("manual-save").textContent = "追加";
  document.getElementById("manual-cancel").hidden = true;
}

async function saveManual() {
  const at = document.getElementById("manual-at").value;
  const amount = Number(document.getElementById("manual-amount").value);
  if (!at || !amount) return;
  const body = {
    paid_at: `${at}:00+09:00`,
    amount,
    note: document.getElementById("manual-note").value || null,
    is_bonus: document.getElementById("manual-bonus").checked,
    file_hash: document.getElementById("manual-file-hash").value || null,
  };
  const path = editingManualId ? `${API}/manual/${editingManualId}` : `${API}/manual`;
  const method = editingManualId ? "PUT" : "POST";
  await apiFetch(path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  resetManualForm();
  load();
}

async function saveTarget() {
  const amount = Number(document.getElementById("target-input").value);
  if (!amount || !currentMonth) return;
  await apiFetch(`${API}/target`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ month: currentMonth, target_amount: amount }),
  });
  load();
}

async function uploadFiles() {
  const fileInput = document.getElementById("upload-files");
  const button = document.getElementById("upload-button");
  const messageEl = document.getElementById("upload-message");
  if (!fileInput.files || fileInput.files.length === 0) {
    messageEl.textContent = "ファイルを選択してください。";
    return;
  }
  const formData = new FormData();
  for (const file of fileInput.files) {
    formData.append("files", file, file.name);
  }
  button.disabled = true;
  button.textContent = "アップロード中…";
  try {
    const res = await apiFetch("/api/v1/ingest?trigger_pipeline=true", {
      method: "POST",
      body: formData,
    });
    messageEl.textContent = res.ok
      ? "受け付けました。処理が終わったら再読み込みしてください。"
      : `アップロードに失敗しました (Status ${res.status})`;
    if (res.ok) fileInput.value = "";
  } catch (e) {
    if (e.message !== "unauthorized") {
      messageEl.textContent = `通信エラー: ${e.message}`;
    }
  } finally {
    button.disabled = false;
    button.textContent = "選択したファイルをアップロード";
  }
}

document.addEventListener("DOMContentLoaded", () => {
  load();
  document.getElementById("prev-month").addEventListener("click", () => {
    currentMonth = shiftMonth(currentMonth, -1);
    load();
  });
  document.getElementById("next-month").addEventListener("click", () => {
    currentMonth = shiftMonth(currentMonth, 1);
    load();
  });
  document.getElementById("target-save").addEventListener("click", saveTarget);
  document.getElementById("manual-save").addEventListener("click", saveManual);
  document.getElementById("manual-cancel").addEventListener("click", resetManualForm);
  document.getElementById("upload-button").addEventListener("click", uploadFiles);
  document.querySelectorAll(".sort-button").forEach((button) => {
    button.addEventListener("click", () => {
      if (sortKey === button.dataset.sortKey) {
        sortDirection *= -1;
      } else {
        sortKey = button.dataset.sortKey;
        sortDirection = -1;
      }
      renderItems();
    });
  });
  document.getElementById("detail-close").addEventListener("click", () => {
    document.getElementById("detail-card").hidden = true;
  });
});
