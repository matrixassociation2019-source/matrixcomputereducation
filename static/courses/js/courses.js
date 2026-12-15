document.addEventListener("DOMContentLoaded", () => {
  // 1. Live Filter for Courses Table
  const searchInput = document.getElementById("course-search");
  const catFilter = document.getElementById("course-cat-filter");
  const examFilter = document.getElementById("course-exam-filter");

  if (searchInput || catFilter || examFilter) {
    const rows = document.querySelectorAll(".course-row");

    const filterCourses = () => {
      const q = (searchInput?.value || "").trim().toLowerCase();
      const cat = catFilter?.value || "all";
      const exam = examFilter?.value || "all";

      rows.forEach((row) => {
        const matchText = row.dataset.search.toLowerCase().includes(q);
        const matchCat = cat === "all" || row.dataset.category === cat;
        const matchExam = exam === "all" || row.dataset.exam === exam;
        row.style.display = matchText && matchCat && matchExam ? "" : "none";
      });
    };

    searchInput?.addEventListener("input", filterCourses);
    catFilter?.addEventListener("change", filterCourses);
    examFilter?.addEventListener("change", filterCourses);
  }

  // 2. Auto-uppercase Course Code input
  const codeInput = document.getElementById("id_code");
  if (codeInput) {
    codeInput.addEventListener("input", (e) => {
      e.target.value = e.target.value.toUpperCase();
    });
  }
});