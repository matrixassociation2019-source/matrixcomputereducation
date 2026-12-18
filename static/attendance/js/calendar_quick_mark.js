(function () {
  const modal = document.getElementById("quick-mark-modal");
  if (!modal) return;

  const MONTHS = {
    jan: 1, feb: 2, mar: 3, apr: 4, may: 5, jun: 6,
    jul: 7, aug: 8, sep: 9, oct: 10, nov: 11, dec: 12,
  };

  const form = document.getElementById("qm-form");
  const titleEl = document.getElementById("qm-title");
  const subtitleEl = document.getElementById("qm-subtitle");
  const noticeEl = document.getElementById("qm-notice");
  const dateInput = document.getElementById("qm-date-input");
  const courseSelect = document.getElementById("qm-course-select");
  const markedMetaEl = document.getElementById("qm-marked-meta");
  const remarksInput = document.getElementById("qm-remarks-input");
  const clearBtn = document.getElementById("qm-clear-btn");
  const saveBtn = document.getElementById("qm-save-btn");

  let currentCourses = [];

  function getCalCard() {
    return document.getElementById("attendance-calendar-card");
  }

  function resolveMonthNumber(calCard) {
    const rawNum = (calCard.dataset.calMonth || "").trim();
    if (/^\d+$/.test(rawNum)) return parseInt(rawNum, 10);
    const nameKey = (calCard.dataset.calMonthName || "").trim().toLowerCase().slice(0, 3);
    return MONTHS[nameKey] || null;
  }

  function resolveCellDate(calCard, dayCell) {
    const direct = (dayCell.dataset.calendarDate || "").trim();
    if (direct) return direct;

    const year = (calCard.dataset.calYear || "").trim();
    const month = resolveMonthNumber(calCard);
    const day = (dayCell.dataset.calDay || "").trim();
    if (!year || !month || !day) return "";

    return `${year}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
  }

  function setNotice(message, type) {
    noticeEl.textContent = message || "";
    noticeEl.className = "qm-alert" + (message ? ` is-${type}` : "");
  }

  function openModal() {
    modal.classList.add("is-open");
    modal.setAttribute("aria-hidden", "false");
  }

  function closeModal() {
    modal.classList.remove("is-open");
    modal.setAttribute("aria-hidden", "true");
    setNotice("", "");
  }

  function populateCourseState(scId) {
    const entry = currentCourses.find((c) => String(c.sc_id) === String(scId));
    form.querySelectorAll('input[name="status"]').forEach((r) => {
      r.checked = Boolean(entry && entry.attendance_status === r.value);
    });

    remarksInput.value = entry ? entry.remarks : "";

    if (entry && entry.attendance_status) {
      markedMetaEl.textContent = entry.marked_by
        ? `Currently marked ${entry.attendance_status} (by ${entry.marked_by})`
        : `Currently marked ${entry.attendance_status}`;
      clearBtn.style.display = "inline-block";
    } else {
      markedMetaEl.textContent = "Not marked yet for this date.";
      clearBtn.style.display = "none";
    }
  }

  async function loadDateIntoModal(calCard, dateStr) {
    const studentId = calCard.dataset.studentId;
    const quickMarkUrl = calCard.dataset.quickMarkUrl;
    const activeCourseFilter = calCard.dataset.selectedCourse || "";

    setNotice("", "");
    titleEl.textContent = "Mark Attendance";
    subtitleEl.textContent = `Loading ${dateStr}...`;
    dateInput.value = dateStr;
    courseSelect.innerHTML = '<option value="">Loading courses...</option>';
    saveBtn.disabled = true;
    clearBtn.style.display = "none";
    openModal();

    try {
      const params = new URLSearchParams({ student_id: studentId, date: dateStr });
      const res = await fetch(`${quickMarkUrl}?${params.toString()}`, {
        headers: { "X-Requested-With": "XMLHttpRequest" },
      });
      const data = await res.json();

      if (!res.ok || !data.ok) {
        setNotice(data.error || "Could not load attendance details.", "error");
        return;
      }

      titleEl.textContent = `Attendance — ${data.date_display}`;
      subtitleEl.textContent = data.is_sunday
        ? "Sunday (Weekly Off)"
        : "Click a status pill to mark or update this date.";

      if (data.is_future) {
        setNotice("Future date selected: only Leave or Holiday can be scheduled in advance.", "warn");
      }

      currentCourses = data.courses || [];
      courseSelect.innerHTML = "";

      if (currentCourses.length === 0) {
        courseSelect.innerHTML = '<option value="">No enrolled courses found</option>';
        setNotice("This student has no enrolled courses to mark.", "error");
        return;
      }

      currentCourses.forEach((c) => {
        const opt = document.createElement("option");
        opt.value = String(c.sc_id);
        opt.textContent = `${c.label} [${c.course_status}]`;
        courseSelect.appendChild(opt);
      });

      if (activeCourseFilter && currentCourses.some((c) => String(c.sc_id) === activeCourseFilter)) {
        courseSelect.value = activeCourseFilter;
      }

      populateCourseState(courseSelect.value);
      saveBtn.disabled = false;
    } catch (err) {
      setNotice("Network error while loading date details.", "error");
    }
  }

  async function submitAction(action) {
    const calCard = getCalCard();
    if (!calCard) return;

    setNotice("", "");
    const formData = new FormData(form);
    formData.set("action", action);

    if (action === "save" && !formData.get("status")) {
      setNotice("Please choose a status (Present, Absent, Late, Leave, or Holiday).", "error");
      return;
    }

    saveBtn.disabled = true;
    clearBtn.disabled = true;

    try {
      const res = await fetch(calCard.dataset.quickMarkUrl, {
        method: "POST",
        body: formData,
        headers: { "X-Requested-With": "XMLHttpRequest" },
      });
      const data = await res.json();

      if (!res.ok || !data.ok) {
        setNotice(data.error || "Could not save attendance.", "error");
        saveBtn.disabled = false;
        clearBtn.disabled = false;
        return;
      }

      // Preserve the exact calendar month currently being viewed (even after AJAX Prev/Next)
      const url = new URL(window.location.href);
      const year = (calCard.dataset.calYear || "").trim();
      const month = resolveMonthNumber(calCard);
      if (year && month) {
        url.searchParams.set("year", year);
        url.searchParams.set("month", String(month));
      }
      url.hash = "attendance-calendar-card";
      window.location.href = url.toString();
      window.location.reload();
    } catch (err) {
      setNotice("Network error while saving attendance.", "error");
      saveBtn.disabled = false;
      clearBtn.disabled = false;
    }
  }

  // Document-level delegation ensures clicks keep working even after AJAX Prev/Next swaps the card
  document.addEventListener("click", function (e) {
    const dayCell = e.target.closest("#attendance-calendar-card .cal-day-clickable");
    if (!dayCell) return;
    const calCard = getCalCard();
    if (!calCard) return;

    const dateStr = resolveCellDate(calCard, dayCell);
    if (dateStr) loadDateIntoModal(calCard, dateStr);
  });

  courseSelect.addEventListener("change", function () {
    populateCourseState(courseSelect.value);
  });

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    submitAction("save");
  });

  clearBtn.addEventListener("click", function () {
    if (confirm("Remove the attendance mark for this date?")) {
      submitAction("clear");
    }
  });

  document.getElementById("qm-close-btn").addEventListener("click", closeModal);
  document.getElementById("qm-cancel-btn").addEventListener("click", closeModal);
  modal.addEventListener("click", function (e) {
    if (e.target === modal) closeModal();
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && modal.classList.contains("is-open")) closeModal();
  });
})();