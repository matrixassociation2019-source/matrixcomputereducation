document.addEventListener("DOMContentLoaded", () => {
  // 1. Live Filter for Center Cards
  const centerSearch = document.getElementById("center-search");
  if (centerSearch) {
    const cards = document.querySelectorAll(".center-card");
    centerSearch.addEventListener("input", () => {
      const q = centerSearch.value.trim().toLowerCase();
      cards.forEach((card) => {
        const text = card.dataset.search.toLowerCase();
        card.style.display = text.includes(q) ? "" : "none";
      });
    });
  }

  // 2. Live Filter for Batches Table (Search + Scope + Category)
  const batchSearch = document.getElementById("batch-search");
  const scopeFilter = document.getElementById("batch-scope-filter");
  const catFilter = document.getElementById("batch-cat-filter");

  if (batchSearch || scopeFilter || catFilter) {
    const rows = document.querySelectorAll(".batch-row");
    const applyBatchFilters = () => {
      const q = (batchSearch?.value || "").trim().toLowerCase();
      const scope = scopeFilter?.value || "all";
      const cat = catFilter?.value || "all";

      rows.forEach((row) => {
        const matchText = row.dataset.search.toLowerCase().includes(q);
        const matchScope = scope === "all" || row.dataset.scope === scope;
        const matchCat = cat === "all" || row.dataset.category === cat;
        row.style.display = matchText && matchScope && matchCat ? "" : "none";
      });
    };

    batchSearch?.addEventListener("input", applyBatchFilters);
    scopeFilter?.addEventListener("change", applyBatchFilters);
    catFilter?.addEventListener("change", applyBatchFilters);
  }

  // 3. Live Duration Calculator on Batch Form
  const startInput = document.getElementById("id_start_time");
  const endInput = document.getElementById("id_end_time");
  const durationPreview = document.getElementById("duration-preview");

  if (startInput && endInput && durationPreview) {
    const updateDuration = () => {
      if (!startInput.value || !endInput.value) {
        durationPreview.textContent = "Select start and end time to calculate batch duration.";
        return;
      }
      const [sh, sm] = startInput.value.split(":").map(Number);
      const [eh, em] = endInput.value.split(":").map(Number);
      const diff = (eh * 60 + em) - (sh * 60 + sm);

      if (diff <= 0) {
        durationPreview.textContent = "End time must be after start time.";
        durationPreview.style.color = "#d32017";
        return;
      }
      const hrs = Math.floor(diff / 60);
      const mins = diff % 60;
      const parts = [];
      if (hrs) parts.push(`${hrs} hr${hrs > 1 ? "s" : ""}`);
      if (mins) parts.push(`${mins} min`);
      durationPreview.textContent = `Batch Duration: ${parts.join(" ")}`;
      durationPreview.style.color = "#065f46";
    };
    startInput.addEventListener("change", updateDuration);
    endInput.addEventListener("change", updateDuration);
    updateDuration();
  }

  // 4. Live Working Units Preview on Capacity Form
  const totalInput = document.getElementById("id_total_units");
  const repairInput = document.getElementById("id_repair_units");
  const workingPreview = document.getElementById("working-units-preview");

  if (totalInput && repairInput && workingPreview) {
    const updateWorking = () => {
      const total = parseInt(totalInput.value, 10) || 0;
      const repair = parseInt(repairInput.value, 10) || 0;
      if (repair > total) {
        workingPreview.textContent = "Repair units cannot exceed total units.";
        workingPreview.style.color = "#d32017";
      } else {
        workingPreview.textContent = `Working Units Available: ${total - repair}`;
        workingPreview.style.color = "#065f46";
      }
    };
    totalInput.addEventListener("input", updateWorking);
    repairInput.addEventListener("input", updateWorking);
    updateWorking();
  }
});