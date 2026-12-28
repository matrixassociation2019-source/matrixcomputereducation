document.addEventListener("DOMContentLoaded", () => {
  // 1. Back-to-Top button visibility + smooth scroll
  const backToTopBtn = document.getElementById("js-back-to-top");
  if (backToTopBtn) {
    const toggleBackToTop = () => {
      backToTopBtn.classList.toggle("is-visible", window.scrollY > 360);
    };
    window.addEventListener("scroll", toggleBackToTop, { passive: true });
    toggleBackToTop();

    backToTopBtn.addEventListener("click", () => {
      window.scrollTo({ top: 0, behavior: "smooth" });
    });
  }

  // 2. Smart Enquire link: scroll to #course-enquiry or #enquiry if already on this page
  const localEnquirySection =
    document.getElementById("course-enquiry") || document.getElementById("enquiry");
  const mobileEnquireLink = document.getElementById("js-sticky-enquire");

  if (localEnquirySection && mobileEnquireLink) {
    mobileEnquireLink.addEventListener("click", (e) => {
      e.preventDefault();
      localEnquirySection.scrollIntoView({ behavior: "smooth", block: "start" });
    });
  }

  // 3. Auto-hide mobile sticky bar while the user is actively viewing the enquiry form
  const mobileStickyBar = document.getElementById("js-mobile-sticky-bar");
  if (mobileStickyBar && localEnquirySection && "IntersectionObserver" in window) {
    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          mobileStickyBar.classList.toggle("is-hidden-near-form", entry.isIntersecting);
        });
      },
      { threshold: 0.25 }
    );
    observer.observe(localEnquirySection);
  }
});