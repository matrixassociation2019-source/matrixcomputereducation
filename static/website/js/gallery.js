document.addEventListener("DOMContentLoaded", () => {
  // 1. Instant Category Filter Pills on /gallery/
  const filterButtons = document.querySelectorAll(".js-gallery-filter");
  const allCards = Array.from(document.querySelectorAll(".js-gallery-card"));
  const emptyBox = document.getElementById("gallery-filter-empty");

  if (filterButtons.length && allCards.length) {
    filterButtons.forEach((btn) => {
      btn.addEventListener("click", () => {
        const selected = btn.dataset.galleryCategory;

        filterButtons.forEach((b) => b.classList.remove("is-active"));
        btn.classList.add("is-active");

        let visibleCount = 0;
        allCards.forEach((card) => {
          const match = selected === "all" || card.dataset.category === selected;
          card.hidden = !match;
          if (match) visibleCount += 1;
        });

        if (emptyBox) {
          emptyBox.hidden = visibleCount > 0;
        }
      });
    });
  }

  // 2. Blurred Lightbox Modal with Prev/Next & Keyboard Navigation
  const lightbox = document.getElementById("gallery-lightbox");
  const lbImg = document.getElementById("lightbox-img");
  const lbCat = document.getElementById("lightbox-cat");
  const lbDate = document.getElementById("lightbox-date");
  const lbTitle = document.getElementById("lightbox-title");
  const lbDesc = document.getElementById("lightbox-desc");
  const lbCounter = document.getElementById("lightbox-counter");
  const lbClose = document.getElementById("lightbox-close");
  const lbPrev = document.getElementById("lightbox-prev");
  const lbNext = document.getElementById("lightbox-next");

  if (!lightbox || !lbImg) return;

  let activeTriggers = [];
  let currentIndex = 0;

  const getVisibleTriggers = () =>
    Array.from(document.querySelectorAll(".js-gallery-open")).filter((btn) => {
      const card = btn.closest(".js-gallery-card");
      return !card || !card.hidden;
    });

  const renderSlide = (index) => {
    if (!activeTriggers.length) return;
    currentIndex = (index + activeTriggers.length) % activeTriggers.length;
    const item = activeTriggers[currentIndex];

    lbImg.src = item.dataset.src || "";
    lbImg.alt = item.dataset.title || "Institute photo";
    if (lbCat) lbCat.textContent = item.dataset.categoryLabel || "";
    if (lbDate) {
      lbDate.textContent = item.dataset.date || "";
      lbDate.hidden = !item.dataset.date;
    }
    if (lbTitle) lbTitle.textContent = item.dataset.title || "";
    if (lbDesc) {
      lbDesc.textContent = item.dataset.desc || "";
      lbDesc.hidden = !item.dataset.desc;
    }
    if (lbCounter) {
      lbCounter.textContent = `${currentIndex + 1} / ${activeTriggers.length}`;
    }

    const showNav = activeTriggers.length > 1;
    if (lbPrev) lbPrev.hidden = !showNav;
    if (lbNext) lbNext.hidden = !showNav;
  };

  const openLightbox = (clickedBtn) => {
    activeTriggers = getVisibleTriggers();
    const idx = activeTriggers.indexOf(clickedBtn);
    renderSlide(idx >= 0 ? idx : 0);
    lightbox.classList.add("is-open");
    document.body.classList.add("modal-open");
  };

  const closeLightbox = () => {
    lightbox.classList.remove("is-open");
    document.body.classList.remove("modal-open");
  };

  document.querySelectorAll(".js-gallery-open").forEach((btn) => {
    btn.addEventListener("click", () => openLightbox(btn));
  });

  if (lbClose) lbClose.addEventListener("click", closeLightbox);
  if (lbPrev) lbPrev.addEventListener("click", () => renderSlide(currentIndex - 1));
  if (lbNext) lbNext.addEventListener("click", () => renderSlide(currentIndex + 1));

  lightbox.addEventListener("click", (e) => {
    if (e.target === lightbox) closeLightbox();
  });

  document.addEventListener("keydown", (e) => {
    if (!lightbox.classList.contains("is-open")) return;
    if (e.key === "Escape") closeLightbox();
    if (e.key === "ArrowLeft") renderSlide(currentIndex - 1);
    if (e.key === "ArrowRight") renderSlide(currentIndex + 1);
  });
});