document.addEventListener("DOMContentLoaded", () => {
  // 1. Show / Hide Password Toggle
  document.querySelectorAll(".toggle-password").forEach((btn) => {
    btn.addEventListener("click", () => {
      const inputId = btn.getAttribute("data-target");
      const input = document.getElementById(inputId);
      if (!input) return;

      const isPassword = input.type === "password";
      input.type = isPassword ? "text" : "password";
      btn.textContent = isPassword ? "Hide" : "Show";
      btn.setAttribute("aria-label", isPassword ? "Hide password" : "Show password");
    });
  });

  // 2. Enforce 6-digit numeric-only OTP input
  const otpInput = document.getElementById("id_otp");
  if (otpInput) {
    otpInput.classList.add("otp-input");
    otpInput.setAttribute("inputmode", "numeric");
    otpInput.setAttribute("autocomplete", "one-time-code");

    otpInput.addEventListener("input", (e) => {
      e.target.value = e.target.value.replace(/\D/g, "").slice(0, 6);
    });
  }

  // 3. Live Password Match Indicator (Reset Verify Page)
  const newPw = document.getElementById("id_new_password");
  const confirmPw = document.getElementById("id_confirm_password");
  const matchHint = document.getElementById("pw-match-hint");

  if (newPw && confirmPw && matchHint) {
    const checkMatch = () => {
      if (!confirmPw.value) {
        matchHint.textContent = "";
        matchHint.className = "helper-text";
        return;
      }
      if (newPw.value === confirmPw.value) {
        matchHint.textContent = "Passwords match.";
        matchHint.className = "helper-text match-ok";
      } else {
        matchHint.textContent = "Passwords do not match.";
        matchHint.className = "helper-text match-bad";
      }
    };
    newPw.addEventListener("input", checkMatch);
    confirmPw.addEventListener("input", checkMatch);
  }

  // 4. Prevent Double Form Submission + Show Spinner
  document.querySelectorAll(".auth-form").forEach((form) => {
    form.addEventListener("submit", () => {
      const submitBtn = form.querySelector('button[type="submit"]');
      if (submitBtn) {
        submitBtn.classList.add("loading");
        submitBtn.disabled = true;
      }
    });
  });

  // 5. Dismiss Alerts
  document.querySelectorAll(".alert-close").forEach((btn) => {
    btn.addEventListener("click", () => {
      btn.closest(".alert")?.remove();
    });
  });
});