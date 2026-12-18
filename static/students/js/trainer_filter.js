(function () {
  const API_URL = "/students/api/available-trainers/";

  function findRowSibling(selectEl, targetSuffix) {
    const name = selectEl.getAttribute("name") || "";
    const match = name.match(/^(.*)(batch|center)$/);
    if (!match) return null;

    const targetName = match[1] + targetSuffix;
    const form = selectEl.closest("form") || document;
    return form.querySelector(`select[name="${targetName}"]`);
  }

  function getOrCreateHint(trainerSelect) {
    let hint = trainerSelect.parentElement.querySelector(".trainer-availability-hint");
    if (!hint) {
      hint = document.createElement("small");
      hint.className = "trainer-availability-hint";
      hint.style.display = "block";
      hint.style.marginTop = "4px";
      hint.style.fontSize = "0.78rem";
      trainerSelect.insertAdjacentElement("afterend", hint);
    }
    return hint;
  }

  async function refreshAvailableTrainers(triggerSelect, preserveCurrent) {
    const batchSelect = (triggerSelect.name || "").endsWith("batch")
      ? triggerSelect
      : findRowSibling(triggerSelect, "batch");
    const centerSelect = (triggerSelect.name || "").endsWith("center")
      ? triggerSelect
      : findRowSibling(triggerSelect, "center");
    const trainerSelect = findRowSibling(triggerSelect, "trainer");

    if (!batchSelect || !trainerSelect) return;

    // Never block form submission if no trainer is available
    trainerSelect.required = false;

    const batchId = batchSelect.value;
    const centerId = centerSelect ? centerSelect.value : "";
    const previousValue = preserveCurrent ? trainerSelect.value : "";
    const hint = getOrCreateHint(trainerSelect);

    if (!batchId) {
      trainerSelect.innerHTML = '<option value="">Select a batch first</option>';
      hint.textContent = "";
      return;
    }

    trainerSelect.innerHTML = '<option value="">Checking available trainers...</option>';
    hint.textContent = "";

    try {
      const params = new URLSearchParams({ batch_id: batchId });
      if (centerId) params.append("center_id", centerId);

      const response = await fetch(`${API_URL}?${params.toString()}`, {
        headers: { "X-Requested-With": "XMLHttpRequest" },
      });
      if (!response.ok) throw new Error("Failed to load trainers");

      const data = await response.json();
      const trainers = data.trainers || [];

      trainerSelect.innerHTML = "";

      if (trainers.length === 0) {
        const emptyOpt = document.createElement("option");
        emptyOpt.value = "";
        emptyOpt.textContent = "No trainer is available";
        trainerSelect.appendChild(emptyOpt);

        hint.textContent = "No trainer has an active shift covering this batch. You can still save the form (trainer will stay unassigned).";
        hint.style.color = "#b45309";
        return;
      }

      const defaultOpt = document.createElement("option");
      defaultOpt.value = "";
      defaultOpt.textContent = "--------- Select Available Trainer ---------";
      trainerSelect.appendChild(defaultOpt);

      let restored = false;
      trainers.forEach(function (t) {
        const opt = document.createElement("option");
        opt.value = String(t.id);
        opt.textContent = t.label;
        if (previousValue && String(t.id) === String(previousValue)) {
          opt.selected = true;
          restored = true;
        }
        trainerSelect.appendChild(opt);
      });

      hint.textContent = `${trainers.length} trainer(s) available in this shift.`;
      hint.style.color = "#065f46";

      if (preserveCurrent && previousValue && !restored) {
        trainerSelect.value = "";
      }
    } catch (err) {
      trainerSelect.innerHTML = '<option value="">No trainer is available</option>';
      hint.textContent = "Could not load shift schedule. You can still submit without a trainer.";
      hint.style.color = "#b45309";
    }
  }

  // Listen to any batch or center dropdown change (works for dynamic formset rows too)
  document.addEventListener("change", function (e) {
    const el = e.target;
    if (el.tagName !== "SELECT") return;
    const name = el.getAttribute("name") || "";
    if (name === "batch" || name.endsWith("-batch") || name === "center" || name.endsWith("-center")) {
      refreshAvailableTrainers(el, false);
    }
  });

  // On initial page load, sync any row that already has a batch selected
  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll('select[name="batch"], select[name$="-batch"]').forEach(function (batchSelect) {
      if (batchSelect.value) {
        refreshAvailableTrainers(batchSelect, true);
      }
    });
  });
})();