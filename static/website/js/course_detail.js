document.addEventListener("DOMContentLoaded", () => {
  const faqItems = document.querySelectorAll(".js-faq-item");
  if (!faqItems.length) return;

  faqItems.forEach((item) => {
    const trigger = item.querySelector(".js-faq-trigger");
    const panel = item.querySelector(".js-faq-panel");
    if (!trigger || !panel) return;

    trigger.addEventListener("click", () => {
      const isOpening = panel.hidden;

      // Close other open FAQs for a clean accordion feel
      faqItems.forEach((other) => {
        const otherBtn = other.querySelector(".js-faq-trigger");
        const otherPanel = other.querySelector(".js-faq-panel");
        if (other !== item && otherBtn && otherPanel) {
          other.classList.remove("is-open");
          otherBtn.setAttribute("aria-expanded", "false");
          otherPanel.hidden = true;
        }
      });

      item.classList.toggle("is-open", isOpening);
      trigger.setAttribute("aria-expanded", String(isOpening));
      panel.hidden = !isOpening;
    });
  });
});