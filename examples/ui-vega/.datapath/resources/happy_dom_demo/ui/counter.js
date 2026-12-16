let count = 0;
const label = document.createElement("p");
const button = document.createElement("button");

label.textContent = "Count: 0";
button.type = "button";
button.textContent = "Increment";
button.addEventListener("click", () => {
  count += 1;
  label.textContent = "Count: " + count;
});
document.body.append(label, button);
