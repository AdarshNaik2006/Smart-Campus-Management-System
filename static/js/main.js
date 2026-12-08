document.addEventListener("DOMContentLoaded", function () {
    const toggleBtn = document.getElementById("sidebarToggle");
    const sidebar = document.getElementById("appSidebar");
    if (toggleBtn && sidebar) {
        toggleBtn.addEventListener("click", function () {
            sidebar.classList.toggle("open");
        });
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
