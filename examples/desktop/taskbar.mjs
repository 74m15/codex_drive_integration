function drawMandelbrot(canvas) {
  const {width, height} = canvas;
  const context = canvas.getContext("2d");
  const frame = context.createImageData(width, height);
  for (let row = 0; row < height; row++) {
    for (let column = 0; column < width; column++) {
      const x = -2.1 + 2.85 * column / width;
      const y = 2.85 * (row / height - 0.5);
      let real = 0, imaginary = 0, iterations = 0;
      while (real * real + imaginary * imaginary < 4 && iterations < 64) {
        [real, imaginary] = [real * real - imaginary * imaginary + x, 2 * real * imaginary + y];
        iterations++;
      }
      const glow = Math.min(1, Math.log2(iterations) / 5);
      const color = iterations === 64 ? [9, 21, 33] : [30 + 94 * glow, 64 + 173 * glow, 94 + 141 * glow];
      frame.data.set([...color, 255], 4 * (row * width + column));
    }
  }
  context.putImageData(frame, 0, 0);
}

export function desktopTaskbar() {
  const bar = document.querySelector(".desktop-bar");
  const toggle = bar.querySelector("#pacos-menu-toggle");
  const menu = bar.querySelector("#pacos-menu");
  const tasks = bar.querySelector("#pacos-tasks");
  const clock = bar.querySelector("#pacos-clock");
  const formatTime = new Intl.DateTimeFormat("it-IT", {hour: "2-digit", minute: "2-digit", hourCycle: "h23"});
  const updateClock = () => { clock.textContent = formatTime.format(new Date()); };
  updateClock();
  setInterval(updateClock, 1000);
  drawMandelbrot(toggle.querySelector("canvas"));

  function showMenu(open) {
    menu.hidden = !open;
    toggle.setAttribute("aria-expanded", String(open));
    if (open) menu.querySelector("button")?.focus();
  }

  toggle.onclick = () => showMenu(menu.hidden);
  bar.addEventListener("keydown", event => {
    if (event.key === "Escape" && !menu.hidden) {
      showMenu(false);
      toggle.focus();
    }
  });
  document.addEventListener("click", event => {
    if (!menu.hidden && !menu.contains(event.target) && !toggle.contains(event.target)) showMenu(false);
  });

  function bindLauncher(launcher, action) {
    const item = launcher.cloneNode(true);
    item.removeAttribute("id");
    menu.append(item);
    const launch = () => {
      if (launcher.disabled) return;
      showMenu(false);
      action();
    };
    launcher.onclick = item.onclick = launch;
  }

  function open(options, {launcher, focus, onclose} = {}) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "task";
    const icon = launcher?.querySelector(".app-icon");
    if (icon) button.append(icon.cloneNode(true));
    button.append(document.createTextNode(options.title));
    button.title = options.title;
    const setActive = active => button.setAttribute("aria-pressed", String(active));
    const box = new WinBox({...options, onfocus() { setActive(true); }, onblur() { setActive(false); },
      onminimize() { setActive(false); }, onclose() {
        onclose?.();
        button.remove();
        if (document.activeElement === document.body || document.activeElement === button) toggle.focus();
      }});
    button.onclick = () => {
      if (box.min) box.restore();
      box.focus();
      focus?.();
    };
    tasks.append(button);
    return box;
  }

  return {bar, bindLauncher, open};
}
