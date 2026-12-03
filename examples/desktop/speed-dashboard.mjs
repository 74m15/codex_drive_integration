import {speedFiles, speedMetrics, speedRepetitions} from "./speed-benchmark.mjs";

const number = new Intl.NumberFormat("it", {maximumFractionDigits: 1});
const percent = new Intl.NumberFormat("it", {style: "percent", maximumFractionDigits: 2});

function showProgress(panel, current, total) {
  const meter = panel.querySelector("progress");
  meter.max = total;
  meter.value = current;
  panel.querySelector("[data-speed-percent]").textContent =
    percent.format(current < total ? Math.floor(current / total * 10000) / 10000 : 1);
}

export function speedDashboard(panel, run) {
  const select = panel.querySelector("[data-speed-repetitions]");
  const start = panel.querySelector("[data-speed-start]");
  const stop = panel.querySelector("[data-speed-stop]");
  const status = panel.querySelector("[data-speed-status]");
  const total = panel.querySelector("[data-speed-overall]");
  const cards = new Map([...panel.querySelectorAll("[data-speed-branch]")].map(card => [card.dataset.speedBranch, card]));
  for (const repetitions of speedRepetitions) {
    select.add(new Option(String(repetitions), String(repetitions)));
  }
  panel.querySelector("[data-speed-sizes]").textContent = speedFiles.map(file => file.label).join(" · ");

  let metrics = speedMetrics(Number(select.value));
  let controller, timer;
  let closed = false;

  function render() {
    if (closed) return;
    let completed = 0, expected = 0;
    for (const branch of metrics.branches) {
      const card = cards.get(branch.path);
      const progress = branch.completed + branch.fraction;
      showProgress(card, progress, branch.total);
      const seconds = branch.started === null ? 0 : ((branch.ended ?? performance.now()) - branch.started) / 1000;
      for (const [field, count] of [["reads", branch.reads], ["writes", branch.writes], ["operations", branch.completed]]) {
        card.querySelector('[data-speed-rate="' + field + '"]').textContent = number.format(seconds ? count / seconds : 0);
      }
      completed += progress;
      expected += branch.total;
    }
    showProgress(total, completed, expected);
    if (status.textContent !== metrics.status) status.textContent = metrics.status;
  }

  function cancel() {
    if (!controller || controller.signal.aborted) return;
    controller.abort();
    stop.disabled = true;
    metrics.status = "Arresto in corso…";
    render();
  }

  stop.onclick = cancel;
  start.onclick = async () => {
    metrics = speedMetrics(Number(select.value));
    controller = new AbortController();
    start.disabled = select.disabled = true;
    stop.disabled = false;
    status.dataset.error = "false";
    render();
    timer = setInterval(render, 150);
    try {
      metrics.status = await run(metrics, controller.signal);
    } catch (error) {
      status.dataset.error = "true";
      metrics.status = error.message;
    } finally {
      clearInterval(timer);
      controller = null;
      start.disabled = select.disabled = false;
      stop.disabled = true;
      render();
    }
  };

  metrics.status = "Pronto.";
  render();
  return {
    focus() { [start, stop, status].find(control => !control.disabled).focus(); },
    stop: cancel,
    close() {
      closed = true;
      cancel();
      clearInterval(timer);
    },
  };
}
