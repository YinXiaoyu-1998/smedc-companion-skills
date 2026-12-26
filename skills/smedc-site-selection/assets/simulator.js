"use strict";
const form = document.querySelector("form");
const baseCase = JSON.parse(document.getElementById("params").textContent);
const output = document.querySelector("#sim-result");
const statusLine = document.querySelector("#sim-status");
function refresh() {
  const p = { ...baseCase };
  try {
    for (const field of form.querySelectorAll("input")) {
      if (!field.validity.valid) throw Error("请检查" + finance.labels[field.name]);
      p[field.name] = field.value === "" ? null : field.valueAsNumber;
    }
    output.innerHTML = renderResults(finance, p, finance.run(p), false);
    statusLine.textContent = Object.keys(p).some((k) => p[k] != (baseCase[k] ?? null))
      ? "假设已调整 · 首页与原评估保持不变"
      : "当前为原评估参数";
  } catch (err) {
    output.replaceChildren();
    statusLine.textContent = err.message;
  }
}
form.addEventListener("input", refresh);
form.addEventListener("reset", () => setTimeout(refresh, 0));
form.addEventListener("submit", (e) => e.preventDefault());
refresh();
const links = [...document.querySelectorAll("nav a")];
function position() {
  const current =
    links.filter((a) => document.querySelector(a.hash).getBoundingClientRect().top <= 100).pop() || links[0];
  for (const a of links) {
    if (a === current) a.setAttribute("aria-current", "location");
    else a.removeAttribute("aria-current");
  }
}
window.addEventListener("scroll", position, { passive: true });
position();
