// MirrorTouch Web — Preloader, Haptics, Scroll Reveal, Interactive Ripple

function haptic(ms = 12) {
  if (typeof navigator !== "undefined" && "vibrate" in navigator) {
    try { navigator.vibrate(ms); } catch (_) {}
  }
}

// Smooth animated preloader dismissal
window.addEventListener("load", () => {
  const preloader = document.getElementById("preloader");
  setTimeout(() => {
    preloader?.classList.add("hidden");
  }, 550);
});

// Scroll-triggered reveal animations
const observer = new IntersectionObserver(
  (entries) => {
    entries.forEach((entry) => {
      if (entry.isIntersecting) {
        entry.target.classList.add("visible");
        observer.unobserve(entry.target);
      }
    });
  },
  { threshold: 0.12 }
);
document.querySelectorAll(".reveal").forEach((el) => observer.observe(el));

// Haptic feedback on buttons & interactive cards
document.querySelectorAll(".haptic").forEach((el) => {
  el.addEventListener("click", () => haptic(14));
});

// Interactive preview touch ripple & mode toggle feedback
const pad = document.getElementById("interactivePad");
const hud = document.getElementById("demoHud");
let touchCount = 0;

if (pad) {
  pad.addEventListener("pointerdown", (e) => {
    haptic(18);
    const rect = pad.getBoundingClientRect();
    const ripple = document.createElement("span");
    ripple.className = "ripple";
    ripple.style.left = `${e.clientX - rect.left}px`;
    ripple.style.top = `${e.clientY - rect.top}px`;
    pad.appendChild(ripple);
    setTimeout(() => ripple.remove(), 680);

    touchCount++;
    if (hud) {
      const mode = touchCount % 2 === 0 ? "TRACKPAD" : "TOUCH";
      hud.textContent = `60 FPS • ${mode}`;
    }
  });
}

// Copy git clone command with haptic feedback
const btnCopy = document.getElementById("btnCopy");
const cloneCmd = document.getElementById("cloneCmd");
if (btnCopy && cloneCmd) {
  btnCopy.addEventListener("click", async () => {
    haptic(20);
    try {
      await navigator.clipboard.writeText(cloneCmd.textContent.trim());
      btnCopy.textContent = "Copied ✓";
      setTimeout(() => (btnCopy.textContent = "Copy"), 1800);
    } catch (_) {
      btnCopy.textContent = "Copy Failed";
      setTimeout(() => (btnCopy.textContent = "Copy"), 1800);
    }
  });
}
