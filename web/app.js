// MirrorTouch — Interactive 3D Rig, Haptics & Smooth Reveal

function haptic(ms = 12) {
  if (typeof navigator !== "undefined" && "vibrate" in navigator) {
    try { navigator.vibrate(ms); } catch (_) {}
  }
}

// Smooth scroll reveal
const observer = new IntersectionObserver(
  (entries) => {
    entries.forEach((e) => {
      if (e.isIntersecting) {
        e.target.classList.add("in");
        observer.unobserve(e.target);
      }
    });
  },
  { threshold: 0.12 }
);
document.querySelectorAll(".reveal").forEach((el) => observer.observe(el));

// Haptics on links/buttons
document.querySelectorAll(".haptic").forEach((el) => {
  el.addEventListener("click", () => haptic(12));
});

// Interactive 3D tilt for the Laptop <-> Tablet rig
const scene = document.getElementById("scene3d");
const rig = document.getElementById("rig");
if (scene && rig) {
  scene.addEventListener("pointermove", (e) => {
    const r = scene.getBoundingClientRect();
    const px = (e.clientX - r.left) / r.width - 0.5;
    const py = (e.clientY - r.top) / r.height - 0.5;
    const rx = (0.5 - py) * 18 - 4;
    const ry = px * 32 - 14;
    rig.style.transform = `rotateX(${rx.toFixed(1)}deg) rotateY(${ry.toFixed(1)}deg)`;
  });
  scene.addEventListener("pointerleave", () => {
    rig.style.transform = "rotateX(10deg) rotateY(-18deg)";
  });
}

// Tap floating 3D tablet to toggle mode label + haptic pulse
const tablet = document.getElementById("demoTablet");
const modeEl = document.getElementById("tabletMode");
if (tablet && modeEl) {
  let touch = true;
  tablet.addEventListener("click", () => {
    haptic(20);
    touch = !touch;
    modeEl.textContent = touch ? "TOUCH" : "TRACKPAD";
  });
}

// Copy git clone command
const btnCopy = document.getElementById("btnCopy");
const cloneCmd = document.getElementById("cloneCmd");
if (btnCopy && cloneCmd) {
  btnCopy.addEventListener("click", async () => {
    haptic(18);
    try {
      await navigator.clipboard.writeText(cloneCmd.textContent.trim());
      btnCopy.textContent = "Copied";
      setTimeout(() => (btnCopy.textContent = "Copy"), 1600);
    } catch (_) {
      btnCopy.textContent = "Failed";
    }
  });
}
