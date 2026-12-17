"use strict";

const TOKEN_STORAGE_KEY = "ksms.mobile.api-token";
const ACCESS_KEY_STORAGE_KEY = "ksms.mobile.access-key";
const API_URL_STORAGE_KEY = "ksms.mobile.api-url";
const COMMENT_DEFAULT = "перемещение ДС ";
const state = {
  apiToken: "",
  accessKey: "",
  apiUrl: "",
  employees: [],
  employeesLoaded: false,
};

const cashScreen = document.querySelector("#cash-screen");
const transferScreen = document.querySelector("#transfer-screen");
const settingsDialog = document.querySelector("#settings-dialog");
const settingsForm = document.querySelector("#settings-form");
const tokenInput = document.querySelector("#api-token");
const accessKeyInput = document.querySelector("#server-key");
const apiUrlInput = document.querySelector("#api-url");
const rememberTokenInput = document.querySelector("#remember-token");
const cashList = document.querySelector("#cash-list");
const cashNotice = document.querySelector("#cash-notice");
const transferNotice = document.querySelector("#transfer-notice");
const refreshButton = document.querySelector("#cash-refresh");
const employeeSelect = document.querySelector("#employee");
const transferButton = document.querySelector("#transfer-submit");

function readStoredValue(key) {
  return localStorage.getItem(key) || sessionStorage.getItem(key) || "";
}

function restoreSettings() {
  state.apiToken = readStoredValue(TOKEN_STORAGE_KEY);
  state.accessKey = readStoredValue(ACCESS_KEY_STORAGE_KEY);
  state.apiUrl = localStorage.getItem(API_URL_STORAGE_KEY) || "";
  tokenInput.value = state.apiToken;
  accessKeyInput.value = state.accessKey;
  apiUrlInput.value = state.apiUrl;
  rememberTokenInput.checked = Boolean(localStorage.getItem(TOKEN_STORAGE_KEY));
}

function openSettings() {
  tokenInput.value = state.apiToken;
  accessKeyInput.value = state.accessKey;
  apiUrlInput.value = state.apiUrl;
  if (!settingsDialog.open) {
    settingsDialog.showModal();
  }
}

function saveValue(key, value, remember) {
  localStorage.removeItem(key);
  sessionStorage.removeItem(key);
  if (!value) {
    return;
  }
  (remember ? localStorage : sessionStorage).setItem(key, value);
}

function clearSavedData() {
  localStorage.removeItem(TOKEN_STORAGE_KEY);
  localStorage.removeItem(ACCESS_KEY_STORAGE_KEY);
  localStorage.removeItem(API_URL_STORAGE_KEY);
  sessionStorage.removeItem(TOKEN_STORAGE_KEY);
  sessionStorage.removeItem(ACCESS_KEY_STORAGE_KEY);
  state.apiToken = "";
  state.accessKey = "";
  state.apiUrl = "";
  state.employees = [];
  state.employeesLoaded = false;
  tokenInput.value = "";
  accessKeyInput.value = "";
  apiUrlInput.value = "";
  rememberTokenInput.checked = false;
  employeeSelect.replaceChildren(new Option("Добавьте API-токен", ""));
  cashList.replaceChildren();
  setNotice(cashNotice, "Добавьте API-токен в настройках, чтобы загрузить данные.");
  setNotice(transferNotice, "");
}

function setNotice(element, message, kind = "") {
  element.textContent = message;
  element.classList.remove("error", "success");
  if (kind) {
    element.classList.add(kind);
  }
}

async function parseApiResponse(response) {
  const responseBody = await response.text();
  let payload = {};
  let isJson = false;
  try {
    payload = responseBody ? JSON.parse(responseBody) : {};
    isJson = true;
  } catch {
    // Keep the response body available for useful proxy and hosting errors.
  }
  if (!payload || typeof payload !== "object") {
    payload = {};
  }
  if (payload.error && typeof payload.error === "object") {
    payload.error = payload.error.message || JSON.stringify(payload.error);
  } else if (!isJson && !response.ok) {
    const snippet = responseBody.slice(0, 200);
    payload.error = `HTTP ${response.status}${snippet ? `: ${snippet}` : ""}`;
  }
  if (!response.ok) {
    const error = new Error(payload.error || `HTTP ${response.status}`);
    error.status = response.status;
    throw error;
  }
  if (!isJson) {
    throw new Error(
      `Invalid JSON response (HTTP ${response.status}): ${responseBody.slice(0, 200)}`,
    );
  }
  return payload;
}

function apiRequestUrl(path) {
  const customBaseUrl = state.apiUrl.trim();
  const baseUrl = (customBaseUrl || `${window.location.origin}${window.location.pathname}`)
    .replace(/\/+$/, "");
  const separator = baseUrl.includes("?") ? "&" : "?";
  return `${baseUrl}${separator}route=${encodeURIComponent(path)}`;
}

async function apiRequest(path, options = {}) {
  if (!state.apiToken) {
    openSettings();
    throw new Error("Сначала добавьте API-токен в настройках.");
  }
  const headers = new Headers(options.headers || {});
  headers.set("X-Ms-Token", state.apiToken);
  headers.set("Accept", "application/json");
  if (options.body) {
    headers.set("Content-Type", "application/json");
  }

  const response = await fetch(apiRequestUrl(path), {
    ...options,
    headers,
    cache: "no-store",
    credentials: "omit",
  });
  return parseApiResponse(response);
}

function formatCurrency(value) {
  const amount = Number(value);
  if (!Number.isFinite(amount)) {
    return "—";
  }
  return `${new Intl.NumberFormat("ru-RU", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(amount)} ₽`;
}

function renderCashBalances(balances) {
  const fragment = document.createDocumentFragment();
  for (const item of balances) {
    const row = document.createElement("li");
    row.className = "cash-row";
    const city = document.createElement("span");
    city.className = "cash-city";
    city.textContent = item.city;
    const amount = document.createElement("span");
    amount.className = "cash-value";
    amount.textContent = formatCurrency(item.balance);
    row.append(city, amount);
    fragment.append(row);
  }
  cashList.replaceChildren(fragment);
}

async function loadCashBalances() {
  if (!state.apiToken) {
    setNotice(cashNotice, "Добавьте API-токен в настройках, чтобы загрузить данные.");
    return;
  }
  refreshButton.classList.add("is-loading");
  refreshButton.disabled = true;
  setNotice(cashNotice, "Загружаем остатки наличных…");
  try {
    const result = await apiRequest("/api/cash-balances", {
      method: "POST",
      body: JSON.stringify({}),
    });
    renderCashBalances(result.balances || []);
    setNotice(cashNotice, "Данные обновлены.", "success");
    document.querySelector("#cash-updated").textContent =
      `Обновлено: ${new Intl.DateTimeFormat("ru-RU", {
        hour: "2-digit",
        minute: "2-digit",
      }).format(new Date())}`;
  } catch (error) {
    setNotice(cashNotice, error.message, "error");
  } finally {
    refreshButton.classList.remove("is-loading");
    refreshButton.disabled = false;
  }
}

async function loadCities() {
  try {
    const response = await fetch(apiRequestUrl("/api/health"), { cache: "no-store" });
    const result = await parseApiResponse(response);
    const fragment = document.createDocumentFragment();
    for (const city of result.cities || []) {
      fragment.append(new Option(city, city));
    }
    document.querySelector("#source-city").replaceChildren(fragment);
  } catch (error) {
    setNotice(transferNotice, error.message, "error");
  }
}

async function loadEmployees(force = false) {
  if (!state.apiToken) {
    employeeSelect.replaceChildren(new Option("Добавьте API-токен", ""));
    return;
  }
  if (state.employeesLoaded && !force) {
    return;
  }
  employeeSelect.replaceChildren(new Option("Загрузка сотрудников…", ""));
  try {
    const result = await apiRequest("/api/employees", { method: "GET" });
    state.employees = result.employees || [];
    state.employeesLoaded = true;
    const fragment = document.createDocumentFragment();
    fragment.append(new Option("Выберите сотрудника", ""));
    for (const employee of state.employees) {
      fragment.append(new Option(employee.name, employee.id));
    }
    employeeSelect.replaceChildren(fragment);
    setNotice(transferNotice, "");
  } catch (error) {
    employeeSelect.replaceChildren(new Option("Не удалось загрузить сотрудников", ""));
    setNotice(transferNotice, error.message, "error");
  }
}

function switchScreen(screenId) {
  const isCash = screenId === "cash-screen";
  cashScreen.hidden = !isCash;
  transferScreen.hidden = isCash;
  for (const button of document.querySelectorAll(".nav-button")) {
    const active = button.dataset.screen === screenId;
    button.classList.toggle("active", active);
    if (active) {
      button.setAttribute("aria-current", "page");
    } else {
      button.removeAttribute("aria-current");
    }
  }
  if (isCash) {
    if (!cashList.childElementCount) {
      loadCashBalances();
    }
  } else {
    loadEmployees();
  }
}

async function submitTransfer(event) {
  event.preventDefault();
  if (!state.apiToken) {
    openSettings();
    return;
  }
  const payload = {
    city: document.querySelector("#source-city").value,
    employee_id: employeeSelect.value,
    amount: document.querySelector("#amount").value.trim(),
    comment: document.querySelector("#comment").value,
  };
  transferButton.disabled = true;
  transferButton.textContent = "Проводим…";
  setNotice(transferNotice, "Создаём один исходящий платёж…");
  try {
    const result = await apiRequest("/api/transfer", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    document.querySelector("#amount").value = "";
    setNotice(
      transferNotice,
      `Платёж № ${result.name || "создан"} на сумму ${formatCurrency(result.sum)}.`,
      "success",
    );
  } catch (error) {
    const uncertainty = error.status >= 500
      ? " Проверьте раздел «Платежи» в МойСклад перед повторной отправкой."
      : "";
    setNotice(transferNotice, `${error.message}${uncertainty}`, "error");
  } finally {
    transferButton.disabled = false;
    transferButton.textContent = "Провести перемещение";
  }
}

document.querySelector("#settings-open").addEventListener("click", openSettings);
document.querySelector("#settings-close").addEventListener("click", () => settingsDialog.close());
document.querySelector("#settings-clear").addEventListener("click", () => {
  clearSavedData();
  settingsDialog.close();
});
settingsForm.addEventListener("submit", (event) => {
  event.preventDefault();
  state.apiToken = tokenInput.value.trim();
  state.accessKey = accessKeyInput.value.trim();
  state.apiUrl = apiUrlInput.value.trim();
  const remember = rememberTokenInput.checked;
  saveValue(TOKEN_STORAGE_KEY, state.apiToken, remember);
  saveValue(ACCESS_KEY_STORAGE_KEY, state.accessKey, remember);
  if (state.apiUrl) {
    localStorage.setItem(API_URL_STORAGE_KEY, state.apiUrl);
  } else {
    localStorage.removeItem(API_URL_STORAGE_KEY);
  }
  state.employeesLoaded = false;
  settingsDialog.close();
  if (!cashScreen.hidden) {
    loadCashBalances();
  } else {
    loadEmployees(true);
  }
});
for (const button of document.querySelectorAll(".nav-button")) {
  button.addEventListener("click", () => switchScreen(button.dataset.screen));
}
refreshButton.addEventListener("click", loadCashBalances);
document.querySelector("#transfer-form").addEventListener("submit", submitTransfer);
document.querySelector("#comment").value = COMMENT_DEFAULT;
restoreSettings();
loadCities();

if ("serviceWorker" in navigator) {
  const isFunctionRoutedPage =
    new URLSearchParams(window.location.search).has("route");
  const serviceWorkerUrl = isFunctionRoutedPage
    ? `${window.location.origin}${window.location.pathname}?route=%2Fsw.js`
    : "/sw.js";
  navigator.serviceWorker.register(serviceWorkerUrl).catch(() => {
    // The app remains usable online when service-worker installation is blocked.
  });
}
