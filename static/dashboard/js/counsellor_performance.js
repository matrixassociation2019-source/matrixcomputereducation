document.addEventListener("DOMContentLoaded", () => {
  const table = document.getElementById("js-counsellor-perf-table");
  if (!table) return;

  const tbody = table.querySelector("tbody");
  const sortButtons = Array.from(table.querySelectorAll(".js-cp-sort"));
  if (!tbody || !sortButtons.length) return;

  let activeCol = -1;
  let activeDir = "desc";

  sortButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      const colIndex = Number(btn.dataset.colIndex);
      const sortType = btn.dataset.sortType || "num";

      if (activeCol === colIndex) {
        activeDir = activeDir === "desc" ? "asc" : "desc";
      } else {
        activeCol = colIndex;
        activeDir = sortType === "text" ? "asc" : "desc";
      }

      const rows = Array.from(tbody.querySelectorAll("tr"));
      rows.sort((rowA, rowB) => {
        const cellA = rowA.children[colIndex];
        const cellB = rowB.children[colIndex];
        const valA = cellA ? cellA.dataset.sortValue || "" : "";
        const valB = cellB ? cellB.dataset.sortValue || "" : "";

        if (sortType === "text") {
          const cmp = valA.localeCompare(valB, undefined, { sensitivity: "base" });
          return activeDir === "asc" ? cmp : -cmp;
        }

        const numA = parseFloat(valA) || 0;
        const numB = parseFloat(valB) || 0;
        return activeDir === "asc" ? numA - numB : numB - numA;
      });

      rows.forEach((row) => tbody.appendChild(row));

      sortButtons.forEach((b) => {
        const indicator = b.querySelector(".cp-sort-indicator");
        if (b === btn) {
          b.classList.add("is-sorted");
          if (indicator) indicator.textContent = activeDir === "asc" ? "▲" : "▼";
        } else {
          b.classList.remove("is-sorted");
          if (indicator) indicator.textContent = "⇅";
        }
      });
    });
  });
});