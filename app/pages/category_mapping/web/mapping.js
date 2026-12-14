// 項目の対応表ページ
// 利用先の一覧を表示し、項目を選ぶと保存して月別集計を取り直す。
// 認証は httpOnly Cookie で自動で付くため、JS はトークンを扱わない。

// JSのエラーを画面にも出す（スマホではコンソールが見えないため）
window.addEventListener("error", (e) => {
  const el = document.getElementById("mapping-error");
  if (el) el.textContent = `JSエラー: ${e.message}`;
});

let categories = [];
let stores = [];

function formatYen(value) {
  return Math.round(value).toLocaleString("ja-JP") + "円";
}

function showError(message) {
  document.getElementById("mapping-error").textContent = message;
}

function renderMonthly(rows) {
  const table = document.getElementById("monthly-table");
  table.replaceChildren();

  const months = [...new Set(rows.map((r) => r.month))].sort();
  const byMonthCategory = new Map(
    rows.map((r) => [`${r.month}|${r.category}`, r.total_amount])
  );

  const thead = document.createElement("thead");
  const headRow = document.createElement("tr");
  ["月", ...categories, "合計"].forEach((label) => {
    const th = document.createElement("th");
    th.textContent = label;
    if (label !== "月") th.className = "amount";
    headRow.appendChild(th);
  });
  thead.appendChild(headRow);
  table.appendChild(thead);

  const tbody = document.createElement("tbody");
  // 新しい月を上に置く
  [...months].reverse().forEach((month) => {
    const tr = document.createElement("tr");
    const monthCell = document.createElement("td");
    monthCell.textContent = month.slice(0, 7);
    tr.appendChild(monthCell);

    let total = 0;
    categories.forEach((category) => {
      const value = byMonthCategory.get(`${month}|${category}`) || 0;
      // 収入と資金移動は支出ではないため合計に含めない
      if (category !== "収入" && category !== "資金移動") total += value;
      const td = document.createElement("td");
      td.className = "amount";
      td.textContent = value ? formatYen(value) : "―";
      tr.appendChild(td);
    });

    const totalCell = document.createElement("td");
    totalCell.className = "amount";
    totalCell.textContent = formatYen(total);
    tr.appendChild(totalCell);
    tbody.appendChild(tr);
  });
  table.appendChild(tbody);
}

function renderStores() {
  const table = document.getElementById("stores-table");
  const onlyOther = document.getElementById("only-other").checked;
  table.replaceChildren();

  const thead = document.createElement("thead");
  const headRow = document.createElement("tr");
  ["利用先", "件数", "合計金額", "最後", "項目"].forEach((label) => {
    const th = document.createElement("th");
    th.textContent = label;
    if (label === "件数" || label === "合計金額") th.className = "amount";
    headRow.appendChild(th);
  });
  thead.appendChild(headRow);
  table.appendChild(thead);

  const tbody = document.createElement("tbody");
  stores
    .filter((store) => !onlyOther || store.category === "その他")
    .forEach((store) => {
      const tr = document.createElement("tr");
      if (store.category === "その他") tr.className = "other-row";

      const nameCell = document.createElement("td");
      nameCell.className = "store-name";
      nameCell.textContent = store.store_name;
      tr.appendChild(nameCell);

      const countCell = document.createElement("td");
      countCell.className = "amount";
      countCell.textContent = store.tx_count;
      tr.appendChild(countCell);

      const amountCell = document.createElement("td");
      amountCell.className = "amount";
      amountCell.textContent = formatYen(store.total_amount);
      tr.appendChild(amountCell);

      const lastCell = document.createElement("td");
      lastCell.textContent = store.last_date;
      tr.appendChild(lastCell);

      const selectCell = document.createElement("td");
      const select = document.createElement("select");
      select.className = "category-select";
      categories.forEach((category) => {
        const option = document.createElement("option");
        option.value = category;
        option.textContent = category;
        option.selected = category === store.category;
        select.appendChild(option);
      });
      select.addEventListener("change", () =>
        updateCategory(store, select.value, select)
      );
      selectCell.appendChild(select);
      tr.appendChild(selectCell);

      tbody.appendChild(tr);
    });
  table.appendChild(tbody);

  const spendingStores = stores.filter(
    (s) => s.category !== "収入" && s.category !== "資金移動"
  );
  const totalAmount = spendingStores.reduce(
    (sum, s) => sum + Math.abs(s.total_amount),
    0
  );
  const classifiedAmount = spendingStores
    .filter((s) => s.category !== "その他")
    .reduce((sum, s) => sum + Math.abs(s.total_amount), 0);
  const ratio = totalAmount
    ? Math.round((classifiedAmount / totalAmount) * 100)
    : 0;
  document.getElementById("progress").textContent =
    `利用先 ${stores.length}件、金額ベースで ${ratio}% が分類済みです。`;
}

async function loadMonthly() {
  const res = await apiFetch("/api/v1/addon-app/category-mapping/monthly");
  if (!res.ok) throw new Error(`月別集計の取得に失敗しました (Status ${res.status})`);
  const data = await res.json();
  categories = data.categories;
  renderMonthly(data.rows);
}

async function loadStores() {
  const res = await apiFetch("/api/v1/addon-app/category-mapping/stores");
  if (!res.ok) throw new Error(`利用先一覧の取得に失敗しました (Status ${res.status})`);
  const data = await res.json();
  categories = data.categories;
  stores = data.stores;
  renderStores();
}

async function updateCategory(store, category, select) {
  const messageEl = document.getElementById("mapping-message");
  showError("");
  select.disabled = true;
  try {
    const res = await apiFetch("/api/v1/addon-app/category-mapping/stores/category", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ store_name: store.store_name, category }),
    });
    if (!res.ok) {
      const body = await res.text();
      showError(`保存に失敗しました (Status ${res.status}): ${body}`);
      select.value = store.category;
      return;
    }
    store.category = category;
    messageEl.textContent = `「${store.store_name}」を${category}に保存しました。`;
    renderStores();
    await loadMonthly();
  } catch (e) {
    if (e.message !== "unauthorized") {
      showError(`バックエンドとの通信に失敗しました: ${e.message}`);
      select.value = store.category;
    }
  } finally {
    select.disabled = false;
  }
}

async function addTag() {
  const input = document.getElementById("new-tag-name");
  const button = document.getElementById("add-tag-button");
  const messageEl = document.getElementById("mapping-message");
  const name = input.value.trim();
  if (!name) return;
  showError("");
  button.disabled = true;
  try {
    const res = await apiFetch("/api/v1/addon-app/category-mapping/categories", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
    if (!res.ok) {
      const body = await res.text();
      showError(`項目の追加に失敗しました (Status ${res.status}): ${body}`);
      return;
    }
    const data = await res.json();
    messageEl.textContent = data.added
      ? `項目「${name}」を追加しました。`
      : `項目「${name}」は既にあります。`;
    input.value = "";
    await loadStores();
    await loadMonthly();
  } catch (e) {
    if (e.message !== "unauthorized") {
      showError(`バックエンドとの通信に失敗しました: ${e.message}`);
    }
  } finally {
    button.disabled = false;
  }
}

document.addEventListener("DOMContentLoaded", async () => {
  // 古いHTMLがキャッシュに残っていても一覧表示は止めない
  const addTagButton = document.getElementById("add-tag-button");
  const newTagName = document.getElementById("new-tag-name");
  if (addTagButton) addTagButton.addEventListener("click", addTag);
  if (newTagName) {
    newTagName.addEventListener("keydown", (e) => {
      if (e.key === "Enter") addTag();
    });
  }
  document
    .getElementById("only-other")
    .addEventListener("change", renderStores);
  try {
    await loadStores();
    await loadMonthly();
  } catch (e) {
    if (e.message !== "unauthorized") showError(e.message);
  }
});
