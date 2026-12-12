"use strict";
const get = (id) => document.getElementById(id);
const note = {
  STANDARD: "Базовые вероятности, без Council и симуляции.",
  ADVANCED: "Базовая модель и проверки Council.",
  EXPERT: "Council и ограниченная симуляция счёта.",
  GENESIS: "Глубокий режим и сопоставление моделей при наличии подходящих замороженных fits.",
};
const pct = (p) => new Intl.NumberFormat("ru", { style: "percent", maximumFractionDigits: 2 }).format(p);
function make(tag, text, parent, className) {
  const e = document.createElement(tag); e.textContent = text; if (className) e.className = className;
  parent.append(e); return e;
}
async function asJSON(response) {
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Не удалось выполнить запрос");
  return data;
}
async function refreshWorker() {
  const el = get("worker-status");
  try {
    const receipt = await asJSON(await fetch("/api/worker-status"));
    const labels = {CHECKED: "очередь проверена", INPUT_ATTENTION: "есть входы для проверки",
      NO_JOBS: "очередь пуста", POLL_UNAVAILABLE: "проверка не выполнена"};
    if (!receipt.at) {
      el.textContent = receipt.status === "BAD_RECEIPT" ? "Некорректная запись исполнителя." :
        "Нет записи о проверке очереди. Это не свидетельство фоновой работы.";
      return;
    }
    const time = new Date(receipt.at).toLocaleString("ru", {timeZone: "Europe/Kyiv"});
    const counts = Object.entries(receipt.outcomes).map(([name,n]) => name + ": " + n).join(" · ");
    el.textContent = "Последняя проверка очереди: " + time + " Киев · " + labels[receipt.status] +
      (counts ? " · " + counts : "");
  } catch (_) { el.textContent = "Запись исполнителя недоступна."; }
}
async function refresh() {
  void refreshWorker();
  const cards = get("cards");
  try {
    const data = await asJSON(await fetch("/api/journal"));
    cards.replaceChildren();
    if (!data.archive.length && !data.local.length) make("p", "Пока нет записей.", cards);
    for (const [title, items] of [["Архив", data.archive], ["Этот журнал", data.local]]) {
      for (const row of items) {
        const card = make("article", "", cards, "card");
        make("p", title + (row.synthetic ? " · СИНТЕТИКА" : " · реальные данные"), card, "tag");
        make("h3", row.name, card);
        make("p", new Date(row.match.kickoff).toLocaleString("ru", {timeZone: "Europe/Kyiv"}) + " Киев", card, "muted");
        make("p", row.state, card);
        const p = row.probabilities;
        make("p", "П1 " + pct(p.HOME) + " · X " + pct(p.DRAW) + " · П2 " + pct(p.AWAY), card, "probs");
        if (row.score) {
          const s = row.score;
          make("p", s.regulation_score.join(":") + " · Brier " + s.brier_sum_1x2.toFixed(3) +
            " · Log Loss " + s.log_loss.toFixed(3), card);
        }
      }
    }
  } catch (error) { cards.replaceChildren(); make("p", error.message, cards); }
}
async function load(file) {
  if (!file) throw new Error("Выбери обязательный файл JSON");
  if (file.size > 690000) throw new Error("Слишком большой JSON");
  // File.text() strips a leading UTF-8 BOM and replaces invalid bytes.
  // Fatal decoding + preserving BOM round-trips every accepted byte through
  // JSON transport and the server's UTF-8 encoding, without changing the API.
  try {
    return new TextDecoder("utf-8", {fatal: true, ignoreBOM: true}).decode(await file.arrayBuffer());
  } catch (_) {
    throw new Error("JSON должен быть корректным UTF-8; файл не отправлен");
  }
}
async function submit(which) {
  const buttons = ["calculate", "seal", "score"].map(get);
  for (const b of buttons) b.disabled = true;
  get("result").textContent = "Обработка…"; get("raw").hidden = true;
  try {
    const payload = {action: which};
    if (which === "score") payload.ft = await load(get("ft").files[0]);
    else {
      payload.sports = await load(get("sports").files[0]);
      if (which === "seal") payload.schedule = await load(get("schedule").files[0]);
      else {
        payload.mode = get("mode").value;
        if (payload.mode === "GENESIS") {
          if (get("season").value) payload.season = Number(get("season").value);
          if (get("artifacts").files.length) payload.artifacts = await Promise.all(Array.from(get("artifacts").files).map(load));
        }
      }
    }
    const data = await asJSON(await fetch("/api/action", {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload)
    }));
    const p = data.r0?.forecast?.outcomes;
    get("result").textContent = (data.synthetic ? "СИНТЕТИКА · " : "") + (data.status || "Оценка записана") +
      (p ? " · П1 " + pct(p.HOME) + " · X " + pct(p.DRAW) + " · П2 " + pct(p.AWAY) : "") +
      (data.matched_comparison?.status ? " · сравнение: " + data.matched_comparison.status : "");
    get("raw").textContent = JSON.stringify(data, null, 2); get("raw").hidden = false;
    if (which !== "run") await refresh();
  } catch (error) { get("result").textContent = "Отказ: " + error.message; }
  finally { for (const b of buttons) b.disabled = false; }
}
function chooseMode() { const mode = get("mode").value; get("mode-note").textContent = note[mode]; get("fits").hidden = mode !== "GENESIS"; }
get("mode").addEventListener("change", chooseMode);
get("refresh").addEventListener("click", refresh);
for (const [button, which] of [["calculate","run"],["seal","seal"],["score","score"]])
  get(button).addEventListener("click", () => submit(which));
chooseMode(); refresh();
