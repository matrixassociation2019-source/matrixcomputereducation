(function () {
  const modal = document.getElementById("wa-send-modal");
  if (!modal) return;

  const prepareUrl = modal.dataset.prepareUrl;
  const sendUrl = modal.dataset.sendUrl;

  const form = document.getElementById("wa-send-form");
  const providerBadge = document.getElementById("wa-provider-badge");
  const lastSentBar = document.getElementById("wa-last-sent-bar");
  const statusBar = document.getElementById("wa-status-bar");
  const tplSelect = document.getElementById("wa-template-select");
  const editTplLink = document.getElementById("wa-edit-tpl-link");
  const recSelect = document.getElementById("wa-recipient-select");
  const phoneInput = document.getElementById("wa-phone-input");
  const msgInput = document.getElementById("wa-message-input");
  const lockHint = document.getElementById("wa-lock-hint");
  const submitBtn = document.getElementById("wa-submit-btn");
  const fallbackWrap = document.getElementById("wa-fallback-link-wrap");
  const fallbackLink = document.getElementById("wa-fallback-link");

  const refInput = document.getElementById("wa-ref-input");
  const studentInput = document.getElementById("wa-student-input");
  const targetUserInput = document.getElementById("wa-target-user-input");
  const rtypeInput = document.getElementById("wa-rtype-input");
  const rnameInput = document.getElementById("wa-rname-input");
  const extraInput = document.getElementById("wa-extra-input");

  let state = {
    templates: [],
    recipients: [],
    extraContext: {},
    isManager: false,
    provider: "wa_me",
  };

  function setBar(el, msg, cls) {
    el.textContent = msg || "";
    el.className = "wa-notice" + (msg ? ` ${cls}` : "");
  }

  function openModal() {
    modal.classList.add("is-open");
    modal.setAttribute("aria-hidden", "false");
  }

  function closeModal() {
    modal.classList.remove("is-open");
    modal.setAttribute("aria-hidden", "true");
    setBar(statusBar, "", "");
    fallbackWrap.style.display = "none";
  }

  function syncRecipientFields() {
    const idx = recSelect.value;
    if (idx === "CUSTOM") {
      rtypeInput.value = "CUSTOM";
      rnameInput.value = "Custom Contact";
      targetUserInput.value = "";
      phoneInput.value = "";
      phoneInput.readOnly = false;
      phoneInput.focus();
      return;
    }
    const r = state.recipients[parseInt(idx, 10)];
    if (!r) return;
    rtypeInput.value = r.recipient_type;
    rnameInput.value = r.name;
    phoneInput.value = r.phone || "";
    phoneInput.readOnly = false;
    targetUserInput.value = r.user_id ? String(r.user_id) : "";
  }

  function syncTemplateFields() {
    const tpl = state.templates.find((t) => String(t.id) === String(tplSelect.value));
    if (!tpl) return;

    msgInput.value = tpl.rendered_body || "";
    msgInput.readOnly = !state.isManager;
    lockHint.textContent = state.isManager
      ? "(Manager: editable before send)"
      : "(Template locked by Manager)";

    if (state.isManager && tpl.edit_url) {
      editTplLink.href = tpl.edit_url;
      editTplLink.style.display = "inline";
    } else {
      editTplLink.style.display = "none";
    }

    // Auto-select matching default recipient if available with a phone number
    const preferredIdx = state.recipients.findIndex(
      (r) => r.recipient_type === tpl.default_recipient_type && r.has_phone
    );
    const anyPhoneIdx = state.recipients.findIndex((r) => r.has_phone);
    if (preferredIdx >= 0) {
      recSelect.value = String(preferredIdx);
    } else if (anyPhoneIdx >= 0) {
      recSelect.value = String(anyPhoneIdx);
    } else {
      recSelect.value = "CUSTOM";
    }
    syncRecipientFields();
  }

  async function openForTrigger(btn) {
    setBar(lastSentBar, "", "");
    setBar(statusBar, "", "");
    fallbackWrap.style.display = "none";
    providerBadge.textContent = "Loading template & recipient...";
    tplSelect.innerHTML = '<option value="">Loading...</option>';
    recSelect.innerHTML = '<option value="">Loading...</option>';
    phoneInput.value = "";
    msgInput.value = "";
    editTplLink.style.display = "none";
    submitBtn.disabled = true;
    openModal();

    const params = new URLSearchParams();
    const datasetMap = {
      waEvent: "event",
      studentId: "student_id",
      scheduleId: "schedule_id",
      timelogId: "timelog_id",
      targetUserId: "target_user_id",
      amount: "amount",
      unmarkedCount: "unmarked_count",
      receiptNo: "receipt_no",
      paymentMode: "payment_mode",
      date: "date",
      courses: "courses",
      remarks: "remarks",
      trainerName: "trainer_name",
      centerName: "center_name",
    };

    Object.entries(datasetMap).forEach(([dataKey, queryKey]) => {
      if (btn.dataset[dataKey]) {
        params.set(queryKey, btn.dataset[dataKey]);
      }
    });

    try {
      const res = await fetch(`${prepareUrl}?${params.toString()}`, {
        headers: { "X-Requested-With": "XMLHttpRequest" },
      });
      const data = await res.json();
      if (!res.ok || !data.ok) {
        setBar(statusBar, data.error || "Could not prepare WhatsApp message.", "is-err");
        return;
      }

      state.templates = data.templates || [];
      state.recipients = data.recipients || [];
      state.extraContext = data.extra_context || {};
      state.isManager = Boolean(data.is_manager);
      state.provider = data.provider || "wa_me";

      providerBadge.textContent =
        state.provider === "meta_cloud_api"
          ? "Mode: Meta WhatsApp Cloud API (Direct Send)"
          : "Mode: Free WhatsApp Web / App (wa.me)";
      submitBtn.textContent =
        state.provider === "meta_cloud_api" ? "Send Instantly (API)" : "Open in WhatsApp & Log";

      refInput.value = data.reference_key || "";
      studentInput.value = data.student_id || "";
      targetUserInput.value = data.target_user_id || "";
      if (extraInput) {
        extraInput.value = JSON.stringify(state.extraContext);
      }

      if (data.last_sent) {
        setBar(lastSentBar, data.last_sent, "is-info");
      }

      tplSelect.innerHTML = "";
      if (state.templates.length === 0) {
        tplSelect.innerHTML = '<option value="">No templates enabled for your role</option>';
        setBar(statusBar, "No active WhatsApp templates are available for your role.", "is-err");
        return;
      }
      state.templates.forEach((t) => {
        const opt = document.createElement("option");
        opt.value = String(t.id);
        opt.textContent = t.title;
        if (String(t.id) === String(data.selected_template_id)) opt.selected = true;
        tplSelect.appendChild(opt);
      });

      recSelect.innerHTML = "";
      state.recipients.forEach((r, i) => {
        const opt = document.createElement("option");
        opt.value = String(i);
        opt.textContent = r.has_phone ? `${r.label} (${r.phone})` : `${r.label} (No mobile saved)`;
        recSelect.appendChild(opt);
      });
      const customOpt = document.createElement("option");
      customOpt.value = "CUSTOM";
      customOpt.textContent = "Other / Custom Number...";
      recSelect.appendChild(customOpt);

      syncTemplateFields();
      submitBtn.disabled = false;
    } catch (err) {
      setBar(statusBar, "Network error loading WhatsApp preview.", "is-err");
    }
  }

  document.addEventListener("click", function (e) {
    const btn = e.target.closest(".wa-trigger-btn");
    if (!btn) return;
    e.preventDefault();
    openForTrigger(btn);
  });

  tplSelect.addEventListener("change", syncTemplateFields);
  recSelect.addEventListener("change", syncRecipientFields);

  form.addEventListener("submit", async function (e) {
    e.preventDefault();
    setBar(statusBar, "", "");
    fallbackWrap.style.display = "none";
    submitBtn.disabled = true;

    const formData = new FormData(form);
    formData.set("extra_context", JSON.stringify(state.extraContext || {}));

    try {
      const res = await fetch(sendUrl, {
        method: "POST",
        body: formData,
        headers: { "X-Requested-With": "XMLHttpRequest" },
      });
      const data = await res.json();

      if (!res.ok || !data.ok) {
        setBar(statusBar, data.error || "Failed to dispatch WhatsApp message.", "is-err");
        submitBtn.disabled = false;
        return;
      }

      if (data.provider === "meta_cloud_api") {
        setBar(statusBar, "Message sent via Meta WhatsApp Cloud API and logged.", "is-ok");
      } else {
        setBar(statusBar, "Logged in MIS! Opening WhatsApp chat...", "is-ok");
        const popup = window.open(data.wa_url, "_blank", "noopener,noreferrer");
        if (!popup) {
          fallbackLink.href = data.wa_url;
          fallbackWrap.style.display = "block";
        }
      }
      submitBtn.disabled = false;
    } catch (err) {
      setBar(statusBar, "Network error while sending message.", "is-err");
      submitBtn.disabled = false;
    }
  });

  document.getElementById("wa-close-btn").addEventListener("click", closeModal);
  document.getElementById("wa-cancel-btn").addEventListener("click", closeModal);
  modal.addEventListener("click", function (e) {
    if (e.target === modal) closeModal();
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && modal.classList.contains("is-open")) closeModal();
  });
})();