// DataCore 共通スクリプト
// API 呼び出し、ログアウト、メニューの開閉、現在ページの表示。
// 各ページは <script src="/web/common.js"></script> で読み込む。

// API を呼ぶ。未ログイン（401）ならログイン画面へ飛ばす。
// 認証は httpOnly Cookie で自動で付くため、JS はトークンを扱わない。
async function apiFetch(path, options = {}) {
  const res = await fetch(path, {
    credentials: "same-origin",
    ...options,
  });
  if (res.status === 401) {
    const next = encodeURIComponent(location.pathname);
    location.href = `/web/login.html?next=${next}`;
    throw new Error("unauthorized");
  }
  return res;
}

async function logout() {
  await fetch("/api/v1/auth/logout", {
    method: "POST",
    credentials: "same-origin",
  });
  location.href = "/web/login.html";
}

document.addEventListener("DOMContentLoaded", () => {
  // ハンバーガーメニューの開閉
  const menuButton = document.getElementById("menu-button");
  const nav = document.querySelector(".site-nav");
  if (menuButton && nav) {
    menuButton.addEventListener("click", () => {
      nav.classList.toggle("open");
    });
  }

  // ログアウトボタン
  const logoutButton = document.getElementById("logout-button");
  if (logoutButton) {
    logoutButton.addEventListener("click", logout);
  }

  // 現在のページのメニュー項目を強調する
  document.querySelectorAll(".site-nav a").forEach((a) => {
    if (a.getAttribute("href") === location.pathname) {
      a.classList.add("active");
    }
  });
});
