document.addEventListener("DOMContentLoaded", function () {
    const toggleBtn = document.getElementById("sidebarToggle");
    const sidebar = document.getElementById("appSidebar");
    const sidebarBackdrop = document.getElementById("sidebarBackdrop");
    const appWrapper = document.querySelector(".app-wrapper");
    const collapseBtn = document.getElementById("sidebarCollapseToggle");
    if (toggleBtn && sidebar) {
        const closeMobileSidebar = function () {
            sidebar.classList.remove("open");
            if (appWrapper) appWrapper.classList.remove("mobile-nav-open");
            toggleBtn.setAttribute("aria-expanded", "false");
        };
        toggleBtn.addEventListener("click", function () {
            const isOpen = sidebar.classList.toggle("open");
            if (appWrapper) appWrapper.classList.toggle("mobile-nav-open", isOpen);
            toggleBtn.setAttribute("aria-expanded", String(isOpen));
        });
        if (sidebarBackdrop) sidebarBackdrop.addEventListener("click", closeMobileSidebar);
        document.addEventListener("keydown", function (e) {
            if (e.key === "Escape" && sidebar.classList.contains("open")) closeMobileSidebar();
        });
    }

    if (collapseBtn && appWrapper) {
        const setCollapsed = function (isCollapsed) {
            appWrapper.classList.toggle("sidebar-collapsed", isCollapsed);
            collapseBtn.setAttribute("aria-expanded", String(!isCollapsed));
            collapseBtn.setAttribute("aria-label", isCollapsed ? "Expand navigation" : "Collapse navigation");
            const icon = collapseBtn.querySelector("i");
            if (icon) icon.className = isCollapsed ? "bi bi-layout-sidebar" : "bi bi-layout-sidebar-inset";
        };
        setCollapsed(false);
        collapseBtn.addEventListener("click", function () {
            setCollapsed(!appWrapper.classList.contains("sidebar-collapsed"));
        });
        sidebar.querySelectorAll(".sidebar-link").forEach(function (link) {
            const label = link.querySelector("span");
            if (label) {
                link.title = label.textContent.trim();
                link.setAttribute("aria-label", label.textContent.trim());
            }
        });
    }

    document.querySelectorAll("[data-password-toggle]").forEach(function (toggle) {
        toggle.addEventListener("click", function () {
            const input = document.getElementById(toggle.dataset.passwordToggle);
            if (!input) return;
            const showPassword = input.type === "password";
            input.type = showPassword ? "text" : "password";
            toggle.setAttribute("aria-pressed", String(showPassword));
            toggle.setAttribute("aria-label", showPassword ? "Hide password" : "Show password");
            const icon = toggle.querySelector("i");
            if (icon) icon.className = showPassword ? "bi bi-eye-slash" : "bi bi-eye";
        });
    });

    const loginModeMessages = {
        faculty: "Faculty access. Use your registered faculty email and password.",
        student: "Student access. Use your registered student email and password."
    };
    const loginModeButtons = document.querySelectorAll("[data-login-mode]");
    const loginModeHelper = document.querySelector("[data-login-helper]");
    const activateLoginMode = function (mode) {
        if (!loginModeMessages[mode]) return;

        loginModeButtons.forEach(function (button) {
            const isActive = button.dataset.loginMode === mode;
            button.classList.toggle("active", isActive);
            button.setAttribute("aria-pressed", String(isActive));
        });
        if (loginModeHelper) loginModeHelper.textContent = loginModeMessages[mode];
    };
    const requestedLoginMode = window.location.hash.slice(1);
    if (loginModeMessages[requestedLoginMode]) activateLoginMode(requestedLoginMode);
    loginModeButtons.forEach(function (button) {
        button.addEventListener("click", function () {
            activateLoginMode(button.dataset.loginMode);
        });
    });

    const recoveryToggle = document.querySelector("[data-password-recovery-toggle]");
    const recoveryPanel = document.getElementById("passwordRecoveryPanel");
    const recoveryClose = document.querySelector("[data-password-recovery-close]");
    if (recoveryToggle && recoveryPanel) {
        const setRecoveryOpen = function (isOpen) {
            recoveryPanel.hidden = !isOpen;
            recoveryToggle.setAttribute("aria-expanded", String(isOpen));
            if (isOpen && recoveryClose) {
                recoveryClose.focus();
            } else if (!isOpen) {
                recoveryToggle.focus();
            }
        };

        recoveryToggle.addEventListener("click", function () {
            setRecoveryOpen(recoveryPanel.hidden);
        });
        if (recoveryClose) {
            recoveryClose.addEventListener("click", function () {
                setRecoveryOpen(false);
            });
        }
        document.addEventListener("keydown", function (event) {
            if (event.key === "Escape" && !recoveryPanel.hidden) setRecoveryOpen(false);
        });
    }

    const loginForm = document.querySelector("[data-login-form]");
    if (loginForm) {
        const getLoginError = function (field) {
            if (field.validity.valueMissing) {
                return field.name === "email" ? "Enter your email address." : "Enter your password.";
            }
            if (field.type === "email" && field.validity.typeMismatch) {
                return "Enter a valid email address.";
            }
            return "";
        };
        const showLoginError = function (field) {
            const fieldGroup = field.closest(".input-group") || field;
            const fieldContainer = field.closest(".mb-3");
            let feedback = fieldContainer.querySelector('.login-inline-error[data-for="' + field.name + '"]');
            if (!feedback) {
                feedback = document.createElement("div");
                feedback.className = "invalid-feedback login-inline-error";
                feedback.dataset.for = field.name;
                feedback.id = field.name + "LoginError";
                fieldGroup.insertAdjacentElement("afterend", feedback);
            }
            feedback.textContent = getLoginError(field);
            field.classList.add("is-invalid");
            field.setAttribute("aria-invalid", "true");
            field.setAttribute("aria-describedby", feedback.id);
        };
        const clearLoginError = function (field) {
            const fieldContainer = field.closest(".mb-3");
            const feedback = fieldContainer.querySelector('.login-inline-error[data-for="' + field.name + '"]');
            if (feedback) feedback.remove();
            field.classList.remove("is-invalid");
            field.removeAttribute("aria-invalid");
            field.removeAttribute("aria-describedby");
        };

        loginForm.addEventListener("invalid", function (event) {
            const field = event.target;
            if (!(field instanceof HTMLInputElement) || !["email", "password"].includes(field.name)) return;
            event.preventDefault();
            showLoginError(field);
        }, true);
        loginForm.addEventListener("input", function (event) {
            const field = event.target;
            if (!(field instanceof HTMLInputElement) || !["email", "password"].includes(field.name)) return;
            if (field.checkValidity()) {
                clearLoginError(field);
            } else if (field.classList.contains("is-invalid")) {
                showLoginError(field);
            }
        });
        loginForm.addEventListener("submit", function () {
            const submitButton = loginForm.querySelector("[data-login-submit]");
            if (!submitButton) return;

            const spinner = document.createElement("span");
            spinner.className = "spinner-border spinner-border-sm me-2";
            spinner.setAttribute("aria-hidden", "true");
            submitButton.disabled = true;
            submitButton.setAttribute("aria-busy", "true");
            submitButton.classList.add("is-loading");
            submitButton.replaceChildren(spinner, document.createTextNode("Signing in..."));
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

    // Dropdown menu positioning, z-index elevation, outside click & Escape handling
    const dropdownToggles = document.querySelectorAll('[data-bs-toggle="dropdown"]');
    dropdownToggles.forEach(function (toggle) {
        if (!toggle.hasAttribute("data-bs-popper-config") && (toggle.closest(".table-responsive") || toggle.closest(".academic-table-wrap") || toggle.closest(".scms-card"))) {
            toggle.setAttribute("data-bs-popper-config", '{"strategy":"fixed"}');
        }
    });

    const clampDropdownToViewport = function (dropdownRoot) {
        const menu = dropdownRoot ? dropdownRoot.querySelector(".dropdown-menu") : null;
        if (!menu || !menu.classList.contains("show")) return;

        menu.style.maxHeight = "";
        menu.style.overflowY = "";
        const rect = menu.getBoundingClientRect();
        const pad = 8;
        const maxBottom = window.innerHeight - pad;
        if (rect.height > window.innerHeight - pad * 2) {
            menu.style.maxHeight = (window.innerHeight - pad * 2) + "px";
            menu.style.overflowY = "auto";
        }
        const currentTransform = menu.style.transform || "";
        if (rect.right > window.innerWidth - pad) {
            const shiftX = Math.round((window.innerWidth - pad) - rect.right);
            menu.style.transform = currentTransform + " translateX(" + shiftX + "px)";
        } else if (rect.left < pad) {
            const shiftX = Math.round(pad - rect.left);
            menu.style.transform = currentTransform + " translateX(" + shiftX + "px)";
        }
        const updatedRect = menu.getBoundingClientRect();
        if (updatedRect.bottom > maxBottom) {
            const overflowY = Math.round(updatedRect.bottom - maxBottom);
            const trigger = dropdownRoot.querySelector('[data-bs-toggle="dropdown"]');
            const triggerRect = trigger ? trigger.getBoundingClientRect() : null;
            if (triggerRect && triggerRect.top > updatedRect.height + pad) {
                const liftY = Math.round(updatedRect.height + triggerRect.height + 6);
                menu.style.transform = (menu.style.transform || "") + " translateY(-" + liftY + "px)";
            } else {
                menu.style.maxHeight = Math.max(140, updatedRect.height - overflowY) + "px";
                menu.style.overflowY = "auto";
            }
        }
    };

    document.addEventListener("show.bs.dropdown", function (event) {
        const currentRoot = event.target.closest(".dropdown");
        document.querySelectorAll('.dropdown-toggle.show[data-bs-toggle="dropdown"]').forEach(function (openToggle) {
            const openRoot = openToggle.closest(".dropdown");
            if (openRoot && openRoot !== currentRoot && typeof bootstrap !== "undefined" && bootstrap.Dropdown) {
                const instance = bootstrap.Dropdown.getInstance(openToggle);
                if (instance) instance.hide();
            }
        });
        if (currentRoot) {
            currentRoot.classList.add("is-menu-open");
            const hostCard = currentRoot.closest(".scms-card");
            if (hostCard) hostCard.classList.add("dropdown-host-open");
            const hostTopbar = currentRoot.closest(".topbar");
            if (hostTopbar) hostTopbar.classList.add("topbar-menu-open");
        }
    });

    document.addEventListener("shown.bs.dropdown", function (event) {
        const currentRoot = event.target.closest(".dropdown");
        window.requestAnimationFrame(function () {
            clampDropdownToViewport(currentRoot);
        });
    });

    document.addEventListener("hide.bs.dropdown", function (event) {
        const currentRoot = event.target.closest(".dropdown");
        if (currentRoot) {
            currentRoot.classList.remove("is-menu-open");
            const menu = currentRoot.querySelector(".dropdown-menu");
            if (menu) {
                menu.style.maxHeight = "";
                menu.style.overflowY = "";
            }
            const hostCard = currentRoot.closest(".scms-card");
            if (hostCard && !hostCard.querySelector(".dropdown.is-menu-open")) {
                hostCard.classList.remove("dropdown-host-open");
            }
            const hostTopbar = currentRoot.closest(".topbar");
            if (hostTopbar && !hostTopbar.querySelector(".dropdown.is-menu-open")) {
                hostTopbar.classList.remove("topbar-menu-open");
            }
        }
    });

    document.addEventListener("keydown", function (event) {
        if (event.key !== "Escape") return;
        const openToggle = document.querySelector('.dropdown-toggle.show[data-bs-toggle="dropdown"]');
        if (openToggle && typeof bootstrap !== "undefined" && bootstrap.Dropdown) {
            const instance = bootstrap.Dropdown.getInstance(openToggle);
            if (instance) {
                instance.hide();
                openToggle.focus();
            }
        }
    });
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
