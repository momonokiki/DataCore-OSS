// アップロードページ
// 最終アップロード日時の表示と、ファイルの投入。
// 認証は httpOnly Cookie で自動で付くため、JS はトークンを扱わない。

function formatDateTime(iso) {
  if (!iso) return "―";
  return String(iso).replace("T", " ").slice(0, 16);
}

async function loadLastUploads() {
  const overallEl = document.getElementById("last-upload-overall");
  const addonsEl = document.getElementById("last-upload-addons");
  const messageEl = document.getElementById("last-upload-message");
  messageEl.textContent = "";

  try {
    const res = await apiFetch("/api/v1/uploads/last");
    if (!res.ok) {
      messageEl.textContent =
        `最終アップロード日時の取得に失敗しました (Status ${res.status})`;
      return;
    }
    const data = await res.json();
    overallEl.textContent = formatDateTime(data.overall_last_uploaded_at);

    addonsEl.replaceChildren();
    (data.addons || []).forEach((addon) => {
      const row = document.createElement("div");
      row.className = "row";

      const left = document.createElement("span");
      const name = document.createElement("span");
      name.className = "row-name";
      name.textContent = addon.display_name || addon.addon_name || "";
      const files = document.createElement("span");
      files.className = "row-files";
      files.textContent = (addon.files_on_last_day || []).join("、");
      left.append(name, files);

      const right = document.createElement("span");
      right.textContent = formatDateTime(addon.last_uploaded_at);

      row.append(left, right);
      addonsEl.appendChild(row);
    });
  } catch (e) {
    if (e.message !== "unauthorized") {
      messageEl.textContent = `バックエンドとの通信に失敗しました: ${e.message}`;
    }
  }
}

function showResult(message, files) {
  const card = document.getElementById("result-card");
  const messageEl = document.getElementById("ingest-message");
  const resultsEl = document.getElementById("upload-results");
  card.hidden = false;
  messageEl.textContent = message;

  resultsEl.replaceChildren();
  (files || []).forEach((file) => {
    const item = document.createElement("div");
    item.className = "result-item";

    const left = document.createElement("span");
    const name = document.createElement("span");
    name.className = "file-name";
    name.textContent = file.filename || "";
    const hash = document.createElement("span");
    hash.className = "file-hash";
    hash.textContent = file.file_hash || "";
    left.append(name, hash);

    const badge = document.createElement("span");
    badge.className = "tag tag-sky";
    badge.textContent = file.status || "";

    item.append(left, badge);
    resultsEl.appendChild(item);
  });
}

async function uploadFiles() {
  const fileInput = document.getElementById("upload-files");
  const button = document.getElementById("upload-button");

  if (!fileInput.files || fileInput.files.length === 0) {
    showResult("ファイルを選択してください。", []);
    return;
  }

  // チェックボックスの状態を送信の瞬間に直接読む
  const isFinance = document.getElementById("opt-finance").checked;
  const isGpx = document.getElementById("opt-gpx").checked;
  const triggerPipeline = document.getElementById("opt-pipeline").checked;

  const formData = new FormData();
  for (const file of fileInput.files) {
    formData.append("files", file, file.name);
  }

  let endpoint = "/api/v1/ingest";
  if (isFinance) endpoint = "/api/v1/finance";
  else if (isGpx) endpoint = "/api/v1/gpx";
  else endpoint += `?trigger_pipeline=${triggerPipeline}`;

  button.disabled = true;
  button.textContent = "アップロード中…";
  try {
    const res = await apiFetch(endpoint, { method: "POST", body: formData });
    const body = await res.text();
    let data = {};
    try {
      data = JSON.parse(body);
    } catch {
      // JSON でない応答はそのまま表示する
    }

    if (!res.ok) {
      showResult(
        `アップロードに失敗しました (Status ${res.status}): ${data.detail || body}`,
        []
      );
      return;
    }

    showResult(data.message || "アップロードを受け付けました。", data.files);
    fileInput.value = "";
    loadLastUploads();
  } catch (e) {
    if (e.message !== "unauthorized") {
      showResult(`通信エラー: ${e.message}`, []);
    }
  } finally {
    button.disabled = false;
    button.textContent = "選択したファイルをアップロード";
  }
}

document.addEventListener("DOMContentLoaded", () => {
  loadLastUploads();
  document
    .getElementById("upload-button")
    .addEventListener("click", uploadFiles);
});
