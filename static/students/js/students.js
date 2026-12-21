document.addEventListener("DOMContentLoaded", () => {
// 1. Live Filter on Student List
  const searchInput = document.getElementById("student-search");
  const statusFilter = document.getElementById("student-status-filter");
  const qualificationFilter = document.getElementById("student-qualification-filter");

  if (searchInput || statusFilter || qualificationFilter) {
    const rows = document.querySelectorAll(".student-row");

    const filterRows = () => {
      const q = (searchInput?.value || "").trim().toLowerCase();
      const st = statusFilter?.value || "all";
      const qual = qualificationFilter?.value || "all";

      rows.forEach((row) => {
        const matchText = (row.dataset.search || "").toLowerCase().includes(q);
        const matchSt = st === "all" || row.dataset.status === st;
        const matchQual = qual === "all" || (row.dataset.qualification || "") === qual;
        row.style.display = matchText && matchSt && matchQual ? "" : "none";
      });
    };

    searchInput?.addEventListener("input", filterRows);
    statusFilter?.addEventListener("change", filterRows);
    qualificationFilter?.addEventListener("change", filterRows);
  }

  // 2. Live Fee & Dual Discount Calculator on Admission Form
  const feeDataEl = document.getElementById("course-fee-data");
  const courseFeeMap = feeDataEl ? JSON.parse(feeDataEl.textContent) : {};
  const officialFeeInput = document.getElementById("id_official_fee");
  const discPctInput = document.getElementById("id_discount_percent");
  const discCashInput = document.getElementById("id_discount_cash");
  const initPaidInput = document.getElementById("id_initial_payment_amount");
  const feeSummaryEl = document.getElementById("live-fee-summary");

  const recalculateFees = () => {
    if (!officialFeeInput) return;
    let totalOfficial = 0;
    document.querySelectorAll(".course-select").forEach((sel) => {
      const row = sel.closest(".formset-row");
      const delCheckbox = row?.querySelector('input[type="checkbox"][name$="-DELETE"]');
      if (delCheckbox && delCheckbox.checked) return;
      if (sel.value && courseFeeMap[sel.value]) {
        totalOfficial += Number(courseFeeMap[sel.value]);
      }
    });

    officialFeeInput.value = totalOfficial.toFixed(2);
    const pct = parseFloat(discPctInput?.value) || 0;
    const cash = parseFloat(discCashInput?.value) || 0;
    const paid = parseFloat(initPaidInput?.value) || 0;

    const pctDeduction = (totalOfficial * pct) / 100;
    const finalFee = Math.max(totalOfficial - pctDeduction - cash, 0);
    const remaining = Math.max(finalFee - paid, 0);

    if (feeSummaryEl) {
      feeSummaryEl.innerHTML =
        `Official: <strong>₹${totalOfficial.toFixed(2)}</strong> &nbsp;|&nbsp; ` +
        `Final Fee: <strong style="color:#065f46;">₹${finalFee.toFixed(2)}</strong> &nbsp;|&nbsp; ` +
        `Remaining: <strong style="color:#d32017;">₹${remaining.toFixed(2)}</strong>`;
    }
  };

  document.addEventListener("change", (e) => {
    if (e.target.classList.contains("course-select") || e.target.name?.endsWith("-DELETE")) {
      recalculateFees();
    }
  });
  [discPctInput, discCashInput, initPaidInput].forEach((el) => {
    el?.addEventListener("input", recalculateFees);
  });
  recalculateFees();

  // 3. Dynamic Formset Row Cloning (Courses & Schedules)
  document.querySelectorAll(".add-formset-row").forEach((btn) => {
    btn.addEventListener("click", () => {
      const prefix = btn.dataset.prefix;
      const container = document.getElementById(`${prefix}-container`);
      const template = document.getElementById(`${prefix}-empty-template`);
      const totalFormsInput = document.getElementById(`id_${prefix}-TOTAL_FORMS`);
      if (!container || !template || !totalFormsInput) return;

      const idx = parseInt(totalFormsInput.value, 10);
      const html = template.innerHTML.replace(/__prefix__/g, idx);
      container.insertAdjacentHTML("beforeend", html);
      totalFormsInput.value = idx + 1;
      recalculateFees();
    });
  });

  // 4. Smooth AJAX Month Switching for Student Attendance Calendar
  const calCard = document.getElementById("attendance-calendar-card");
  if (calCard) {
    calCard.addEventListener("click", async (e) => {
      const link = e.target.closest(".cal-nav-link");
      if (!link) return;

      e.preventDefault();
      calCard.style.opacity = "0.5";

      try {
        const response = await fetch(link.href, {
          headers: { "X-Requested-With": "XMLHttpRequest" },
        });
        if (!response.ok) throw new Error("Failed to load month");

        const html = await response.text();
        const doc = new DOMParser().parseFromString(html, "text/html");
        const updatedCard = doc.getElementById("attendance-calendar-card");

        if (updatedCard) {
          calCard.innerHTML = updatedCard.innerHTML;
          window.history.replaceState({}, "", link.href);
        }
      } catch (err) {
        // Fallback to normal navigation if fetch fails
        window.location.href = link.href;
      } finally {
        calCard.style.opacity = "1";
      }
    });
  }

  // 5. Live Shift + Course Trainer Dropdown Loader (Admission, Edit & Start Course)
  const getOrCreateTrainerHint = (trainerSelect) => {
    let hint = trainerSelect.parentElement?.querySelector(".trainer-filter-hint");
    if (!hint) {
      hint = document.createElement("small");
      hint.className = "trainer-filter-hint";
      hint.style.cssText = "display:block; margin-top:4px; font-size:0.75rem; color:#4b5563;";
      trainerSelect.insertAdjacentElement("afterend", hint);
    }
    return hint;
  };

  const setSelectOptions = (selectEl, placeholderText, items, preferredValue) => {
    selectEl.innerHTML = "";
    const blankOpt = document.createElement("option");
    blankOpt.value = "";
    blankOpt.textContent = placeholderText;
    selectEl.appendChild(blankOpt);

    items.forEach((t) => {
      const opt = document.createElement("option");
      opt.value = String(t.id);
      opt.textContent = t.label || t.name;
      selectEl.appendChild(opt);
    });

    if (preferredValue && items.some((t) => String(t.id) === String(preferredValue))) {
      selectEl.value = String(preferredValue);
    } else if (items.length === 1) {
      selectEl.value = String(items[0].id);
    } else {
      selectEl.value = "";
    }
  };

  const refreshAvailableTrainers = async (scope) => {
    if (!scope) return;
    const batchSelect = scope.querySelector('select[name="batch"], select[name$="-batch"]');
    const trainerSelect = scope.querySelector('select[name="trainer"], select[name$="-trainer"]');
    if (!batchSelect || !trainerSelect) return;

    const centerSelect = scope.querySelector('select[name="center"], select[name$="-center"]');
    const courseSelect = scope.querySelector('select[name="course"], select[name$="-course"]');
    const courseId = courseSelect
      ? courseSelect.value
      : (scope.dataset.courseId || scope.closest("[data-course-id]")?.dataset.courseId || "");

    const hint = getOrCreateTrainerHint(trainerSelect);
    const reqId = (trainerSelect._reqId || 0) + 1;
    trainerSelect._reqId = reqId;

    if (!batchSelect.value) {
      setSelectOptions(trainerSelect, "Select a batch first", [], "");
      hint.textContent = "";
      return;
    }

    const prevVal = trainerSelect.value;
    const trainersUrl =
      scope.dataset.trainersUrl ||
      scope.closest("[data-trainers-url]")?.dataset.trainersUrl ||
      "/students/api/available-trainers/";

    const params = new URLSearchParams({ batch_id: batchSelect.value });
    if (centerSelect?.value) params.set("center_id", centerSelect.value);
    if (courseId) params.set("course_id", courseId);

    hint.style.color = "#4b5563";
    hint.textContent = "Checking available trainers...";

    try {
      const res = await fetch(`${trainersUrl}?${params.toString()}`, {
        headers: { "X-Requested-With": "XMLHttpRequest" },
      });
      if (!res.ok) throw new Error("Trainer lookup failed");
      const data = await res.json();

      // Ignore stale responses if user changed selection again
      if (trainerSelect._reqId !== reqId) return;

      const trainers = data.trainers || [];
      if (trainers.length > 0) {
        setSelectOptions(
          trainerSelect,
          "--------- Select Available Trainer ---------",
          trainers,
          prevVal
        );
        hint.style.color = "#065f46";
        if (data.course_filtered) {
          hint.textContent = `Filtered by shift + course (${trainers.length} available).`;
        } else if (courseId) {
          hint.textContent = `No trainer mapped to this course yet — showing ${trainers.length} shift-available trainer(s).`;
        } else {
          hint.textContent = `${trainers.length} trainer(s) available for this shift.`;
        }
      } else {
        setSelectOptions(trainerSelect, "No trainer is available", [], "");
        hint.style.color = "#b45309";
        hint.textContent = data.course_filtered
          ? "No trainer assigned to this course covers this batch shift."
          : "No trainer shift covers this batch timing.";
      }
    } catch (err) {
      if (trainerSelect._reqId !== reqId) return;
      hint.style.color = "#991b1b";
      hint.textContent = "Could not load available trainers. Please try again.";
    }
  };

  document.addEventListener("change", (e) => {
    const el = e.target;
    if (el.tagName !== "SELECT" || el.closest(".filter-bar")) return;
    if (/(^|-)(course|center|batch)$/.test(el.name || "")) {
      const scope = el.closest(".formset-row") || el.closest("form");
      refreshAvailableTrainers(scope);
    }
  });

  // Conditional Lead Source Fields on Student Admission & Edit Forms
  const leadSourceSelect = document.getElementById("id_lead_source");
  if (leadSourceSelect) {
    const conditionalBlocks = document.querySelectorAll(".source-conditional");
    const toggleSourceFields = () => {
      const selected = leadSourceSelect.value;
      conditionalBlocks.forEach((block) => {
        block.style.display = block.dataset.source === selected ? "" : "none";
      });
    };
    leadSourceSelect.addEventListener("change", toggleSourceFields);
    toggleSourceFields(); // Reveals the right field immediately on Edit / 1-click Conversion
  }
});