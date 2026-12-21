(function () {
  const API_URL = "/students/api/available-trainers/";

  function findRowSibling(selectEl, targetSuffix) {
    const name = selectEl.getAttribute("name") || "";
    const match = name.match(/^(.*-)?(batch|center|course)$/);
    if (!match) return null;

    const targetName = (match[1] || "") + targetSuffix;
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

  async function refreshAvailableTrainers(triggerSelect, preserveCurrent, keepMissingCurrent) {
    const name = triggerSelect.getAttribute("name") || "";
    const batchSelect =
      name === "batch" || name.endsWith("-batch")
        ? triggerSelect
        : findRowSibling(triggerSelect, "batch");
    const centerSelect =
      name === "center" || name.endsWith("-center")
        ? triggerSelect
        : findRowSibling(triggerSelect, "center");
    const courseSelect =
      name === "course" || name.endsWith("-course")
        ? triggerSelect
        : findRowSibling(triggerSelect, "course");
    const trainerSelect = findRowSibling(triggerSelect, "trainer");

    if (!batchSelect || !trainerSelect) return;

    // Never block form submission if no trainer is available
    trainerSelect.required = false;

    const form = triggerSelect.closest("form");
    const batchId = batchSelect.value;
    const centerId = centerSelect ? centerSelect.value : "";
    const courseId = courseSelect
      ? courseSelect.value
      : (form?.dataset.courseId || triggerSelect.closest("[data-course-id]")?.dataset.courseId || "");

    const selectedOpt = trainerSelect.options[trainerSelect.selectedIndex];
    const previousValue = preserveCurrent ? trainerSelect.value : "";
    const previousLabel = preserveCurrent && previousValue && selectedOpt ? selectedOpt.textContent : "";
    const hint = getOrCreateHint(trainerSelect);

    const reqId = (trainerSelect._reqId || 0) + 1;
    trainerSelect._reqId = reqId;

    if (!batchId) {
      trainerSelect.innerHTML = "";
      const blankOpt = document.createElement("option");
      blankOpt.value = "";
      blankOpt.textContent = "Select a batch first";
      trainerSelect.appendChild(blankOpt);

      if (keepMissingCurrent && previousValue) {
        const curOpt = document.createElement("option");
        curOpt.value = previousValue;
        curOpt.textContent = previousLabel;
        curOpt.selected = true;
        trainerSelect.appendChild(curOpt);
      }
      hint.textContent = "";
      return;
    }

    trainerSelect.innerHTML = '<option value="">Checking available trainers...</option>';
    hint.textContent = "";

    try {
      const params = new URLSearchParams({ batch_id: batchId });
      if (centerId) params.append("center_id", centerId);
      if (courseId) params.append("course_id", courseId);

      const response = await fetch(`${API_URL}?${params.toString()}`, {
        headers: { "X-Requested-With": "XMLHttpRequest" },
      });
      if (!response.ok) throw new Error("Failed to load trainers");

      const data = await response.json();
      if (trainerSelect._reqId !== reqId) return; // Ignore stale response

      const trainers = data.trainers || [];
      const courseFiltered = Boolean(data.course_filtered);

      trainerSelect.innerHTML = "";

      if (trainers.length === 0) {
        const emptyOpt = document.createElement("option");
        emptyOpt.value = "";
        emptyOpt.textContent = "No trainer is available";
        trainerSelect.appendChild(emptyOpt);

        if (keepMissingCurrent && previousValue) {
          const curOpt = document.createElement("option");
          curOpt.value = previousValue;
          curOpt.textContent = `${previousLabel} (Current)`;
          curOpt.selected = true;
          trainerSelect.appendChild(curOpt);
        }

        hint.textContent = courseFiltered
          ? "No trainer assigned to this course has an active shift covering this batch. You can still save the form (trainer will stay unassigned)."
          : "No trainer has an active shift covering this batch. You can still save the form (trainer will stay unassigned).";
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

      if (keepMissingCurrent && previousValue && !restored) {
        const curOpt = document.createElement("option");
        curOpt.value = previousValue;
        curOpt.textContent = `${previousLabel} (Current)`;
        curOpt.selected = true;
        trainerSelect.appendChild(curOpt);
        restored = true;
      }

      if (courseFiltered) {
        hint.textContent = `${trainers.length} trainer(s) available for this course & shift.`;
      } else if (courseId) {
        hint.textContent = `No trainer mapped to this course yet — showing ${trainers.length} shift-available trainer(s).`;
      } else {
        hint.textContent = `${trainers.length} trainer(s) available in this shift.`;
      }
      hint.style.color = "#065f46";

      if (preserveCurrent && previousValue && !restored) {
        trainerSelect.value = "";
      }
    } catch (err) {
      if (trainerSelect._reqId !== reqId) return;
      trainerSelect.innerHTML = '<option value="">No trainer is available</option>';
      hint.textContent = "Could not load shift schedule. You can still submit without a trainer.";
      hint.style.color = "#b45309";
    }
  }

  // Listen to any course, batch, or center dropdown change (works for dynamic formset rows too)
  document.addEventListener("change", function (e) {
    const el = e.target;
    if (el.tagName !== "SELECT" || el.closest(".filter-bar")) return;
    const name = el.getAttribute("name") || "";
    if (
      name === "course" ||
      name.endsWith("-course") ||
      name === "batch" ||
      name.endsWith("-batch") ||
      name === "center" ||
      name.endsWith("-center")
    ) {
      refreshAvailableTrainers(el, true, false);
    }
  });

  // On initial page load, sync any row that already has a batch selected
  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll('select[name="batch"], select[name$="-batch"]').forEach(function (batchSelect) {
      if (batchSelect.value) {
        refreshAvailableTrainers(batchSelect, true, true);
      }
    });
  });
})();