document.addEventListener("DOMContentLoaded", () => {
  // 1-Click "Mark All Present"
  const markAllBtn = document.getElementById("mark-all-present");
  if (markAllBtn) {
    markAllBtn.addEventListener("click", () => {
      document.querySelectorAll('input[type="radio"][value="PRESENT"]').forEach((radio) => {
        radio.checked = true;
      });
    });
  }
});