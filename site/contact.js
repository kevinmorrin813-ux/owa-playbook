/*
 * Contact form handling.
 *
 * Static sites can't send email on their own, so the form posts to a form
 * service. Set FORM_ENDPOINT to your endpoint (e.g. a Formspree form URL like
 * "https://formspree.io/f/xxxxxxx"). Until it is set, submitting opens the
 * visitor's email app with the message pre-filled, addressed to FALLBACK_EMAIL.
 */
const FORM_ENDPOINT = "";               // e.g. "https://formspree.io/f/xxxxxxx"
const FALLBACK_EMAIL = "you@example.com";

(function () {
  const form = document.getElementById("contact-form");
  if (!form) return;
  const status = document.getElementById("form-status");
  const button = form.querySelector('button[type="submit"]');

  const rules = {
    name: (v) => (v.trim() ? "" : "Please enter your name."),
    email: (v) =>
      !v.trim() ? "Please enter your email."
      : /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v.trim()) ? ""
      : "That email address doesn't look right.",
    message: (v) =>
      v.trim().length >= 10 ? "" : "Please write a message (at least 10 characters).",
  };

  function validateField(input) {
    const rule = rules[input.name];
    if (!rule) return true;
    const msg = rule(input.value);
    const field = input.closest(".field");
    document.getElementById(input.name + "-error").textContent = msg;
    input.setAttribute("aria-invalid", msg ? "true" : "false");
    if (msg) field.setAttribute("data-invalid", ""); else field.removeAttribute("data-invalid");
    return !msg;
  }

  // Validate on blur, and re-check live once a field has shown an error.
  Object.keys(rules).forEach((name) => {
    const input = form.elements[name];
    input.addEventListener("blur", () => validateField(input));
    input.addEventListener("input", () => {
      if (input.closest(".field").hasAttribute("data-invalid")) validateField(input);
    });
  });

  function setStatus(type, text) {
    status.dataset.type = type;
    status.textContent = text;
  }

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    setStatus("", "");

    const inputs = Object.keys(rules).map((n) => form.elements[n]);
    const valid = inputs.map(validateField).every(Boolean);
    if (!valid) {
      inputs.find((i) => i.getAttribute("aria-invalid") === "true").focus();
      return;
    }

    // Bot filled the hidden field: pretend success, send nothing.
    if (form.elements.website.value) {
      form.reset();
      setStatus("success", "Thanks! Your message has been sent.");
      return;
    }

    const data = {
      name: form.elements.name.value.trim(),
      email: form.elements.email.value.trim(),
      subject: form.elements.subject.value.trim(),
      message: form.elements.message.value.trim(),
    };

    if (!FORM_ENDPOINT) {
      const subject = data.subject || `Message from ${data.name}`;
      const body = `${data.message}\n\n— ${data.name} (${data.email})`;
      window.location.href =
        `mailto:${FALLBACK_EMAIL}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`;
      setStatus("success", "Opening your email app to send the message…");
      return;
    }

    button.disabled = true;
    button.textContent = "Sending…";
    try {
      const res = await fetch(FORM_ENDPOINT, {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify(data),
      });
      if (!res.ok) throw new Error("Request failed: " + res.status);
      form.reset();
      setStatus("success", "Thanks! Your message has been sent. I'll be in touch soon.");
    } catch (err) {
      setStatus("error", `Sorry, something went wrong. Please try again, or email ${FALLBACK_EMAIL} directly.`);
    } finally {
      button.disabled = false;
      button.textContent = "Send message";
    }
  });
})();
