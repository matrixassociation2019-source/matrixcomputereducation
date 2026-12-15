document.addEventListener("DOMContentLoaded", () => {
  // 1. Live Filter on Student List
  const searchInput = document.getElementById("student-search");
  const statusFilter = document.getElementById("student-status-filter");
  if (searchInput || statusFilter) {
    const rows = document.querySelectorAll(".student-row");
    const filterRows = () => {
      const q = (searchInput?.value || "").trim().toLowerCase();
      const st = statusFilter?.value || "all";
      rows.forEach((row) => {
        const matchText = row.dataset.search.toLowerCase().includes(q);
        const matchSt = st === "all" || row.dataset.status === st;
        row.style.display = matchText && matchSt ? "" : "none";
      });
    };
    searchInput?.addEventListener("input", filterRows);
    statusFilter?.addEventListener("change", filterRows);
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
        `Official: <strong>₹${totalOfficial.toFixed(2)}</strong>  |  ` +
        `Final Fee: <strong style="color:#065f46;">₹${finalFee.toFixed(2)}</strong>  |  ` +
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