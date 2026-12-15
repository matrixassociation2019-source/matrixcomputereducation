document.addEventListener("DOMContentLoaded", () => {
  // 1. Live Filter & Queue Tabs on Enquiry List
  const searchInput = document.getElementById("enquiry-search");
  const statusFilter = document.getElementById("enquiry-status-filter");
  const queueTabs = document.querySelectorAll(".queue-tab");
  const rows = document.querySelectorAll(".enquiry-row");
  let activeQueue = "all";

  if (rows.length > 0) {
    const applyFilters = () => {
      const q = (searchInput?.value || "").trim().toLowerCase();
      const status = statusFilter?.value || "all";

      rows.forEach((row) => {
        const matchText = row.dataset.search.toLowerCase().includes(q);
        const matchStatus = status === "all" || row.dataset.status === status;
        const matchQueue =
          activeQueue === "all" ||
          (activeQueue === "due" && row.dataset.due === "true") ||
          (activeQueue === "fresh" && row.dataset.status === "NEW");

        row.style.display = matchText && matchStatus && matchQueue ? "" : "none";
      });
    };

    queueTabs.forEach((tab) => {
      tab.addEventListener("click", () => {
        queueTabs.forEach((t) => t.classList.remove("btn-primary"));
        queueTabs.forEach((t) => t.classList.add("btn-outline"));
        tab.classList.remove("btn-outline");
        tab.classList.add("btn-primary");
        activeQueue = tab.dataset.queue;
        applyFilters();
      });
    });

    searchInput?.addEventListener("input", applyFilters);
    statusFilter?.addEventListener("change", applyFilters);
  }

  // 2. Select All Checkboxes for Manager Bulk Reassignment
  const selectAll = document.getElementById("select-all-enquiries");
  if (selectAll) {
    selectAll.addEventListener("change", () => {
      document.querySelectorAll(".enquiry-checkbox").forEach((cb) => {
        const row = cb.closest("tr");
        if (row && row.style.display !== "none") {
          cb.checked = selectAll.checked;
        }
      });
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
      a.click();
      URL.revokeObjectURL(url);
    });
  }
});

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