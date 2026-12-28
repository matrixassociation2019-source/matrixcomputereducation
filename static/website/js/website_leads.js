document.addEventListener("DOMContentLoaded", () => {
  // --- 1. Centered Syllabus Request Modal + 2-Second Page Toast ---
  const modal = document.getElementById("syllabus-unlock-modal");
  const modalCourseTitle = document.getElementById("modal-syllabus-course");
  const modalForm = document.getElementById("syllabus-unlock-form");
  const modalCourseId = document.getElementById("id_syllabus_course_id");
  const modalFeedback = document.getElementById("syllabus-modal-feedback");
  const modalSubmitBtn = document.getElementById("syllabus-modal-submit");
  const modalCloseBtn = document.getElementById("syllabus-modal-close");
  const pageToast = document.getElementById("syllabus-page-toast");

  let toastHideTimer = null;
  let toastRemoveTimer = null;

  const resetFeedback = (el) => {
    if (!el) return;
    el.textContent = "";
    el.className = "pub-form-feedback";
  };

  const showFeedback = (el, message, isSuccess) => {
    if (!el) return;
    el.textContent = message;
    el.className = `pub-form-feedback ${isSuccess ? "is-success" : "is-error"}`;
  };

  const showTwoSecondToast = (message) => {
    if (!pageToast) return;

    clearTimeout(toastHideTimer);
    clearTimeout(toastRemoveTimer);

    pageToast.textContent = message;
    pageToast.hidden = false;

    // Trigger CSS fade-in on next animation frame
    requestAnimationFrame(() => {
      pageToast.classList.add("is-visible");
    });

    // Hide automatically after exactly 2 seconds
    toastHideTimer = setTimeout(() => {
      pageToast.classList.remove("is-visible");
      toastRemoveTimer = setTimeout(() => {
        pageToast.hidden = true;
      }, 240);
    }, 2000);
  };

  const openSyllabusModal = (courseId, courseName) => {
    if (!modal || !modalCourseId) return;
    modalCourseId.value = courseId;
    if (modalCourseTitle) modalCourseTitle.textContent = courseName;
    resetFeedback(modalFeedback);
    modal.classList.add("is-open");
    document.body.classList.add("modal-open");

    const firstInput = modalForm ? modalForm.querySelector('input[name="name"]') : null;
    if (firstInput) firstInput.focus();
  };

  const closeSyllabusModal = () => {
    if (!modal) return;
    modal.classList.remove("is-open");
    document.body.classList.remove("modal-open");
  };

  document.querySelectorAll(".js-open-syllabus-modal").forEach((btn) => {
    btn.addEventListener("click", () => {
      openSyllabusModal(btn.dataset.courseId, btn.dataset.courseName);
    });
  });

  if (modalCloseBtn) modalCloseBtn.addEventListener("click", closeSyllabusModal);
  if (modal) {
    modal.addEventListener("click", (e) => {
      if (e.target === modal) closeSyllabusModal();
    });
  }
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeSyllabusModal();
  });

  if (modalForm) {
    modalForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      resetFeedback(modalFeedback);

      const originalLabel = modalSubmitBtn.textContent;
      modalSubmitBtn.disabled = true;
      modalSubmitBtn.textContent = "Submitting...";

      try {
        const resp = await fetch(modalForm.action, {
          method: "POST",
          headers: { "X-Requested-With": "XMLHttpRequest" },
          body: new FormData(modalForm),
        });
        const data = await resp.json();

        if (resp.ok && data.ok) {
          modalForm.reset();
          closeSyllabusModal();
          showTwoSecondToast(
            data.message || "Our team will send you the syllabus PDF in a few minutes."
          );
        } else {
          showFeedback(
            modalFeedback,
            data.error || "Please enter a valid name and 10-digit mobile number.",
            false
          );
        }
      } catch (err) {
        showFeedback(modalFeedback, "Network error. Please try again.", false);
      } finally {
        modalSubmitBtn.disabled = false;
        modalSubmitBtn.textContent = originalLabel;
      }
    });
  }

  // --- 2. Pre-select course in Homepage Enquiry Form (same page + via ?course=ID) ---
  const enquiryCourseSelect = document.getElementById("id_course");
  if (enquiryCourseSelect) {
    const params = new URLSearchParams(window.location.search);
    const queryCourseId = params.get("course");
    if (queryCourseId) {
      enquiryCourseSelect.value = queryCourseId;
    }

    document.querySelectorAll(".js-enquire-course").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (btn.dataset.courseId) {
          enquiryCourseSelect.value = btn.dataset.courseId;
        }
      });
    });
  }

  // --- 3. Public Homepage Enquiry Form AJAX Submit ---
  const enquiryForm = document.getElementById("public-enquiry-form");
  const enquiryFeedback = document.getElementById("public-enquiry-feedback");
  const enquirySubmitBtn = document.getElementById("public-enquiry-submit");

  if (enquiryForm) {
    enquiryForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      resetFeedback(enquiryFeedback);

      const originalLabel = enquirySubmitBtn.textContent;
      enquirySubmitBtn.disabled = true;
      enquirySubmitBtn.textContent = "Submitting...";

      try {
        const resp = await fetch(enquiryForm.action, {
          method: "POST",
          headers: { "X-Requested-With": "XMLHttpRequest" },
          body: new FormData(enquiryForm),
        });
        const data = await resp.json();

        if (resp.ok && data.ok) {
          showFeedback(enquiryFeedback, data.message, true);
          enquiryForm.reset();
        } else {
          showFeedback(
            enquiryFeedback,
            data.error || "Could not submit enquiry. Please check your details.",
            false
          );
        }
      } catch (err) {
        showFeedback(enquiryFeedback, "Network error. Please try again.", false);
      } finally {
        enquirySubmitBtn.disabled = false;
        enquirySubmitBtn.textContent = originalLabel;
      }
    });
  }
});