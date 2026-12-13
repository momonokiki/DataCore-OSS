// 管理ページ
// 周期ジョブの状態表示と手動実行。
// 認証は httpOnly Cookie で自動で付くため、JS はトークンを扱わない。

const STATUS_LABELS = {
  ok: ["正常", "badge-ok"],
  anomaly: ["異常あり", "badge-anomaly"],
  failed: ["失敗", "badge-failed"],
  running: ["実行中", "badge-running"],
  never_run: ["未実行", "badge-never"],
};

// ISO 時刻を JST の "YYYY-MM-DD HH:MM" にする
function formatJst(iso) {
  if (!iso) return "―";
  const parts = new Intl.DateTimeFormat("ja-JP", {
    timeZone: "Asia/Tokyo",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(new Date(iso));
  const get = (type) => parts.find((p) => p.type === type).value;
  return `${get("year")}-${get("month")}-${get("day")} ${get("hour")}:${get("minute")}`;
}

// 次回予定は秒以下を切り上げて表示する。
// API の計算値は本来の発火時刻より手前になるため（誤差はマイナス側のみ）。
function formatNextRun(iso) {
  if (!iso) return "―";
  const dt = new Date(iso);
  if (dt.getSeconds() || dt.getMilliseconds()) {
    dt.setMinutes(dt.getMinutes() + 1);
  }
  dt.setSeconds(0, 0);
  return formatJst(dt.toISOString());
}

function summaryText(summary) {
  if (!summary) return "";
  const parts = [];
  if ("checked_count" in summary) parts.push(`確認 ${summary.checked_count}件`);
  if ("missing_count" in summary) parts.push(`欠落 ${summary.missing_count}件`);
  if ("hash_mismatch_count" in summary)
    parts.push(`不一致 ${summary.hash_mismatch_count}件`);
  if ("orphan_count" in summary) parts.push(`孤児 ${summary.orphan_count}件`);
  return parts.join(" / ");
}

function jobRow(label, value) {
  const row = document.createElement("div");
  row.className = "job-row";
  const labelEl = document.createElement("span");
  labelEl.className = "label";
  labelEl.textContent = label;
  const valueEl = document.createElement("span");
  valueEl.textContent = value;
  row.append(labelEl, valueEl);
  return row;
}

function renderJob(job) {
  const el = document.createElement("div");
  el.className = "job";

  const head = document.createElement("div");
  head.className = "job-head";
  const name = document.createElement("span");
  name.className = "job-name";
  name.textContent = job.display_name || job.job_name;
  const [label, badgeClass] = STATUS_LABELS[job.status] || ["不明", "badge-never"];
  const badge = document.createElement("span");
  badge.className = `tag ${badgeClass}`;
  badge.textContent = label;
  head.append(name, badge);
  el.appendChild(head);

  const lastRun = job.last_run || {};
  let lastRunText = "―";
  if (lastRun.started_at) {
    lastRunText = lastRun.finished_at
      ? `${formatJst(lastRun.started_at)} 〜 ${formatJst(lastRun.finished_at)}`
      : `${formatJst(lastRun.started_at)} 〜 (実行中)`;
  }
  el.appendChild(jobRow("最終実行", lastRunText));

  const summary = summaryText(lastRun.summary);
  if (summary) el.appendChild(jobRow("結果", summary));

  el.appendChild(jobRow("次回予定", formatNextRun(job.next_run_at)));

  const isOverdue =
    job.next_run_at &&
    new Date(job.next_run_at) < new Date() &&
    !job.is_running;
  if (isOverdue) {
    const warn = document.createElement("p");
    warn.className = "overdue";
    warn.textContent = "⚠ 予定を過ぎても実行されていません";
    el.appendChild(warn);
  }

  if (lastRun.error_message) {
    const err = document.createElement("p");
    err.className = "job-error";
    err.textContent = lastRun.error_message;
    el.appendChild(err);
  }

  const button = document.createElement("button");
  button.className = "run-button";
  button.textContent = "今すぐ実行";
  button.disabled = Boolean(job.is_running);
  button.addEventListener("click", () => runJob(job.job_name, button));
  el.appendChild(button);

  return el;
}

async function loadStatus() {
  const jobsEl = document.getElementById("jobs");
  const errorEl = document.getElementById("maintenance-error");
  const reloadButton = document.getElementById("reload-button");
  errorEl.textContent = "";
  reloadButton.disabled = true;

  try {
    const res = await apiFetch("/api/v1/maintenance/status");
    if (!res.ok) {
      errorEl.textContent =
        `周期ジョブの状態取得に失敗しました (Status ${res.status})`;
      return;
    }
    const data = await res.json();
    jobsEl.replaceChildren();
    (data.jobs || []).forEach((job) => jobsEl.appendChild(renderJob(job)));
  } catch (e) {
    if (e.message !== "unauthorized") {
      errorEl.textContent = `バックエンドとの通信に失敗しました: ${e.message}`;
    }
  } finally {
    reloadButton.disabled = false;
  }
}

async function runJob(jobName, button) {
  const messageEl = document.getElementById("maintenance-message");
  const errorEl = document.getElementById("maintenance-error");
  messageEl.textContent = "";
  errorEl.textContent = "";
  button.disabled = true;

  try {
    const res = await apiFetch(
      `/api/v1/maintenance/jobs/${encodeURIComponent(jobName)}/run`,
      { method: "POST" }
    );
    if (res.status === 202) {
      messageEl.textContent =
        "投入しました。実行が終わったら「更新」で状態を確認してください。";
      // 実行記録が作られるのを待って状態を取り直す
      setTimeout(loadStatus, 1000);
    } else {
      const body = await res.text();
      errorEl.textContent = `投入に失敗しました (Status ${res.status}): ${body}`;
      button.disabled = false;
    }
  } catch (e) {
    if (e.message !== "unauthorized") {
      errorEl.textContent = `バックエンドとの通信に失敗しました: ${e.message}`;
    }
    button.disabled = false;
  }
}

document.addEventListener("DOMContentLoaded", () => {
  loadStatus();
  document
    .getElementById("reload-button")
    .addEventListener("click", loadStatus);
});
