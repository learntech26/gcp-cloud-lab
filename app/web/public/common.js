// Shared helpers for the SPA: config, auth header, fetch wrapper.
const App = {
  config: { authMode: "header" },
  async init() {
    try { this.config = await (await fetch("/config.json")).json(); } catch (_) {}
    const userBox = document.getElementById("user");
    const tokenBox = document.getElementById("token");
    if (userBox) {
      userBox.value = localStorage.getItem("user") || "demo";
      userBox.addEventListener("change", () => localStorage.setItem("user", userBox.value.trim()));
    }
    if (tokenBox) {
      tokenBox.value = localStorage.getItem("token") || "";
      tokenBox.addEventListener("change", () => localStorage.setItem("token", tokenBox.value.trim()));
    }
    document.querySelectorAll("[data-auth]").forEach(el => {
      el.hidden = el.dataset.auth !== this.config.authMode;
    });
  },
  headers(extra = {}) {
    const h = { ...extra };
    if (this.config.authMode === "jwt") {
      const t = localStorage.getItem("token");
      if (t) h["Authorization"] = "Bearer " + t;
    } else {
      h["X-User"] = localStorage.getItem("user") || "demo";
    }
    return h;
  },
  async api(path, { method = "GET", body, form } = {}) {
    const opts = { method, headers: this.headers() };
    if (form) opts.body = form;
    else if (body !== undefined) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    const res = await fetch("/api" + path, opts);
    if (!res.ok) {
      let detail = res.statusText;
      try { detail = (await res.json()).detail || detail; } catch (_) {}
      throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
    }
    return res.status === 204 ? null : res.json();
  },
  esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  },
  toast(msg, isError = false) {
    const t = document.getElementById("toast");
    if (!t) return alert(msg);
    t.textContent = msg; t.className = isError ? "toast error" : "toast"; t.hidden = false;
    setTimeout(() => (t.hidden = true), 3500);
  },
};
