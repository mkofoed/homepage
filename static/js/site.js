// Site chrome: navigation menus, theme toggle, the hero session log, and opt-in reveals.
(() => {
    const root = document.documentElement;
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    // ── Dropdown menus ────────────────────────────────────────
    const closeMenus = ({ restoreFocus = false } = {}) => {
        document.querySelectorAll(".dropdown-panel:not(.hidden)").forEach((menu) => {
            menu.classList.add("hidden");
            const trigger = document.getElementById(`${menu.id}-button`);
            if (trigger) {
                trigger.setAttribute("aria-expanded", "false");
                if (restoreFocus) trigger.focus();
            }
        });
    };

    document.querySelectorAll('button[aria-controls$="-menu"]:not(#mobile-menu-btn)').forEach((button) => {
        button.addEventListener("click", () => {
            const menu = document.getElementById(button.getAttribute("aria-controls"));
            if (!menu) return;
            const wasHidden = menu.classList.contains("hidden");
            closeMenus();
            if (wasHidden) {
                menu.classList.remove("hidden");
                button.setAttribute("aria-expanded", "true");
            }
        });
    });

    // ── Mobile menu ───────────────────────────────────────────
    const mobileButton = document.getElementById("mobile-menu-btn");
    const mobileMenu = document.getElementById("mobile-menu");
    const toggleMobileMenu = () => {
        mobileMenu.classList.toggle("hidden");
        const isOpen = !mobileMenu.classList.contains("hidden");
        mobileButton.querySelector("i").className = isOpen ? "bi bi-x-lg" : "bi bi-list";
        mobileButton.setAttribute("aria-expanded", String(isOpen));
        mobileButton.setAttribute("aria-label", isOpen ? "Close menu" : "Open menu");
    };
    if (mobileButton && mobileMenu) {
        mobileButton.addEventListener("click", toggleMobileMenu);
        mobileMenu.addEventListener("click", (event) => {
            if (event.target.closest("a")) toggleMobileMenu();
        });
    }

    document.addEventListener("click", (event) => {
        if (!event.target.closest(".dropdown-panel") && !event.target.closest('[aria-controls$="-menu"]')) {
            closeMenus();
        }
    });
    document.addEventListener("keydown", (event) => {
        if (event.key !== "Escape") return;
        closeMenus({ restoreFocus: true });
        if (mobileMenu && !mobileMenu.classList.contains("hidden")) toggleMobileMenu();
    });

    // ── Theme toggle ──────────────────────────────────────────
    const syncThemeButtons = () => {
        const isDark = root.getAttribute("data-theme") !== "light";
        const label = isDark ? "Switch to light theme" : "Switch to dark theme";
        document.querySelectorAll("[data-theme-toggle]").forEach((button) => {
            button.querySelector("i").className = isDark ? "bi bi-sun" : "bi bi-moon-stars";
            button.setAttribute("aria-label", label);
            button.setAttribute("title", label);
        });
    };
    document.querySelectorAll("[data-theme-toggle]").forEach((button) => {
        button.addEventListener("click", () => {
            const next = root.getAttribute("data-theme") === "light" ? "dark" : "light";
            root.setAttribute("data-theme", next);
            try {
                localStorage.setItem("theme", next);
            } catch (_) {
                // Theme still applies to the current page when storage is unavailable.
            }
            syncThemeButtons();
            document.dispatchEvent(new CustomEvent("themechange", { detail: { theme: next } }));
        });
    });
    syncThemeButtons();

    // ── Hero session log: one orchestrated reveal on load ─────
    const session = document.querySelector("[data-session-log]");
    if (session && !reducedMotion && "IntersectionObserver" in window) {
        const lines = [...session.querySelectorAll(".session__line")];
        session.classList.add("is-playing");
        // Play once, when the panel is actually visible (it sits below the fold on phones).
        const sessionObserver = new IntersectionObserver(
            (entries) => {
                if (!entries.some((entry) => entry.isIntersecting)) return;
                sessionObserver.disconnect();
                lines.forEach((line, index) => {
                    window.setTimeout(() => line.classList.add("is-shown"), 200 + index * 420);
                });
            },
            { threshold: 0.35 },
        );
        sessionObserver.observe(session);
    }

    // ── Opt-in scroll reveal for inner pages ──────────────────
    const revealables = document.querySelectorAll(".reveal");
    if (reducedMotion || !("IntersectionObserver" in window)) {
        revealables.forEach((element) => element.classList.add("visible"));
    } else {
        const observer = new IntersectionObserver(
            (entries) => {
                entries.forEach((entry) => {
                    if (entry.isIntersecting) {
                        entry.target.classList.add("visible");
                        observer.unobserve(entry.target);
                    }
                });
            },
            { threshold: 0.08 },
        );
        revealables.forEach((element) => observer.observe(element));
    }
})();
