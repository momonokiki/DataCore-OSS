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
      nameCell.textContent = store.by_rule ? `${store.store_name}（ルール）` : store.store_name;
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
  if (typeof renderRules === "function") renderRules();
}

async function loadStores() {
  const res = await apiFetch("/api/v1/addon-app/category-mapping/stores");
  if (!res.ok) throw new Error(`利用先一覧の取得に失敗しました (Status ${res.status})`);
  const data = await res.json();
  categories = data.categories;
  stores = data.stores;
  renderStores();
  if (typeof renderRules === "function") renderRules();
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
    await loadVersionStatus();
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
    await loadVersionStatus();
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

// ---------------------------------------------------------------------------
// 保存と版
// 変更はテーブルへ即時書き込まれる。「保存」は対応表をL1へ版として
// 入れること。未保存のままページを離れようとしたら確認する。
// ---------------------------------------------------------------------------

let unsaved = false;

function renderVersionStatus(status) {
  unsaved = status.unsaved;
  const el = document.getElementById("version-status");
  if (el) {
    el.textContent = unsaved
      ? "未保存の変更があります。"
      : "保存済みです。";
  }
  const select = document.getElementById("version-select");
  if (select) {
    select.replaceChildren();
    status.versions.forEach((v) => {
      const option = document.createElement("option");
      option.value = v.version_id;
      option.textContent = v.filename;
      select.appendChild(option);
    });
    const initial = document.createElement("option");
    initial.value = "initial";
    initial.textContent = "初期状態（収入・資金移動・その他）";
    select.appendChild(initial);
  }
}

async function loadVersionStatus() {
  const res = await apiFetch("/api/v1/addon-app/category-mapping/versions");
  if (!res.ok) throw new Error(`版の取得に失敗しました (Status ${res.status})`);
  renderVersionStatus(await res.json());
}

async function postVersionAction(path, body) {
  const res = await apiFetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(`失敗しました (Status ${res.status}): ${text}`);
  }
  renderVersionStatus(await res.json());
}

async function saveVersion() {
  await postVersionAction("/api/v1/addon-app/category-mapping/save");
  document.getElementById("mapping-message").textContent =
    "対応表を版として保存しました。";
}

async function discardChanges() {
  await postVersionAction("/api/v1/addon-app/category-mapping/discard");
  await loadStores();
  await loadMonthly();
}

async function restoreVersion() {
  const select = document.getElementById("version-select");
  if (!select || !select.value) return;
  if (!window.confirm("選んだ版へ戻します。現在の内容は未保存の状態になります。")) {
    return;
  }
  await postVersionAction("/api/v1/addon-app/category-mapping/restore", {
    version_id: select.value,
  });
  await loadStores();
  await loadMonthly();
}

window.addEventListener("beforeunload", (e) => {
  if (unsaved) {
    e.preventDefault();
    e.returnValue = "";
  }
});

// サイト内リンクは横取りして、保存する／保存しない／キャンセルを確認する
document.addEventListener("click", async (e) => {
  const link = e.target.closest("a[href]");
  if (!link || !unsaved) return;
  const href = link.getAttribute("href");
  if (!href || href.startsWith("#")) return;
  e.preventDefault();
  if (window.confirm("未保存の変更があります。保存して移動しますか？")) {
    try {
      await saveVersion();
      window.location.href = href;
    } catch (err) {
      showError(err.message);
    }
  } else if (
    window.confirm("保存せず、最後の版へ戻して移動しますか？")
  ) {
    try {
      await discardChanges();
      window.location.href = href;
    } catch (err) {
      showError(err.message);
    }
  }
});

document.addEventListener("DOMContentLoaded", () => {
  const saveButton = document.getElementById("save-button");
  const discardButton = document.getElementById("discard-button");
  const restoreButton = document.getElementById("restore-button");
  if (saveButton) {
    saveButton.addEventListener("click", async () => {
      showError("");
      try {
        await saveVersion();
      } catch (e) {
        if (e.message !== "unauthorized") showError(e.message);
      }
    });
  }
  if (discardButton) {
    discardButton.addEventListener("click", async () => {
      if (!window.confirm("未保存の変更を破棄して最後の版へ戻しますか？")) {
        return;
      }
      showError("");
      try {
        await discardChanges();
      } catch (e) {
        if (e.message !== "unauthorized") showError(e.message);
      }
    });
  }
  if (restoreButton) {
    restoreButton.addEventListener("click", async () => {
      showError("");
      try {
        await restoreVersion();
      } catch (e) {
        if (e.message !== "unauthorized") showError(e.message);
      }
    });
  }
  loadVersionStatus().catch((e) => {
    if (e.message !== "unauthorized") showError(e.message);
  });
});

// ---------------------------------------------------------------------------
// 文字列ルール
// ---------------------------------------------------------------------------

let rules = [];

function renderRules() {
  const table = document.getElementById("rules-table");
  if (!table) return;
  table.replaceChildren();
  const tbody = document.createElement("tbody");
  rules.forEach((rule) => {
    const tr = document.createElement("tr");
    const patternCell = document.createElement("td");
    patternCell.textContent = rule.pattern;
    tr.appendChild(patternCell);
    const categoryCell = document.createElement("td");
    categoryCell.textContent = rule.category;
    tr.appendChild(categoryCell);
    const deleteCell = document.createElement("td");
    const button = document.createElement("button");
    button.textContent = "削除";
    button.addEventListener("click", () => deleteRule(rule.pattern));
    deleteCell.appendChild(button);
    tr.appendChild(deleteCell);
    tbody.appendChild(tr);
  });
  table.appendChild(tbody);

  const select = document.getElementById("rule-category");
  if (select && categories.length > 0) {
    const current = select.value;
    select.replaceChildren();
    categories.forEach((category) => {
      const option = document.createElement("option");
      option.value = category;
      option.textContent = category;
      select.appendChild(option);
    });
    if (categories.includes(current)) select.value = current;
  }
}

async function loadRules() {
  const res = await apiFetch("/api/v1/addon-app/category-mapping/rules");
  if (!res.ok) throw new Error(`ルールの取得に失敗しました (Status ${res.status})`);
  const data = await res.json();
  rules = data.rules;
  renderRules();
}

async function refreshAfterRuleChange() {
  await loadRules();
  await loadStores();
  await loadMonthly();
  await loadVersionStatus();
}

async function addRule() {
  const input = document.getElementById("rule-pattern");
  const select = document.getElementById("rule-category");
  const pattern = input.value.trim();
  if (!pattern) return;
  showError("");
  const res = await apiFetch("/api/v1/addon-app/category-mapping/rules", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ pattern, category: select.value }),
  });
  if (!res.ok) {
    showError(`ルールの保存に失敗しました (Status ${res.status})`);
    return;
  }
  input.value = "";
  await refreshAfterRuleChange();
}

async function deleteRule(pattern) {
  showError("");
  const res = await apiFetch("/api/v1/addon-app/category-mapping/rules/delete", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ pattern }),
  });
  if (!res.ok) {
    showError(`ルールの削除に失敗しました (Status ${res.status})`);
    return;
  }
  await refreshAfterRuleChange();
}

document.addEventListener("DOMContentLoaded", () => {
  const button = document.getElementById("add-rule-button");
  if (button) {
    button.addEventListener("click", () =>
      addRule().catch((e) => {
        if (e.message !== "unauthorized") showError(e.message);
      })
    );
  }
  loadRules().catch((e) => {
    if (e.message !== "unauthorized") showError(e.message);
  });
});
