document.addEventListener("DOMContentLoaded", () => {
  // 1. Live Filter, Queue Tabs & Manager Select-All Sync on Enquiry List
  const searchInput = document.getElementById("enquiry-search");
  const statusFilter = document.getElementById("enquiry-status-filter");
  const queueTabs = document.querySelectorAll(".queue-tab");
  const rows = document.querySelectorAll(".enquiry-row");
  const selectAll = document.getElementById("select-all-enquiries");
  let activeQueue = "all";

  const syncSelectAllState = () => {
    if (!selectAll) return;
    const visibleCheckboxes = Array.from(document.querySelectorAll(".enquiry-checkbox")).filter((cb) => {
      const row = cb.closest("tr");
      return row && row.style.display !== "none";
    });
    const checkedCount = visibleCheckboxes.filter((cb) => cb.checked).length;

    selectAll.checked = visibleCheckboxes.length > 0 && checkedCount === visibleCheckboxes.length;
    selectAll.indeterminate = checkedCount > 0 && checkedCount < visibleCheckboxes.length;
  };

  if (rows.length > 0) {
    const applyFilters = () => {
      const q = (searchInput?.value || "").trim().toLowerCase();
      const status = statusFilter?.value || "all";

      rows.forEach((row) => {
        const searchHaystack = (row.dataset.search || "").toLowerCase();
        const matchText = searchHaystack.includes(q);
        const matchStatus = status === "all" || row.dataset.status === status;
        const matchQueue =
          activeQueue === "all" ||
          (activeQueue === "due" && row.dataset.due === "true") ||
          (activeQueue === "fresh" && row.dataset.status === "NEW");

        const isVisible = matchText && matchStatus && matchQueue;
        row.style.display = isVisible ? "" : "none";

        // Prevent hidden rows from being silently included in Manager Bulk Reassign
        if (!isVisible) {
          const cb = row.querySelector(".enquiry-checkbox");
          if (cb) cb.checked = false;
        }
      });

      syncSelectAllState();
    };

    queueTabs.forEach((tab) => {
      tab.addEventListener("click", () => {
        queueTabs.forEach((t) => {
          t.classList.remove("btn-primary");
          t.classList.add("btn-outline");
        });
        tab.classList.remove("btn-outline");
        tab.classList.add("btn-primary");
        activeQueue = tab.dataset.queue || "all";
        applyFilters();
      });
    });

    searchInput?.addEventListener("input", applyFilters);
    statusFilter?.addEventListener("change", applyFilters);
  }

  // 2. Select All & Individual Checkbox Sync for Manager Bulk Reassignment
  if (selectAll) {
    selectAll.addEventListener("change", () => {
      document.querySelectorAll(".enquiry-checkbox").forEach((cb) => {
        const row = cb.closest("tr");
        if (row && row.style.display !== "none") {
          cb.checked = selectAll.checked;
        }
      });
      syncSelectAllState();
    });

    document.addEventListener("change", (e) => {
      if (e.target.classList.contains("enquiry-checkbox")) {
        syncSelectAllState();
      }
    });
  }

  // 3. Download Sample CSV Template on Bulk Upload Page
  const sampleBtn = document.getElementById("download-sample-csv");
  if (sampleBtn) {
    sampleBtn.addEventListener("click", () => {
      const csvContent =
        "name,mobile_no,alt_mobile_no,notes\n" +
        "Rohan Sharma,9876543210,,Interested in Python & Django\n" +
        "Priya Patel,9123456780,9988776655,Looking for Spoken English evening batch\n";
      const blob = new Blob([csvContent], { type: "text/csv;charset=utf-8;" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "matrix_leads_sample.csv";
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
  }

  // 4. Dynamic Source Sub-Fields (Single Enquiry & Bulk Upload Forms)
  const sourceSelect = document.getElementById("id_source");
  if (sourceSelect) {
    const toggleSourceFields = () => {
      const val = sourceSelect.value;
      document.querySelectorAll(".source-conditional").forEach((el) => {
        el.style.display = el.dataset.source === val ? "" : "none";
      });
    };
    sourceSelect.addEventListener("change", toggleSourceFields);
    toggleSourceFields();
  }
});