// Totals here are a preview. The server recalculates everything when saving.
const $ = (id) => document.getElementById(id);
const token = document.querySelector('meta[name="csrf-token"]').content;
const emptyRow = $("lines").innerHTML;
const cart = new Map();

const money = (paise) =>
  (paise / 100).toLocaleString("en-IN", { style: "currency", currency: "INR" });

function amounts(line) {
  const subtotal = line.price_paise * line.quantity;
  const tax = Math.floor((subtotal * line.tax_basis_points + 5000) / 10000);
  return { subtotal, tax, total: subtotal + tax };
}

function showMessage(text = "") {
  $("message").textContent = text;
  $("message").hidden = !text;
}

function updateTotals() {
  let subtotal = 0;
  let tax = 0;
  for (const line of cart.values()) {
    const sums = amounts(line);
    subtotal += sums.subtotal;
    tax += sums.tax;
    line.totalCell.textContent = money(sums.total);
  }
  $("subtotal").textContent = money(subtotal);
  $("tax").textContent = money(tax);
  $("total").textContent = money(subtotal + tax);
  $("save").disabled = cart.size === 0;
}

function cell(row, text, className = "num") {
  const td = row.insertCell();
  td.className = className;
  td.textContent = text;
  return td;
}

function addRow(line) {
  if (cart.size === 0) $("lines").replaceChildren();
  const row = $("lines").insertRow();
  cell(row, line.name, "");
  cell(row, money(line.price_paise));
  cell(row, `${line.tax_basis_points / 100}%`);

  line.input = document.createElement("input");
  Object.assign(line.input, { type: "number", min: 1, max: line.stock, step: 1, value: 1 });
  line.input.setAttribute("aria-label", `Quantity of ${line.name}`);
  line.input.addEventListener("change", () => setQuantity(line, Number(line.input.value)));
  cell(row, "").append(line.input);
  line.totalCell = cell(row, "");

  const remove = document.createElement("button");
  remove.type = "button";
  remove.textContent = "Remove";
  remove.setAttribute("aria-label", `Remove ${line.name}`);
  remove.addEventListener("click", () => {
    cart.delete(line.barcode);
    row.remove();
    if (cart.size === 0) $("lines").innerHTML = emptyRow;
    showMessage();
    updateTotals();
    $("barcode").focus();
  });
  cell(row, "").append(remove);
  cart.set(line.barcode, line);
}

function setQuantity(line, quantity) {
  if (!Number.isInteger(quantity) || quantity < 1) {
    showMessage("Quantity must be a whole number, 1 or more.");
  } else if (quantity > line.stock) {
    showMessage(`Only ${line.stock} of ${line.name} left in stock.`);
  } else {
    line.quantity = quantity;
    showMessage();
  }
  line.input.value = line.quantity;
  updateTotals();
}

async function request(url, options) {
  let response;
  try {
    response = await fetch(url, options);
  } catch {
    throw new Error("Could not reach the server. Check Bills before trying again.");
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || "Something went wrong. Try again.");
  return data;
}

$("scan").addEventListener("submit", async (event) => {
  event.preventDefault();
  const barcode = $("barcode").value.trim();
  // Clear straight away so a scanner can send the next code.
  $("barcode").value = "";
  $("barcode").focus();
  if (!barcode) return;
  try {
    const product = await request(`/api/products/${encodeURIComponent(barcode)}`);
    const line = cart.get(product.barcode);
    if (line) {
      setQuantity(line, line.quantity + 1);
    } else if (product.stock < 1) {
      showMessage(`${product.name} is out of stock.`);
    } else {
      addRow({ ...product, quantity: 1 });
      showMessage();
      updateTotals();
    }
  } catch (error) {
    showMessage(error.message);
  }
});

$("save").addEventListener("click", async () => {
  $("save").disabled = true;
  const items = [...cart.values()].map(({ barcode, quantity }) => ({ barcode, quantity }));
  try {
    const bill = await request("/api/bills", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": token },
      body: JSON.stringify({ customer_name: $("customer").value, items }),
    });
    window.location.assign(bill.url);
  } catch (error) {
    showMessage(error.message);
    $("save").disabled = false;
  }
});
