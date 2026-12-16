/* Progressive enhancements: mobile navigation toggle and delete confirmations. */
(function () {
    "use strict";

    var toggle = document.querySelector(".nav-toggle");
    var menu = document.getElementById("primary-menu");
    if (toggle && menu) {
        toggle.addEventListener("click", function () {
            var open = menu.classList.toggle("nav-open");
            toggle.setAttribute("aria-expanded", open ? "true" : "false");
        });
    }

    var forms = document.querySelectorAll("form[data-confirm]");
    forms.forEach(function (form) {
        form.addEventListener("submit", function (event) {
            var message = form.getAttribute("data-confirm") || "Are you sure?";
            if (!window.confirm(message)) {
                event.preventDefault();
            }
        });
    });
})();
