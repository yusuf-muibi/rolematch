// Adds a copy button beside each finished text. Without scripts the text can still be selected by hand.
for (const box of document.querySelectorAll("[data-copy]")) {
  const label = box.dataset.copy;
  const button = document.createElement("button");
  button.type = "button";
  button.className = "plain copy";
  button.textContent = label;
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(box.value);
      button.textContent = "Copied";
    } catch {
      box.select(); // the browser said no, so leave the text selected, ready for Ctrl+C
      button.textContent = "Selected, now press Ctrl+C";
    }
    setTimeout(() => { button.textContent = label; }, 2500);
  });
  button.setAttribute("aria-live", "polite");
  box.closest(".field").querySelector("label").after(button);
}
