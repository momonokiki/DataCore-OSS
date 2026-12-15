// 項目の対応表ページ: 文字列ルール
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


// ルール一覧の開閉
document.addEventListener("DOMContentLoaded", () => {
  const button = document.getElementById("toggle-rules-button");
  const wrap = document.getElementById("rules-wrap");
  if (!button || !wrap) return;
  button.addEventListener("click", () => {
    const hidden = wrap.style.display === "none";
    wrap.style.display = hidden ? "" : "none";
    button.textContent = hidden ? "畳む" : "開く";
  });
});
