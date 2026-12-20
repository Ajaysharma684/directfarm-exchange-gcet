document.addEventListener("DOMContentLoaded", () => {
  const path = window.location.pathname;
  const navUserText = (document.querySelector(".nav-user")?.textContent || "").toLowerCase();
  const isAdmin = navUserText.includes("(admin)");

  const esc = (s) =>
    String(s ?? "").replace(/[&<>"']/g, (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])
    );

  const parseNum = (text) => {
    const m = String(text || "").replace(/,/g, "").match(/-?\d+(\.\d+)?/);
    return m ? parseFloat(m[0]) : 0;
  };

  const animateValue = (el, target, prefix = "", suffix = "", decimals = 0) => {
    const duration = 450;
    const start = performance.now();
    const step = (now) => {
      const p = Math.min((now - start) / duration, 1);
      const ease = 1 - Math.pow(1 - p, 3);
      el.textContent = `${prefix}${(target * ease).toFixed(decimals)}${suffix}`;
      if (p < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  };

  const renderStatusBadge = (status) => {
    const cls = `df-status df-status-${String(status || "").toLowerCase()}`;
    return `<span class="${cls}">${esc(status)}</span>`;
  };

  document.querySelectorAll(".nav-links a").forEach((link) => {
    if (link.getAttribute("href") === path) link.classList.add("active-link");
  });

  document.querySelectorAll(".flash").forEach((el) => {
    el.addEventListener("click", () => {
      el.style.opacity = "0";
      setTimeout(() => el.remove(), 250);
    });
    if (el.classList.contains("flash-success")) {
      setTimeout(() => {
        el.style.opacity = "0";
        setTimeout(() => el.remove(), 250);
      }, 4000);
    }
  });

  const buildAdminOrdersConsole = (mountEl, onStatusUpdated) => {
    mountEl.innerHTML = `
      <div class="df-toolbar">
        <input type="search" class="df-search-input df-ord-search" placeholder="Search order #, crop, buyer name, email, phone or locality...">
        <div class="df-toolbar-actions">
          <div class="df-pill-group">
            <button type="button" class="df-filter-pill active" data-status="all">All</button>
            <button type="button" class="df-filter-pill" data-status="Pending">Pending</button>
            <button type="button" class="df-filter-pill" data-status="Confirmed">Confirmed</button>
            <button type="button" class="df-filter-pill" data-status="Fulfilled">Fulfilled</button>
            <button type="button" class="df-filter-pill" data-status="Cancelled">Cancelled</button>
          </div>
          <a href="/export/orders.csv" class="df-btn-outline">Export CSV</a>
        </div>
      </div>
      <div class="df-table-wrap">
        <table class="data-table df-admin-orders-table">
          <thead>
            <tr>
              <th>ORDER</th>
              <th>CROP &amp; QTY</th>
              <th>BUYER CONTACT &amp; LOCATION</th>
              <th>FARMER &amp; PICKUP</th>
              <th>TOTAL</th>
              <th>STATUS</th>
              <th>ACTIONS</th>
            </tr>
          </thead>
          <tbody><tr><td colspan="7" class="muted">Loading orders...</td></tr></tbody>
        </table>
      </div>
    `;

    const tbody = mountEl.querySelector("tbody");
    const searchInput = mountEl.querySelector(".df-ord-search");
    const pills = mountEl.querySelectorAll(".df-filter-pill");
    let allOrders = [];
    let activeStatus = "all";

    const renderRows = () => {
      const q = (searchInput.value || "").trim().toLowerCase();
      const filtered = allOrders.filter((o) => {
        if (activeStatus !== "all" && o.status !== activeStatus) return false;
        if (!q) return true;
        const blob = [
          `#${o.id}`, o.crop_name, o.category, o.status,
          o.buyer.name, o.buyer.email, o.buyer.phone, o.buyer.locality,
          o.farmer.name, o.farmer.email, o.farmer.phone, o.farmer.locality
        ].join(" ").toLowerCase();
        return blob.includes(q);
      });

      if (!filtered.length) {
        tbody.innerHTML = `<tr><td colspan="7" class="muted">No matching orders found.</td></tr>`;
        return;
      }

      tbody.innerHTML = filtered.map((o) => {
        const quickControl = o.next_statuses.length
          ? `<div class="df-inline-action">
               <select class="df-mini-select" data-order-id="${o.id}">
                 ${o.next_statuses.map((s) => `<option value="${esc(s)}">${esc(s)}</option>`).join("")}
               </select>
               <button type="button" class="df-mini-btn df-apply-status" data-order-id="${o.id}">Apply</button>
             </div>`
          : `<span class="muted small">Final state</span>`;

        return `
          <tr class="df-fade-in">
            <td>
              <strong>#${o.id}</strong>
              <div class="df-contact-meta">${esc(o.order_date)}</div>
            </td>
            <td>
              <strong>${esc(o.crop_name)}</strong>
              <div class="df-contact-meta">${esc(o.quantity)} ${esc(o.unit)} · ${esc(o.category)}</div>
            </td>
            <td>
              <div class="df-contact-name">${esc(o.buyer.name)}</div>
              <div class="df-contact-meta"><a class="df-contact-link" href="mailto:${esc(o.buyer.email)}">${esc(o.buyer.email)}</a></div>
              <div class="df-contact-meta"><a class="df-contact-link" href="tel:${esc(o.buyer.phone)}">📞 ${esc(o.buyer.phone)}</a> · 📍 ${esc(o.buyer.locality)}</div>
            </td>
            <td>
              <div class="df-contact-name">${esc(o.farmer.name)}</div>
              <div class="df-contact-meta"><a class="df-contact-link" href="tel:${esc(o.farmer.phone)}">📞 ${esc(o.farmer.phone)}</a></div>
              <div class="df-contact-meta">📍 ${esc(o.farmer.locality)}</div>
            </td>
            <td><strong>₹${esc(o.total_price)}</strong></td>
            <td>${renderStatusBadge(o.status)}</td>
            <td>
              ${quickControl}
              <div class="df-row-links">
                <a href="${esc(o.detail_url)}">Details</a> ·
                <a href="${esc(o.receipt_url)}" target="_blank">Receipt</a>
              </div>
            </td>
          </tr>
        `;
      }).join("");
    };

    const loadOrders = async () => {
      try {
        const res = await fetch("/api/admin/orders");
        if (!res.ok) return;
        const data = await res.json();
        allOrders = data.orders || [];
        renderRows();
      } catch (_) {}
    };

    tbody.addEventListener("click", async (e) => {
      const btn = e.target.closest(".df-apply-status");
      if (!btn) return;
      const orderId = btn.dataset.orderId;
      const sel = tbody.querySelector(`.df-mini-select[data-order-id="${orderId}"]`);
      const nextStatus = sel?.value;
      if (!nextStatus) return;
      if (nextStatus === "Cancelled" && !confirm(`Cancel Order #${orderId} and restore stock?`)) return;

      btn.disabled = true;
      btn.textContent = "...";
      try {
        const res = await fetch(`/api/admin/orders/${orderId}/status`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ status: nextStatus }),
        });
        const result = await res.json();
        if (result.ok) {
          await loadOrders();
          if (onStatusUpdated) onStatusUpdated();
        } else {
          alert(result.error || "Update failed.");
          btn.disabled = false;
          btn.textContent = "Apply";
        }
      } catch (_) {
        btn.disabled = false;
        btn.textContent = "Apply";
      }
    });

    searchInput.addEventListener("input", renderRows);
    pills.forEach((p) => {
      p.addEventListener("click", () => {
        pills.forEach((x) => x.classList.remove("active"));
        p.classList.add("active");
        activeStatus = p.dataset.status;
        renderRows();
      });
    });

    loadOrders();
    return loadOrders;
  };

  const statGrid = document.querySelector(".stat-grid");
  if (path === "/dashboard" && statGrid && isAdmin) {
    const container = statGrid.parentElement;
    const heading = container.querySelector("h1, h2");

    const topBar = document.createElement("div");
    topBar.className = "df-toolbar";
    topBar.innerHTML = `
      <span class="df-live-pill"><span class="df-dot"></span>Live Sync · <span id="df-sync-time">Just now</span></span>
      <div class="df-toolbar-actions">
        <button type="button" class="df-btn-outline" id="df-refresh-btn">Refresh Live</button>
        <a href="/export/orders.csv" class="df-btn-outline">Export Orders CSV</a>
        <a href="/export/users.csv" class="df-btn-outline">Export Users CSV</a>
      </div>
    `;
    if (heading) heading.insertAdjacentElement("afterend", topBar);

    const rateCard = document.createElement("div");
    rateCard.className = "stat-card";
    rateCard.innerHTML = `<div class="stat-number" id="df-fulfill-rate">0.0%</div><div class="stat-label">Fulfillment Rate</div>`;
    statGrid.appendChild(rateCard);

    const usersCard = document.createElement("div");
    usersCard.className = "stat-card";
    usersCard.innerHTML = `<div class="stat-number" id="df-total-users">0</div><div class="stat-label">Registered Users</div>`;
    statGrid.appendChild(usersCard);

    const addBarsToTable = (table) => {
      const rows = Array.from(table.querySelectorAll("tr")).filter((r) => !r.querySelector("th"));
      const maxVal = Math.max(1, ...rows.map((r) => parseNum(r.cells[1]?.textContent)));
      rows.forEach((r) => {
        const cell = r.cells[1];
        if (!cell) return;
        const val = parseNum(cell.textContent);
        const pct = Math.round((val / maxVal) * 100);
        cell.innerHTML = `
          <div class="df-bar-cell">
            <span class="df-bar-num">${val}</span>
            <div class="df-bar-track"><div class="df-bar-fill" style="width:${pct}%"></div></div>
          </div>
        `;
      });
    };

    const existingTables = Array.from(container.querySelectorAll(".data-table"));
    existingTables.forEach(addBarsToTable);

    const tabBar = document.createElement("div");
    tabBar.className = "df-tabs";
    tabBar.innerHTML = `
      <button type="button" class="df-tab active" data-tab="analytics">Analytics &amp; Localities</button>
      <button type="button" class="df-tab" data-tab="orders">Orders &amp; Customer Contacts</button>
      <button type="button" class="df-tab" data-tab="users">Users Directory</button>
      <button type="button" class="df-tab" data-tab="logs">Audit &amp; Security Logs</button>
    `;

    const analyticsPane = document.createElement("div");
    analyticsPane.className = "df-tab-pane active";
    analyticsPane.dataset.pane = "analytics";

    const siblingsAfterGrid = [];
    let cur = statGrid.nextElementSibling;
    while (cur) {
      siblingsAfterGrid.push(cur);
      cur = cur.nextElementSibling;
    }
    siblingsAfterGrid.forEach((node) => analyticsPane.appendChild(node));

    const localitiesBox = document.createElement("div");
    localitiesBox.className = "df-section-box";
    localitiesBox.innerHTML = `
      <h3>Top Active Localities</h3>
      <div id="df-top-localities" class="card df-localities-card"><p class="muted">Loading locality breakdown...</p></div>
    `;
    analyticsPane.appendChild(localitiesBox);

    const ordersPane = document.createElement("div");
    ordersPane.className = "df-tab-pane";
    ordersPane.dataset.pane = "orders";

    const usersPane = document.createElement("div");
    usersPane.className = "df-tab-pane";
    usersPane.dataset.pane = "users";
    usersPane.innerHTML = `
      <div class="df-toolbar">
        <input type="search" id="df-user-search" class="df-search-input" placeholder="Search name, email, phone or locality...">
        <div class="df-pill-group">
          <button type="button" class="df-filter-pill active" data-role="all">All Roles</button>
          <button type="button" class="df-filter-pill" data-role="farmer">Farmers</button>
          <button type="button" class="df-filter-pill" data-role="buyer">Buyers</button>
          <button type="button" class="df-filter-pill" data-role="admin">Admins</button>
        </div>
      </div>
      <div class="df-table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>NAME</th>
              <th>ROLE</th>
              <th>EMAIL</th>
              <th>PHONE</th>
              <th>LOCALITY</th>
              <th>ACTIVITY</th>
              <th>JOINED</th>
            </tr>
          </thead>
          <tbody id="df-users-tbody"><tr><td colspan="7" class="muted">Loading users...</td></tr></tbody>
        </table>
      </div>
    `;

    const logsPane = document.createElement("div");
    logsPane.className = "df-tab-pane";
    logsPane.dataset.pane = "logs";
    logsPane.innerHTML = `
      <div class="df-toolbar">
        <span class="muted">Latest 30 security &amp; transaction events from <strong>directfarm_audit.log</strong></span>
        <button type="button" class="df-btn-outline" id="df-refresh-logs">Reload Logs</button>
      </div>
      <div class="card df-log-list" id="df-log-list"><p class="muted">Loading audit logs...</p></div>
    `;

    statGrid.insertAdjacentElement("afterend", tabBar);
    tabBar.insertAdjacentElement("afterend", analyticsPane);
    analyticsPane.insertAdjacentElement("afterend", ordersPane);
    ordersPane.insertAdjacentElement("afterend", usersPane);
    usersPane.insertAdjacentElement("afterend", logsPane);

    let allUsers = [];
    let activeRole = "all";

    const renderUsers = () => {
      const tbody = document.getElementById("df-users-tbody");
      const q = (document.getElementById("df-user-search")?.value || "").trim().toLowerCase();
      const filtered = allUsers.filter((u) => {
        if (activeRole !== "all" && u.role !== activeRole) return false;
        if (!q) return true;
        return [u.name, u.email, u.phone, u.locality, u.role].join(" ").toLowerCase().includes(q);
      });
      if (!filtered.length) {
        tbody.innerHTML = `<tr><td colspan="7" class="muted">No matching users found.</td></tr>`;
        return;
      }
      tbody.innerHTML = filtered.map((u) => {
        const activity = u.role === "farmer"
          ? `${u.listings_count} listings`
          : u.role === "buyer"
          ? `${u.orders_count} orders`
          : "System Oversight";
        return `
          <tr class="df-fade-in">
            <td><strong>${esc(u.name)}</strong></td>
            <td><span class="df-role df-role-${esc(u.role)}">${esc(u.role)}</span></td>
            <td><a class="df-contact-link" href="mailto:${esc(u.email)}">${esc(u.email)}</a></td>
            <td><a class="df-contact-link" href="tel:${esc(u.phone)}">${esc(u.phone)}</a></td>
            <td>📍 ${esc(u.locality)}</td>
            <td>${esc(activity)}</td>
            <td>${esc(u.created_at)}</td>
          </tr>
        `;
      }).join("");
    };

    const loadUsers = async () => {
      try {
        const res = await fetch("/api/admin/users");
        if (!res.ok) return;
        const data = await res.json();
        allUsers = data.users || [];
        const userCountEl = document.getElementById("df-total-users");
        if (userCountEl) userCountEl.textContent = data.count;
        renderUsers();
      } catch (_) {}
    };

    const loadLogs = async () => {
      try {
        const res = await fetch("/api/admin/activity");
        if (!res.ok) return;
        const data = await res.json();
        const box = document.getElementById("df-log-list");
        if (!data.logs.length) {
          box.innerHTML = `<p class="muted">No audit events recorded yet.</p>`;
          return;
        }
        box.innerHTML = data.logs.map((line) => {
          const isWarn = line.includes("FAILED") || line.includes("DENIED") || line.includes("RATE_LIMITED");
          return `<div class="df-log-item ${isWarn ? "df-log-warn" : ""}">${esc(line)}</div>`;
        }).join("");
      } catch (_) {}
    };

    const syncAdmin = async (animate = false) => {
      try {
        const res = await fetch("/api/analytics/summary");
        if (!res.ok) return;
        const data = await res.json();
        const nums = statGrid.querySelectorAll(".stat-number");
        if (nums.length >= 5) {
          if (animate) {
            animateValue(nums[0], data.total_listings);
            animateValue(nums[1], data.total_orders);
            animateValue(nums[2], parseFloat(data.confirmed_revenue), "₹", "", 2);
            animateValue(nums[3], data.status_breakdown.Pending);
            animateValue(nums[4], data.fulfillment_rate_pct, "", "%", 1);
          } else {
            nums[0].textContent = data.total_listings;
            nums[1].textContent = data.total_orders;
            nums[2].textContent = `₹${data.confirmed_revenue}`;
            nums[3].textContent = data.status_breakdown.Pending;
            nums[4].textContent = `${data.fulfillment_rate_pct}%`;
          }
        }
        if (existingTables[1]) {
          const rows = Array.from(existingTables[1].querySelectorAll("tr")).filter((r) => !r.querySelector("th"));
          const maxS = Math.max(1, ...Object.values(data.status_breakdown));
          rows.forEach((r) => {
            const key = r.cells[0]?.textContent.trim();
            if (key in data.status_breakdown && r.cells[1]) {
              const val = data.status_breakdown[key];
              const pct = Math.round((val / maxS) * 100);
              r.cells[1].innerHTML = `
                <div class="df-bar-cell">
                  <span class="df-bar-num">${val}</span>
                  <div class="df-bar-track"><div class="df-bar-fill" style="width:${pct}%"></div></div>
                </div>
              `;
            }
          });
        }
        const locBox = document.getElementById("df-top-localities");
        if (locBox) {
          if (!data.top_localities?.length) {
            locBox.innerHTML = `<p class="muted">No locality order data yet.</p>`;
          } else {
            const maxL = Math.max(1, ...data.top_localities.map((x) => x.orders));
            locBox.innerHTML = data.top_localities.map((x) => `
              <div class="df-loc-row">
                <span class="df-loc-name">📍 ${esc(x.locality)}</span>
                <div class="df-bar-cell">
                  <span class="df-bar-num">${x.orders}</span>
                  <div class="df-bar-track"><div class="df-bar-fill" style="width:${Math.round((x.orders / maxL) * 100)}%"></div></div>
                </div>
              </div>
            `).join("");
          }
        }
        const timeEl = document.getElementById("df-sync-time");
        if (timeEl) timeEl.textContent = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
      } catch (_) {}
    };

    const reloadOrdersConsole = buildAdminOrdersConsole(ordersPane, () => {
      syncAdmin(false);
      loadLogs();
    });

    tabBar.querySelectorAll(".df-tab").forEach((tab) => {
      tab.addEventListener("click", () => {
        tabBar.querySelectorAll(".df-tab").forEach((t) => t.classList.remove("active"));
        tab.classList.add("active");
        const target = tab.dataset.tab;
        container.querySelectorAll(".df-tab-pane").forEach((pane) => {
          pane.classList.toggle("active", pane.dataset.pane === target);
        });
        if (target === "orders") reloadOrdersConsole();
        if (target === "users") loadUsers();
        if (target === "logs") loadLogs();
      });
    });

    document.getElementById("df-user-search")?.addEventListener("input", renderUsers);
    usersPane.querySelectorAll(".df-filter-pill").forEach((p) => {
      p.addEventListener("click", () => {
        usersPane.querySelectorAll(".df-filter-pill").forEach((x) => x.classList.remove("active"));
        p.classList.add("active");
        activeRole = p.dataset.role;
        renderUsers();
      });
    });

    document.getElementById("df-refresh-logs")?.addEventListener("click", loadLogs);
    document.getElementById("df-refresh-btn")?.addEventListener("click", () => {
      syncAdmin(false);
      reloadOrdersConsole();
      loadUsers();
      loadLogs();
    });

    syncAdmin(true);
    loadUsers();
    loadLogs();
    setInterval(() => syncAdmin(false), 15000);
  }

  if (path === "/orders" && isAdmin) {
    const oldTable = document.querySelector(".data-table");
    if (oldTable) {
      const mount = document.createElement("div");
      oldTable.parentNode.insertBefore(mount, oldTable);
      oldTable.remove();
      buildAdminOrdersConsole(mount);
    }
  }

  const farmerTable = document.querySelector(".data-table");
  if (path === "/dashboard" && !statGrid && farmerTable && document.title.toLowerCase().includes("farmer")) {
    const tbody = farmerTable.querySelector("tbody") || farmerTable;
    const rows = Array.from(farmerTable.querySelectorAll("tr")).filter((r) => !r.querySelector("th"));

    let activeCount = 0;
    let totalStockVal = 0;
    let lowStockCount = 0;

    rows.forEach((row) => {
      const price = parseNum(row.cells[2]?.textContent);
      const qty = parseNum(row.cells[3]?.textContent);
      const statusText = (row.cells[5]?.textContent || "").trim().toLowerCase();
      if (statusText === "active") activeCount++;
      totalStockVal += price * qty;
      if (qty > 0 && qty <= 10 && row.cells[3]) {
        lowStockCount++;
        const tag = document.createElement("span");
        tag.className = "df-low-badge";
        tag.textContent = "Low";
        row.cells[3].appendChild(tag);
      }
    });

    const summary = document.createElement("div");
    summary.className = "stat-grid df-fade-in";
    summary.innerHTML = `
      <div class="stat-card"><div class="stat-number">${activeCount}</div><div class="stat-label">Active Listings</div></div>
      <div class="stat-card"><div class="stat-number">₹${totalStockVal.toFixed(2)}</div><div class="stat-label">Inventory Value</div></div>
      <div class="stat-card"><div class="stat-number">${lowStockCount}</div><div class="stat-label">Low Stock Alerts (≤10)</div></div>
    `;

    const controls = document.createElement("div");
    controls.className = "df-toolbar";
    controls.innerHTML = `
      <input type="search" id="df-farmer-search" class="df-search-input" placeholder="Search crop, category or locality...">
      <div class="df-toolbar-actions">
        <select id="df-farmer-sort" class="df-select-sm">
          <option value="default">Sort: Default</option>
          <option value="price_asc">Price: Low to High</option>
          <option value="price_desc">Price: High to Low</option>
          <option value="qty_asc">Stock: Low to High</option>
          <option value="qty_desc">Stock: High to Low</option>
        </select>
        <a href="/export/orders.csv" class="df-btn-outline">Export Orders CSV</a>
      </div>
    `;

    farmerTable.parentNode.insertBefore(summary, farmerTable);
    farmerTable.parentNode.insertBefore(controls, farmerTable);

    const searchBox = document.getElementById("df-farmer-search");
    const sortBox = document.getElementById("df-farmer-sort");

    const applyFarmerFilter = () => {
      const q = (searchBox.value || "").trim().toLowerCase();
      const sortMode = sortBox.value;
      const sorted = [...rows];
      if (sortMode === "price_asc") sorted.sort((a, b) => parseNum(a.cells[2]?.textContent) - parseNum(b.cells[2]?.textContent));
      if (sortMode === "price_desc") sorted.sort((a, b) => parseNum(b.cells[2]?.textContent) - parseNum(a.cells[2]?.textContent));
      if (sortMode === "qty_asc") sorted.sort((a, b) => parseNum(a.cells[3]?.textContent) - parseNum(b.cells[3]?.textContent));
      if (sortMode === "qty_desc") sorted.sort((a, b) => parseNum(b.cells[3]?.textContent) - parseNum(a.cells[3]?.textContent));

      sorted.forEach((r) => {
        r.style.display = !q || r.textContent.toLowerCase().includes(q) ? "" : "none";
        tbody.appendChild(r);
      });
    };

    searchBox.addEventListener("input", applyFarmerFilter);
    sortBox.addEventListener("change", applyFarmerFilter);
  }

  const listingGrid = document.querySelector(".listing-grid");
  if (path === "/dashboard" && listingGrid) {
    const cards = Array.from(listingGrid.querySelectorAll(".listing-card"));
    const controls = document.createElement("div");
    controls.className = "df-toolbar";
    controls.innerHTML = `
      <input type="search" id="df-buyer-search" class="df-search-input" placeholder="Quick search fresh crops or locality...">
      <select id="df-buyer-sort" class="df-select-sm">
        <option value="default">Sort: Nearby First</option>
        <option value="price_asc">Price: Low to High</option>
        <option value="price_desc">Price: High to Low</option>
      </select>
    `;
    listingGrid.parentNode.insertBefore(controls, listingGrid);

    const searchBox = document.getElementById("df-buyer-search");
    const sortBox = document.getElementById("df-buyer-sort");

    const applyBuyerFilter = () => {
      const q = (searchBox.value || "").trim().toLowerCase();
      const mode = sortBox.value;
      const getPrice = (card) => {
        const m = card.textContent.match(/₹\s*([\d.]+)/);
        return m ? parseFloat(m[1]) : 0;
      };
      const sorted = [...cards];
      if (mode === "price_asc") sorted.sort((a, b) => getPrice(a) - getPrice(b));
      if (mode === "price_desc") sorted.sort((a, b) => getPrice(b) - getPrice(a));

      listingGrid.innerHTML = "";
      sorted.forEach((c) => {
        c.style.display = !q || c.textContent.toLowerCase().includes(q) ? "" : "none";
        listingGrid.appendChild(c);
      });
    };

    searchBox.addEventListener("input", applyBuyerFilter);
    sortBox.addEventListener("change", applyBuyerFilter);
  }

  const locInput = document.querySelector('form input[name="locality"]');
  const catSelect = document.querySelector('form select[name="category"]');
  if (path === "/listings" && locInput && catSelect && listingGrid) {
    const filterForm = locInput.closest("form");
    const sortSelect = document.createElement("select");
    sortSelect.className = "df-select-sm";
    sortSelect.innerHTML = `
      <option value="newest">Sort: Nearby / Newest</option>
      <option value="price_asc">Price: Low to High</option>
      <option value="price_desc">Price: High to Low</option>
    `;
    filterForm?.appendChild(sortSelect);

    let timer = null;
    const runLiveFilter = async () => {
      const params = new URLSearchParams();
      if (catSelect.value) params.set("category", catSelect.value);
      if (locInput.value.trim()) params.set("locality", locInput.value.trim());
      if (sortSelect.value) params.set("sort", sortSelect.value);

      listingGrid.classList.add("df-loading");
      try {
        const res = await fetch(`/api/listings?${params.toString()}`);
        if (!res.ok) return;
        const data = await res.json();
        if (!data.listings.length) {
          listingGrid.innerHTML = `<p class="muted" style="grid-column:1/-1;">No listings match your filters.</p>`;
        } else {
          listingGrid.innerHTML = data.listings
            .map(
              (item) => `
              <div class="listing-card df-fade-in">
                <div>
                  <h4>${esc(item.crop_name)} <span class="muted">(${esc(item.category)})</span></h4>
                  <p>₹${esc(item.price_per_unit)} / ${esc(item.unit)} · ${esc(item.quantity_available)} ${esc(item.unit)} available</p>
                  <p class="muted small">📍 ${esc(item.locality)} · by ${esc(item.farmer_name)}</p>
                </div>
                <a class="btn" href="${esc(item.detail_url)}">View / Order</a>
              </div>`
            )
            .join("");
        }
      } catch (_) {
      } finally {
        listingGrid.classList.remove("df-loading");
      }
    };

    locInput.addEventListener("input", () => {
      clearTimeout(timer);
      timer = setTimeout(runLiveFilter, 220);
    });
    catSelect.addEventListener("change", runLiveFilter);
    sortSelect.addEventListener("change", runLiveFilter);
  }

  const qtyInput = document.querySelector('input[name="quantity"]');
  if (qtyInput) {
    const pageText = document.body.innerText;
    const priceMatch = pageText.match(/Price:\s*₹\s*([\d.]+)/i);
    const availMatch = pageText.match(/Available:\s*([\d.]+)/i);
    const unitPrice = priceMatch ? parseFloat(priceMatch[1]) : null;
    const maxAvail = availMatch ? parseFloat(availMatch[1]) : null;

    if (unitPrice !== null) {
      const hint = document.createElement("p");
      hint.className = "df-live-hint";
      qtyInput.insertAdjacentElement("afterend", hint);
      const submitBtn = qtyInput.closest("form")?.querySelector('button[type="submit"]');

      qtyInput.addEventListener("input", () => {
        const val = parseFloat(qtyInput.value);
        if (!qtyInput.value.trim()) {
          hint.textContent = "";
          if (submitBtn) submitBtn.disabled = false;
          return;
        }
        if (isNaN(val) || val <= 0) {
          hint.className = "df-live-hint df-error";
          hint.textContent = "Enter a valid quantity greater than 0.";
          if (submitBtn) submitBtn.disabled = true;
          return;
        }
        if (maxAvail !== null && val > maxAvail) {
          hint.className = "df-live-hint df-error";
          hint.textContent = `Exceeds available stock (${maxAvail.toFixed(2)} left).`;
          if (submitBtn) submitBtn.disabled = true;
          return;
        }
        const total = (val * unitPrice).toFixed(2);
        const rem = maxAvail !== null ? ` · Remaining after order: ${(maxAvail - val).toFixed(2)}` : "";
        hint.className = "df-live-hint";
        hint.textContent = `Estimated Total: ₹${total}${rem}`;
        if (submitBtn) submitBtn.disabled = false;
      });
    }
  }

  if (/^\/orders\/\d+$/.test(path)) {
    const firstCard = document.querySelector(".card");
    if (firstCard) {
      const receiptLink = document.createElement("a");
      receiptLink.href = `${path}/receipt`;
      receiptLink.target = "_blank";
      receiptLink.className = "df-btn-outline";
      receiptLink.style.marginTop = "12px";
      receiptLink.textContent = "Print / Save Receipt";
      firstCard.appendChild(receiptLink);
    }
  }

  const priceInput = document.querySelector('input[name="price_per_unit"]');
  const listingCat = document.querySelector('select[name="category"]');
  const cropInput = document.querySelector('input[name="crop_name"]');
  if (priceInput && listingCat && path !== "/listings") {
    const guide = document.createElement("small");
    guide.className = "df-price-guide";
    priceInput.insertAdjacentElement("afterend", guide);

    const fetchGuide = async () => {
      const params = new URLSearchParams();
      if (listingCat.value) params.set("category", listingCat.value);
      if (cropInput?.value.trim()) params.set("crop_name", cropInput.value.trim());
      try {
        const res = await fetch(`/api/price-guide?${params.toString()}`);
        const data = await res.json();
        guide.textContent = data.count > 0
          ? `Local market benchmark (${data.count} active): Avg ₹${data.avg_price} (₹${data.min_price} – ₹${data.max_price})`
          : "";
      } catch (_) {}
    };

    priceInput.addEventListener("focus", fetchGuide);
    listingCat.addEventListener("change", fetchGuide);
  }

  if (path === "/register") {
    const emailField = document.querySelector('input[name="email"]');
    const phoneField = document.querySelector('input[name="phone"]');
    emailField?.addEventListener("input", () => {
      emailField.setCustomValidity(
        emailField.value !== emailField.value.toLowerCase() ? "Use lowercase letters only." : ""
      );
    });
    phoneField?.addEventListener("input", () => {
      phoneField.value = phoneField.value.replace(/\D/g, "").slice(0, 10);
      phoneField.setCustomValidity(phoneField.value.length === 10 ? "" : "Phone number must be 10 digits.");
    });
  }

  document.querySelectorAll("form").forEach((form) => {
    form.addEventListener("submit", (e) => {
      const statusSel = form.querySelector('select[name="status"]');
      if (statusSel && statusSel.value === "Cancelled") {
        if (!confirm("Cancel this order and restore the reserved stock?")) {
          e.preventDefault();
          return;
        }
      }
      if (form.action.includes("/toggle")) {
        const btnText = (form.querySelector("button")?.innerText || "").toLowerCase();
        if (btnText.includes("deactivate") && !confirm("Deactivate this listing so buyers cannot order it?")) {
          e.preventDefault();
          return;
        }
      }
      if ((form.method || "get").toLowerCase() === "post") {
        const btn = form.querySelector('button[type="submit"]');
        if (btn && !btn.disabled) {
          btn.disabled = true;
          btn.textContent = "Processing...";
        }
      }
    });
  });
});