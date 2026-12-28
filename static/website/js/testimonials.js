document.addEventListener("DOMContentLoaded", () => {
  // 1. Expand / collapse long student reviews cleanly
  document.querySelectorAll(".js-quote-toggle").forEach((btn) => {
    const card = btn.closest(".testimonial-card");
    const quoteEl = card ? card.querySelector(".testimonial-quote") : null;
    if (!quoteEl) return;

    // Only show toggle if text actually overflows 4 lines
    if (quoteEl.scrollHeight <= quoteEl.clientHeight + 2) {
      btn.hidden = true;
      return;
    }

    btn.addEventListener("click", () => {
      const clamped = quoteEl.classList.toggle("is-clamped");
      btn.textContent = clamped ? "Read more" : "Show less";
      btn.setAttribute("aria-expanded", String(!clamped));
    });
  });

  // 2. Instant course filter pills on /stories/
  const filterButtons = document.querySelectorAll(".js-story-filter");
  const cards = document.querySelectorAll(".js-story-card");
  const emptyBox = document.getElementById("stories-filter-empty");

  if (filterButtons.length && cards.length) {
    filterButtons.forEach((btn) => {
      btn.addEventListener("click", () => {
        const selected = btn.dataset.courseFilter;

        filterButtons.forEach((b) => b.classList.remove("is-active"));
        btn.classList.add("is-active");

        let visibleCount = 0;
        cards.forEach((card) => {
          const match = selected === "all" || card.dataset.course === selected;
          card.hidden = !match;
          if (match) visibleCount += 1;
        });

        if (emptyBox) {
          emptyBox.hidden = visibleCount > 0;
        }
      });
    });
  }
});