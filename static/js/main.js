document.addEventListener("DOMContentLoaded", function () {
    const toggleBtn = document.getElementById("sidebarToggle");
    const sidebar = document.getElementById("appSidebar");
    if (toggleBtn && sidebar) {
        toggleBtn.addEventListener("click", function (e) {
            e.stopPropagation();
            sidebar.classList.toggle("open");
        });
        document.addEventListener("click", function (e) {
            if (sidebar.classList.contains("open") && !sidebar.contains(e.target) && e.target !== toggleBtn) {
                sidebar.classList.remove("open");
            }
        });
        document.addEventListener("keydown", function (e) {
            if (e.key === "Escape" && sidebar.classList.contains("open")) {
                sidebar.classList.remove("open");
            }
        });
    }

    // Study Materials type toggle clarity
    const matTypeSelect = document.getElementById("matTypeSelect");
    if (matTypeSelect) {
        const fileInput = document.querySelector('input[name="material_file"]');
        const urlInput = document.querySelector('input[name="external_url"]');
        const syncMaterialInputs = function () {
            const isLink = matTypeSelect.value === "link";
            if (fileInput) fileInput.disabled = isLink;
            if (urlInput) urlInput.disabled = !isLink;
        };
        matTypeSelect.addEventListener("change", syncMaterialInputs);
        syncMaterialInputs();
    }

    // Attendance Method 2: Mark all Present helper
    const markAllPresentBtn = document.getElementById("markAllPresentBtn");
    if (markAllPresentBtn) {
        markAllPresentBtn.addEventListener("click", function () {
            document.querySelectorAll('input.att-radio-present').forEach(function (radio) {
                radio.checked = true;
            });
            updateAttendancePreviewCounts();
        });
    }

    document.querySelectorAll('input.att-radio-present, input.att-radio-absent').forEach(function (radio) {
        radio.addEventListener("change", updateAttendancePreviewCounts);
    });
    updateAttendancePreviewCounts();
});

function updateAttendancePreviewCounts() {
    const presentCountEl = document.getElementById("attPresentCount");
    const absentCountEl = document.getElementById("attAbsentCount");
    if (!presentCountEl || !absentCountEl) return;

    let present = 0;
    let absent = 0;
    document.querySelectorAll('input.att-radio-present:checked').forEach(() => present++);
    document.querySelectorAll('input.att-radio-absent:checked').forEach(() => absent++);
    presentCountEl.textContent = present;
    absentCountEl.textContent = absent;
}
