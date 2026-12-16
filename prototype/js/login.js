(function () {
  const book = document.getElementById("loginBook");
  const turnPage = document.getElementById("turnPage");
  const panel = document.getElementById("loginPanel");
  const form = document.getElementById("loginForm");
  const hint = document.getElementById("loginHint");

  if (!book || !turnPage || !panel || !form) return;

  let flipped = false;
  let redirecting = false;
  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function flip() {
    if (flipped) return;
    flipped = true;
    book.classList.add("is-flipped");
    panel.inert = false;
    panel.removeAttribute("aria-hidden");
    turnPage.setAttribute("aria-hidden", "true");
    turnPage.tabIndex = -1;
    if (hint) hint.textContent = "读者名册已经翻开 · 请在书页上认证";

    // Let the page finish turning before moving focus.
    window.setTimeout(function () {
      const firstInput = form.querySelector("input");
      if (firstInput) firstInput.focus({ preventScroll: true });
    }, reduceMotion ? 0 : 1150);
  }

  turnPage.addEventListener("click", function (event) {
    event.preventDefault();
    flip();
  });

  turnPage.addEventListener("keydown", function (event) {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      flip();
    }
  });

  book.addEventListener("click", function (event) {
    if (flipped) return;
    if (event.target.closest("a")) return;
    flip();
  });

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    if (redirecting) return;
    redirecting = true;
    const button = form.querySelector("button[type='submit']");
    if (button) {
      button.style.opacity = "0.7";
      button.querySelector("span:first-child").textContent = "正在翻页";
    }
    window.setTimeout(function () {
      if (form.dataset.backend === "true") {
        form.submit();
      } else {
        window.location.href = "home.html";
      }
    }, reduceMotion ? 50 : 520);
  });

  if (form.dataset.error === "true") {
    window.setTimeout(flip, reduceMotion ? 0 : 80);
  }
})();
