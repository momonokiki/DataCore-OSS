// DataCore 共通スクリプト
// API 呼び出し、ログアウト、メニューの生成と開閉。
// 各ページは <script src="/web/common.js"></script> で読み込む。
// メニューの項目は HTML に書かず、サーバの宣言一覧から組み立てる。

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

  // メニューを宣言一覧から組み立てる
  if (nav) {
    apiFetch("/api/v1/pages")
      .then((res) => res.json())
      .then((pages) => {
        pages.forEach((page) => {
          const a = document.createElement("a");
          a.href = page.path;
          a.textContent = page.title;
          if (page.path === location.pathname) {
            a.classList.add("active");
          }
          nav.appendChild(a);
        });
      })
      .catch(() => {
        // 未ログイン時は apiFetch がログイン画面へ飛ばす。
        // それ以外の失敗ではメニューなしでページ自体は使えるようにする。
      });
  }
});
