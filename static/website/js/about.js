document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll(".js-mentor-bio-toggle").forEach((btn) => {
    const card = btn.closest(".mentor-card");
    const bioEl = card ? card.querySelector(".mentor-bio") : null;
    if (!bioEl) return;

    if (bioEl.scrollHeight <= bioEl.clientHeight + 2) {
      btn.hidden = true;
      return;
    }

    btn.addEventListener("click", () => {
      const clamped = bioEl.classList.toggle("is-clamped");
      btn.textContent = clamped ? "Read more" : "Show less";
      btn.setAttribute("aria-expanded", String(!clamped));
    });
  });
});