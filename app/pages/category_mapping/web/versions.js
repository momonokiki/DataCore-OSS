// 項目の対応表ページ: 保存と版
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

