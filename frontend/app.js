const API = "/api/v1";
const state = {
  token: localStorage.getItem("flashreserve_token"),
  email: localStorage.getItem("flashreserve_email"),
  events: [],
  offset: 0,
  hasNext: false,
  total: 0,
  selectedCategory: "",
  localSearch: "",
  activeEvent: null,
  seats: [],
  selectedSeat: null,
  reservation: null,
  reservationKey: null,
  bookingKey: null,
  authMode: "login",
};

const el = (id) => document.getElementById(id);
const grid = el("event-grid");
const authDialog = el("auth-dialog");
const eventDialog = el("event-dialog");
const currency = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });

function requestHeaders(extra = {}) {
  const headers = { ...extra };
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  return headers;
}

async function api(path, options = {}) {
  const headers = requestHeaders(options.headers || {});
  if (options.body) headers["Content-Type"] = "application/json";
  const response = await fetch(`${API}${path}`, { ...options, headers });
  const text = await response.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  if (!response.ok) {
    if (response.status === 401 && state.token) {
      state.token = null;
      state.email = null;
      localStorage.removeItem("flashreserve_token");
      localStorage.removeItem("flashreserve_email");
      updateAccountButton();
    }
    const detail = data?.detail;
    const message = data?.error?.message || (typeof detail === "string" ? detail : Array.isArray(detail) ? detail.map((x) => x.msg).join("; ") : null) || `Request failed (${response.status})`;
    const error = new Error(message);
    error.status = response.status;
    error.code = data?.error?.code;
    throw error;
  }
  return data;
}

function showToast(message) {
  const toast = el("toast");
  toast.textContent = message;
  toast.classList.add("show");
  window.clearTimeout(showToast.timer);
  showToast.timer = window.setTimeout(() => toast.classList.remove("show"), 3200);
}

function updateAccountButton() {
  const button = el("account-button");
  if (state.token) {
    button.textContent = state.email ? state.email.split("@")[0] : "Account · sign out";
    button.title = "Click to sign out";
    button.classList.add("signed-in");
  } else {
    button.textContent = "Sign in";
    button.title = "Sign in or create an account";
    button.classList.remove("signed-in");
  }
}

function dateParts(value) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return { month: "TBA", day: "—", full: "Date to be announced" };
  return {
    month: new Intl.DateTimeFormat("en", { month: "short" }).format(date).toUpperCase(),
    day: new Intl.DateTimeFormat("en", { day: "2-digit" }).format(date),
    full: new Intl.DateTimeFormat("en-IN", { weekday: "short", day: "numeric", month: "short", year: "numeric", hour: "numeric", minute: "2-digit" }).format(date),
  };
}

function artClass(category = "") {
  const value = category.toLowerCase();
  if (value.includes("music") || value.includes("concert")) return "art-music";
  if (value.includes("comedy")) return "art-comedy";
  if (value.includes("film") || value.includes("movie")) return "art-film";
  if (value.includes("theatre") || value.includes("theater")) return "art-theatre";
  if (value.includes("sport")) return "art-sports";
  return "art-music";
}

function artSymbol(category = "") {
  const value = category.toLowerCase();
  if (value.includes("comedy")) return "☻";
  if (value.includes("film") || value.includes("movie")) return "▣";
  if (value.includes("theatre") || value.includes("theater")) return "✧";
  if (value.includes("sport")) return "◉";
  if (value.includes("music") || value.includes("concert")) return "♫";
  return "✳";
}

function eventCard(event) {
  const date = dateParts(event.starts_at);
  const card = document.createElement("article");
  card.className = "event-card";
  card.innerHTML = `
    <div class="event-art ${artClass(event.category)}">
      <span class="event-date">${date.month}<b>${date.day}</b></span>
      <span class="event-art-symbol" aria-hidden="true">${artSymbol(event.category)}</span>
      <span class="event-art-label">${escapeHtml(event.category || "AN EXPERIENCE")}</span>
    </div>
    <div class="event-info">
      <span class="event-category">${escapeHtml(event.category || "Event")}</span>
      <h3 class="event-title">${escapeHtml(event.title)}</h3>
      <div class="event-place"><span>⌖</span><span>${escapeHtml(event.venue_name)} · ${escapeHtml(event.city)}</span></div>
      <div class="event-meta"><span class="event-price">Tickets from<b>₹${currency.format(Number(event.base_price))}</b></span><button class="book-button" type="button">Find a seat ↗</button></div>
    </div>`;
  card.querySelector(".book-button").addEventListener("click", () => openEvent(event));
  card.addEventListener("click", (e) => { if (!e.target.closest("button")) openEvent(event); });
  return card;
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[char]);
}

function updateFilterOptions() {
  const categories = [...new Set(state.events.map((event) => event.category).filter(Boolean))].sort();
  const cities = [...new Set(state.events.map((event) => event.city).filter(Boolean))].sort();
  const categorySelect = el("category-filter");
  const previousCategory = categorySelect.value;
  categorySelect.replaceChildren(new Option("All categories", ""), ...categories.map((category) => new Option(category, category)));
  if (categories.includes(previousCategory)) categorySelect.value = previousCategory;
  const citySelect = el("city-picker");
  const previousCity = citySelect.value;
  citySelect.replaceChildren(new Option("All cities", ""), ...cities.map((city) => new Option(city, city)));
  if (cities.includes(previousCity)) citySelect.value = previousCity;
}

function renderEvents() {
  const term = state.localSearch.trim().toLowerCase();
  const visible = state.events.filter((event) => {
    const categoryMatch = !state.selectedCategory || event.category.toLowerCase().includes(state.selectedCategory.toLowerCase());
    const textMatch = !term || `${event.title} ${event.category} ${event.venue_name} ${event.city}`.toLowerCase().includes(term);
    return categoryMatch && textMatch;
  });
  grid.replaceChildren(...visible.map(eventCard));
  el("empty-state").hidden = visible.length > 0;
  el("load-more").hidden = !state.hasNext;
  el("result-count").textContent = state.localSearch || state.selectedCategory
    ? `${visible.length} shown · ${state.total} events`
    : `${state.total} ${state.total === 1 ? "event" : "events"} to explore`;
}

function buildEventQuery(offset = 0) {
  const query = new URLSearchParams({ limit: "20", offset: String(offset) });
  const city = el("city-picker").value;
  const category = el("category-filter").value;
  const date = el("date-from").value;
  const maxPrice = el("max-price").value;
  if (city) query.set("city", city);
  if (category) query.set("category", category);
  if (date) query.set("date_from", `${date}T00:00:00Z`);
  if (maxPrice) query.set("max_price", maxPrice);
  return query;
}

async function loadEvents({ append = false } = {}) {
  const offset = append ? state.offset : 0;
  if (!append) {
    state.events = [];
    state.offset = 0;
    grid.innerHTML = '<div class="loading-card">Looking for good plans…</div>';
  }
  try {
    const page = await api(`/events?${buildEventQuery(offset)}`);
    state.events = append ? [...state.events, ...page.items] : page.items;
    state.offset = offset + page.items.length;
    state.hasNext = page.has_next;
    state.total = page.total;
    updateFilterOptions();
    renderEvents();
  } catch (error) {
    state.events = [];
    state.hasNext = false;
    grid.innerHTML = `<div class="load-error"><strong>We couldn’t load events.</strong><span>${escapeHtml(error.message)}</span><button class="outline-button" id="retry-events">Try again</button></div>`;
    el("retry-events").addEventListener("click", () => loadEvents());
    el("result-count").textContent = "Events unavailable";
  }
}

async function openEvent(event) {
  state.activeEvent = event;
  state.selectedSeat = null;
  state.reservation = null;
  state.reservationKey = null;
  state.bookingKey = null;
  el("event-title").textContent = event.title;
  el("dialog-category").textContent = event.category;
  el("dialog-symbol").textContent = artSymbol(event.category);
  el("dialog-meta").textContent = `${dateParts(event.starts_at).full} · ${event.city}`;
  el("dialog-venue").textContent = `${event.venue_name} · from ₹${currency.format(Number(event.base_price))}`;
  el("dialog-cover").className = `event-dialog-cover ${artClass(event.category)}`;
  el("event-error").textContent = "";
  el("reservation-panel").hidden = true;
  el("seat-grid").innerHTML = '<p class="seat-loading">Checking the seats…</p>';
  if (!eventDialog.open) eventDialog.showModal();
  try {
    const [details, seats] = await Promise.all([
      api(`/events/${event.id}`),
      api(`/events/${event.id}/seats`),
    ]);
    state.activeEvent = details;
    state.seats = seats;
    el("event-title").textContent = details.title;
    el("dialog-venue").textContent = `${details.venue_name} · from ₹${currency.format(Number(details.base_price))}`;
    renderSeats();
  } catch (error) {
    el("seat-grid").replaceChildren();
    el("event-error").textContent = error.message;
  }
}

function renderSeats() {
  const seatGrid = el("seat-grid");
  seatGrid.replaceChildren();
  for (const seat of state.seats) {
    const button = document.createElement("button");
    const availability = seat.availability.toLowerCase();
    button.type = "button";
    button.className = `seat ${availability}${state.selectedSeat?.event_seat_id === seat.event_seat_id ? " selected" : ""}`;
    button.textContent = seat.label;
    button.setAttribute("aria-label", `${seat.label}, ${availability}, ₹${currency.format(Number(seat.price))}`);
    button.disabled = availability !== "available" || Boolean(state.reservation);
    button.title = `${seat.label} · ₹${currency.format(Number(seat.price))} · ${availability}`;
    button.addEventListener("click", () => {
      state.selectedSeat = seat;
      state.reservationKey = null;
      renderSeats();
      renderReservationPanel();
    });
    seatGrid.append(button);
  }
  renderReservationPanel();
}

function renderReservationPanel() {
  const panel = el("reservation-panel");
  panel.replaceChildren();
  if (state.reservation) {
    panel.hidden = false;
    const title = document.createElement("strong");
    title.textContent = state.reservation.status === "CONVERTED" ? "Booking confirmed ✦" : `Seat ${state.reservation.seat_label} is held for you`;
    const copy = document.createElement("span");
    if (state.reservation.status === "CONVERTED") {
      copy.textContent = `Booking reference ${state.reservation.booking_id} · ₹${currency.format(Number(state.reservation.total_amount))}`;
    } else {
      copy.textContent = `Your hold expires at ${new Date(state.reservation.expires_at).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}. Confirm your booking to lock it in.`;
    }
    panel.append(title, copy);
    if (state.reservation.status !== "CONVERTED") {
      const button = document.createElement("button");
      button.className = "primary-button";
      button.type = "button";
      button.textContent = `Confirm booking · ₹${currency.format(Number(state.selectedSeat?.price || state.activeEvent.base_price))}   ↗`;
      button.addEventListener("click", confirmBooking);
      panel.append(button);
    }
  } else if (state.selectedSeat) {
    panel.hidden = false;
    const title = document.createElement("strong");
    title.textContent = `Seat ${state.selectedSeat.label} · ₹${currency.format(Number(state.selectedSeat.price))}`;
    const copy = document.createElement("span");
    copy.textContent = "We’ll hold this seat for a few minutes while you confirm.";
    const button = document.createElement("button");
    button.className = "primary-button";
    button.type = "button";
    button.textContent = state.token ? "Reserve this seat   ↗" : "Sign in to reserve   ↗";
    button.addEventListener("click", reserveSeat);
    panel.append(title, copy, button);
  } else {
    panel.hidden = true;
  }
}

function openAuth() {
  setAuthMode("login");
  el("auth-message").textContent = "Sign in to hold your seat.";
  if (!authDialog.open) authDialog.showModal();
}

async function reserveSeat() {
  if (!state.token) { openAuth(); return; }
  if (!state.selectedSeat || !state.activeEvent) return;
  const button = el("reservation-panel").querySelector("button");
  button.disabled = true;
  button.textContent = "Holding your seat…";
  el("event-error").textContent = "";
  state.reservationKey ||= crypto.randomUUID();
  try {
    state.reservation = await api("/reservations", {
      method: "POST",
      headers: { "Idempotency-Key": state.reservationKey },
      body: JSON.stringify({ event_id: state.activeEvent.id, event_seat_id: state.selectedSeat.event_seat_id }),
    });
    state.bookingKey = crypto.randomUUID();
    renderSeats();
    showToast(`Seat ${state.reservation.seat_label} held successfully`);
    refreshSeatsQuietly();
  } catch (error) {
    el("event-error").textContent = error.message;
    button.disabled = false;
    button.textContent = "Try reserving again   ↗";
    if (error.status === 401) openAuth();
  }
}

async function confirmBooking() {
  if (!state.token) { openAuth(); return; }
  const button = el("reservation-panel").querySelector("button");
  button.disabled = true;
  button.textContent = "Confirming…";
  el("event-error").textContent = "";
  try {
    const booking = await api("/bookings", {
      method: "POST",
      headers: { "Idempotency-Key": state.bookingKey || crypto.randomUUID() },
      body: JSON.stringify({ reservation_id: state.reservation.id }),
    });
    state.reservation.status = "CONVERTED";
    state.reservation.booking_id = booking.id;
    state.reservation.total_amount = booking.total_amount;
    renderReservationPanel();
    showToast("You’re booked. See you there! ✦");
    refreshSeatsQuietly();
  } catch (error) {
    el("event-error").textContent = error.message;
    button.disabled = false;
    button.textContent = "Try confirming again   ↗";
    if (error.status === 401) openAuth();
  }
}

async function refreshSeatsQuietly() {
  if (!state.activeEvent) return;
  try {
    state.seats = await api(`/events/${state.activeEvent.id}/seats`);
    renderSeats();
  } catch { /* The booking state stays visible; the next open refreshes inventory. */ }
}

function setAuthMode(mode) {
  state.authMode = mode;
  const registering = mode === "register";
  el("name-field").hidden = !registering;
  el("name-field").querySelector("input").required = registering;
  el("auth-form").elements.password.autocomplete = registering ? "new-password" : "current-password";
  el("auth-submit").innerHTML = `${registering ? "Create account" : "Sign in"} <span>↗</span>`;
  document.querySelectorAll(".auth-tab").forEach((tab) => tab.classList.toggle("active", tab.dataset.mode === mode));
  el("auth-message").textContent = "";
}

el("auth-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = new FormData(event.currentTarget);
  const payload = { email: String(form.get("email")).trim(), password: String(form.get("password")) };
  const button = el("auth-submit");
  button.disabled = true;
  el("auth-message").textContent = state.authMode === "login" ? "Signing you in…" : "Creating your account…";
  try {
    if (state.authMode === "register") {
      payload.full_name = String(form.get("full_name")).trim();
      await api("/auth/register", { method: "POST", body: JSON.stringify(payload) });
      setAuthMode("login");
      el("auth-form").elements.email.value = payload.email;
      el("auth-message").textContent = "Account created. Sign in to continue.";
    } else {
      const result = await api("/auth/login", { method: "POST", body: JSON.stringify(payload) });
      state.token = result.access_token;
      state.email = payload.email;
      localStorage.setItem("flashreserve_token", state.token);
      localStorage.setItem("flashreserve_email", state.email);
      updateAccountButton();
      authDialog.close();
      if (state.selectedSeat) renderReservationPanel();
      showToast("Welcome back. Pick your seat ✦");
    }
  } catch (error) {
    el("auth-message").textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

document.querySelectorAll(".auth-tab").forEach((tab) => tab.addEventListener("click", () => setAuthMode(tab.dataset.mode)));
document.querySelectorAll("[data-close]").forEach((button) => button.addEventListener("click", () => el(button.dataset.close).close()));
for (const dialog of [authDialog, eventDialog]) {
  dialog.addEventListener("click", (event) => { if (event.target === dialog) dialog.close(); });
}

el("account-button").addEventListener("click", () => {
  if (state.token) {
    state.token = null;
    state.email = null;
    localStorage.removeItem("flashreserve_token");
    localStorage.removeItem("flashreserve_email");
    updateAccountButton();
    showToast("You’ve been signed out");
  } else openAuth();
});

el("filter-form").addEventListener("submit", (event) => { event.preventDefault(); state.localSearch = el("filter-search").value; loadEvents(); });
el("filter-search").addEventListener("input", () => { state.localSearch = el("filter-search").value; renderEvents(); });
el("quick-search").addEventListener("input", (event) => { el("filter-search").value = event.target.value; state.localSearch = event.target.value; renderEvents(); document.querySelector("#discover").scrollIntoView({ behavior: "smooth" }); });
el("mobile-search").addEventListener("click", () => { document.querySelector("#discover").scrollIntoView({ behavior: "smooth" }); window.setTimeout(() => el("filter-search").focus(), 350); });
el("city-picker").addEventListener("change", () => loadEvents());
el("category-filter").addEventListener("change", () => { state.selectedCategory = ""; document.querySelectorAll(".category-chip").forEach((chip) => chip.classList.toggle("active", chip.dataset.category === "")); loadEvents(); });
el("date-from").addEventListener("change", () => loadEvents());
el("max-price").addEventListener("change", () => loadEvents());
document.querySelectorAll(".category-chip").forEach((chip) => chip.addEventListener("click", () => {
  state.selectedCategory = chip.dataset.category;
  el("category-filter").value = "";
  document.querySelectorAll(".category-chip").forEach((item) => item.classList.toggle("active", item === chip));
  renderEvents();
}));
el("load-more").addEventListener("click", () => loadEvents({ append: true }));
el("clear-filters").addEventListener("click", () => {
  el("city-picker").value = "";
  el("category-filter").value = "";
  el("date-from").value = "";
  el("max-price").value = "";
  el("filter-search").value = "";
  el("quick-search").value = "";
  state.localSearch = "";
  state.selectedCategory = "";
  document.querySelectorAll(".category-chip").forEach((chip) => chip.classList.toggle("active", chip.dataset.category === ""));
  loadEvents();
});

updateAccountButton();
loadEvents();
