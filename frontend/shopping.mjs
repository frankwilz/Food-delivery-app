import {
  ORDER_STATUSES, canCancel, canManageOrders, canReorder, nextManagerStatus, orderCalls, reorderSummary, statusLabel,
} from './orders.mjs';
import { ROLES } from './roles.mjs';
import { createReviews } from './reviews.mjs';
import {
  canAssignDriver, canCancelDelivery, canCreateDelivery, deliveriesByOrder, deliveryCalls, deliveryProgress,
  deliveryStatusLabel, driverActionLabel, isDriver, nextDriverStatus,
} from './deliveries.mjs';

// Order statuses from which an order can have a delivery (7.5): only these load delivery data
const DELIVERY_STAGE = Object.freeze(['ready', 'out_for_delivery', 'delivered']);

// Every amount displayed here comes from the API, including cart and order totals.
export function createShopping({ app, el, request, money, getUser, navigate, toast }) {
  const reviews = createReviews({ el, request, getUser });
  const button = (text, action, className = 'btn') => {
    const node = el('button', { type: 'button', class: className }, text);
    node.addEventListener('click', action);
    return node;
  };
  const message = () => el('p', { class: 'form-msg', role: 'status' });
  const report = (node, error) => { node.className = 'form-msg error'; node.textContent = error.message; };
  const json = (method, body) => ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const active = () => {
    const hash = location.hash;
    const id = getUser()?.id;
    return () => location.hash === hash && getUser()?.id === id;
  };

  function start(title) {
    app.textContent = '';
    app.append(el('a', { href: '#/', class: 'back' }, '← Restaurants'), el('h1', {}, title));
    if (!getUser()) {
      app.append(el('p', { class: 'state' }, 'Sign in to see your cart and orders. ', el('a', { href: '#/signin', class: 'text-link' }, 'Sign in')));
      return false;
    }
    return true;
  }

  function quantity(value, label) {
    return el('input', { type: 'number', class: 'field quantity', min: 1, max: 99, step: 1, required: true, value, 'aria-label': label });
  }

  function menuActions(item, restaurantOpen) {
    const holder = el('div', { class: 'menu-actions' });
    if (!item.is_active || !item.is_available || !restaurantOpen) {
      holder.append(el('span', { class: 'unavailable' }, restaurantOpen ? 'Currently unavailable' : 'Restaurant closed'));
      return holder;
    }
    if (!getUser()) {
      holder.append(el('a', { href: '#/signin', class: 'text-link' }, 'Sign in to order'));
      return holder;
    }
    const input = quantity(1, `Quantity of ${item.name}`);
    const submit = el('button', { class: 'btn', type: 'submit' }, 'Add to cart');
    const status = message();
    const form = el('form', { class: 'add-item-form' }, input, submit);
    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      if (!form.reportValidity()) return;
      const current = active();
      submit.disabled = true;
      status.textContent = 'Adding…';
      try {
        await request('/cart/items', json('POST', { menu_item_id: item.id, quantity: Number(input.value) }));
        if (current()) { status.className = 'form-msg'; status.textContent = 'Added to cart.'; toast('Added ' + item.name); }
      } catch (error) { if (current()) report(status, error); }
      finally { submit.disabled = false; }
    });
    holder.append(form, status);
    return holder;
  }

  function totals(record) {
    return el('dl', { class: 'totals' },
      el('dt', {}, 'Subtotal'), el('dd', {}, money(record.subtotal)),
      el('dt', {}, 'Total'), el('dd', { class: 'grand-total' }, money(record.total)));
  }

  async function showCart() {
    if (!start('Your cart')) return;
    const current = active();
    const holder = el('section', { class: 'shopping-panel', 'aria-label': 'Shopping cart' });
    const status = message();
    holder.append(el('p', {}, 'Loading your cart…'));
    app.append(holder, status);
    let busy = false;
    async function change(action) {
      if (busy) return;
      busy = true;
      holder.setAttribute('aria-busy', 'true');
      holder.querySelectorAll('button, input').forEach(node => { node.disabled = true; });
      status.className = 'form-msg'; status.textContent = 'Updating…';
      try {
        const cart = await action();
        if (current()) { render(cart); status.textContent = ''; }
      } catch (error) { if (current()) report(status, error); }
      finally {
        busy = false;
        holder.setAttribute('aria-busy', 'false');
        holder.querySelectorAll('button, input').forEach(node => { node.disabled = false; });
      }
    }
    function render(cart) {
      holder.textContent = '';
      if (!cart.items.length) {
        holder.append(el('p', { class: 'state' }, 'Your cart is empty. ', el('a', { href: '#/', class: 'text-link' }, 'Browse restaurants')));
        return;
      }
      holder.append(el('p', { class: 'muted' }, 'Prices are checked again when you place your order.'));
      for (const line of cart.items) {
        const input = quantity(line.quantity, `Quantity of ${line.name}`);
        const update = el('button', { class: 'btn ghost', type: 'submit' }, 'Update');
        const form = el('form', { class: 'quantity-form' }, input, update);
        form.addEventListener('submit', event => {
          event.preventDefault();
          if (!form.reportValidity()) return;
          const value = Number(input.value);
          change(() => request(`/cart/items/${line.menu_item_id}`, json('PATCH', { quantity: value })));
        });
        holder.append(el('article', { class: 'cart-line' },
          el('div', {}, el('h2', {}, line.name), el('p', {}, money(line.unit_price) + ' each'),
            line.is_orderable ? '' : el('p', { class: 'unavailable' }, 'Currently unavailable. Remove this item before checkout.')),
          form,
          el('strong', {}, money(line.line_total)),
          button('Remove ' + line.name, () => change(() => request(`/cart/items/${line.menu_item_id}`, { method: 'DELETE' })), 'btn ghost')));
      }
      holder.append(totals(cart), button('Clear cart', () => change(() => request('/cart', { method: 'DELETE' })), 'btn ghost'));
      const checkout = button('Place order', async () => {
        if (busy) return;
        busy = true;
        holder.querySelectorAll('button, input').forEach(node => { node.disabled = true; });
        status.className = 'form-msg'; status.textContent = 'Placing your order…';
        try {
          const order = await request('/checkout', { method: 'POST' });
          if (current()) { toast('Order placed'); navigate('#/orders/' + order.id); }
        } catch (error) {
          if (current()) report(status, error);
        } finally {
          busy = false;
          holder.querySelectorAll('button, input').forEach(node => { node.disabled = false; });
        }
      });
      holder.append(el('p', { class: 'muted' }, 'Delivering to: ' + getUser().delivery_address),
        el('a', { href: '#/account', class: 'text-link' }, 'Update delivery address'), checkout);
    }
    try { const cart = await request('/cart'); if (current()) render(cart); }
    catch (error) { if (current()) { holder.textContent = ''; report(status, error); } }
  }

  const statusPill = status => el('span', { class: 'status-pill status-' + status }, statusLabel(status));
  const deliveryPill = status => el('span', { class: 'delivery-pill delivery-' + status }, deliveryStatusLabel(status));
  const call = ([path, options]) => request(path, options);

  // The customer's view of their order's delivery (7.5): the steps so far, from GET /orders/{id}/delivery
  function deliverySection(order) {
    const current = active();
    const section = el('section', { class: 'delivery-panel', 'aria-label': 'Delivery' },
      el('h3', {}, 'Delivery'), el('p', { class: 'muted' }, 'Loading delivery…'));
    call(deliveryCalls.forOrder(order.id)).then(delivery => {
      if (!current()) return;
      section.textContent = '';
      section.append(el('h3', {}, 'Delivery'),
        el('ol', { class: 'delivery-steps' }, deliveryProgress(delivery).map(step =>
          el('li', { class: 'step-' + step.state, 'aria-current': step.state === 'current' ? 'step' : undefined }, step.label))),
        el('p', { class: 'muted' }, 'Last update: ' + new Date(delivery.updated_at).toLocaleString()));
    }).catch(error => {
      if (!current()) return;
      section.textContent = '';
      section.append(el('h3', {}, 'Delivery'), el('p', { class: 'muted' }, error.status === 404
        ? 'Your order is ready. A delivery will be arranged shortly.'
        : 'Could not load the delivery (' + error.message + ').'));
    });
    return section;
  }

  function orderLines(order) {
    return el('div', { class: 'order-lines' }, order.items.map(line =>
      el('div', { class: 'order-line' },
        el('span', {}, `${line.quantity} × ${line.name} (${money(line.unit_price)} each)`),
        el('strong', {}, money(line.line_total)))));
  }

  async function showOrders() {
    if (!start('My orders')) return;
    const current = active();
    const holder = el('section', { class: 'order-list' }, el('p', {}, 'Loading orders…'));
    app.append(holder);
    try {
      const orders = await request('/orders');
      if (!current()) return;
      holder.textContent = '';
      if (!orders.length) holder.append(el('p', { class: 'state' }, 'You have no orders yet.'));
      for (const order of orders) holder.append(el('a', { href: '#/orders/' + order.id, class: 'order-card' },
        el('h2', {}, 'Order #' + order.id), el('p', {}, new Date(order.created_at).toLocaleString()),
        el('p', {}, statusPill(order.status)), el('strong', {}, money(order.total))));
    } catch (error) { if (current()) { holder.textContent = ''; holder.append(el('p', { class: 'state error' }, error.message)); } }
  }

  async function showOrder(id) {
    if (!start('Order confirmation')) return;
    const current = active();
    const holder = el('section', { class: 'shopping-panel' }, el('p', {}, 'Loading order…'));
    app.append(holder);
    try {
      const order = await request('/orders/' + id);
      if (!current()) return;
      render(order);
    } catch (error) { if (current()) { holder.textContent = ''; holder.append(el('p', { class: 'state error' }, error.message)); } }

    // `refused` keeps the API's message on screen after a refused cancel
    function render(order, refused) {
      holder.textContent = '';
      const status = message();
      if (refused) report(status, refused);
      holder.append(el('div', { class: 'order-card-head' }, el('h2', {}, 'Order #' + order.id), statusPill(order.status)),
        el('p', {}, 'Placed: ' + new Date(order.created_at).toLocaleString()),
        el('p', {}, 'Delivery address: ' + order.delivery_address), orderLines(order), totals(order));
      if (DELIVERY_STAGE.includes(order.status)) holder.append(deliverySection(order));
      const foodReviews = reviews.orderSection(order, current);
      if (foodReviews) holder.append(foodReviews);
      const actions = el('div', { class: 'order-actions' });
      // Offered only when the API would allow it; the API still checks the order's current status
      if (canCancel(order, getUser()?.role)) {
        const cancel = button('Cancel order', async () => {
          cancel.disabled = true;
          status.className = 'form-msg'; status.textContent = 'Cancelling…';
          try {
            const cancelled = await call(orderCalls.cancel(order.id));
            if (current()) { toast('Order #' + order.id + ' cancelled'); render(cancelled); }
          } catch (error) {
            if (!current()) return;
            // The order may have moved on since this page loaded: show it as it is now, with the reason
            try { const fresh = await call(['/orders/' + encodeURIComponent(order.id)]); if (current()) render(fresh, error); }
            catch { report(status, error); cancel.disabled = false; }
          }
        }, 'btn ghost');
        actions.append(cancel);
      }
      if (canReorder(order, getUser())) {
        const again = button('Order again', async () => {
          again.disabled = true;
          status.className = 'form-msg'; status.textContent = 'Adding the items to your cart…';
          try {
            const result = await call(orderCalls.reorder(order.id));
            if (!current()) return;
            // Everything was added: go straight to the cart, priced at today's prices
            if (!result.skipped.length) { toast(reorderSummary(result)); navigate('#/cart'); return; }
            // Some items can't be ordered now: say which, and let the customer decide
            status.className = 'form-msg';
            status.textContent = reorderSummary(result) + ' ';
            status.append(el('a', { href: '#/cart', class: 'text-link' }, 'Go to cart'));
            again.disabled = false;
          } catch (error) { if (current()) { report(status, error); again.disabled = false; } }
        });
        actions.append(again);
      }
      if (actions.children.length) { actions.append(status); holder.append(actions); }
      else if (refused) holder.append(status);
      holder.append(el('a', { href: '#/orders', class: 'text-link' }, 'View all my orders'));
    }
  }

  // ---------- Order queue (managers) ----------
  async function showOrderQueue(filter = '') {
    app.textContent = '';
    app.append(el('a', { href: '#/', class: 'back' }, '← Restaurants'), el('h1', {}, 'Order queue'));
    const user = getUser();
    if (!canManageOrders(user)) {
      app.append(el('div', { class: 'state' }, 'The order queue is only available to managers. ',
        user ? '' : el('a', { href: '#/signin', class: 'text-link' }, 'Sign in')));
      return;
    }
    const current = active();
    const chips = el('div', { class: 'chips', role: 'group', 'aria-label': 'Filter by status' });
    for (const value of ['', ...ORDER_STATUSES]) {
      const chip = el('button', { class: 'chip', type: 'button', 'aria-pressed': String(value === filter) },
        value ? statusLabel(value) : 'All orders');
      chip.addEventListener('click', () => { if (value !== filter) showOrderQueue(value); });
      chips.append(chip);
    }
    const status = message();
    const holder = el('section', { class: 'order-list', 'aria-label': 'Orders' }, el('p', {}, 'Loading orders…'));
    app.append(el('p', { class: 'muted' }, 'Newest first. Move orders through the kitchen; picked-up and delivered are set by the delivery workflow.'),
      chips, status, holder);

    async function act(order, apiCall, done) {
      holder.querySelectorAll('button').forEach(node => { node.disabled = true; });
      status.className = 'form-msg'; status.textContent = 'Updating order #' + order.id + '…';
      try {
        await call(apiCall);
        if (!current()) return;
        status.textContent = '';
        toast(done);
        await load();
      } catch (error) {
        if (!current()) return;
        report(status, error);
        holder.querySelectorAll('button').forEach(node => { node.disabled = false; });
      }
    }

    // Delivery controls for an order that has left the kitchen (7.5): create the delivery, pick or change
    // the driver, or cancel it. The driver then advances it from their own page.
    function deliveryControls(order, delivery, drivers) {
      if (!DELIVERY_STAGE.includes(order.status)) return '';
      const block = el('div', { class: 'delivery-controls' });
      const driverName = id => drivers.find(driver => driver.id === id)?.name ?? 'Driver #' + id;
      if (delivery) block.append(el('p', {}, 'Delivery #' + delivery.id + ' ', deliveryPill(delivery.status),
        delivery.driver_id ? ' · ' + driverName(delivery.driver_id) : ''));
      const picker = label => el('select', { class: 'field', 'aria-label': label },
        el('option', { value: '' }, 'Choose a driver'),
        drivers.map(driver => el('option', { value: String(driver.id) }, driver.name)));
      if (canCreateDelivery(order, delivery)) {
        const select = picker('Driver for order #' + order.id);
        block.append(select, button('Create delivery', () => act(order, deliveryCalls.create(order.id, select.value || null),
          `Delivery created for order #${order.id}`)));
      } else if (canAssignDriver(delivery)) {
        const select = picker('Driver for delivery #' + delivery.id);
        block.append(select, button(delivery.driver_id ? 'Change driver' : 'Assign driver', () => {
          if (!select.value) { status.className = 'form-msg error'; status.textContent = 'Choose a driver first.'; return; }
          act(order, deliveryCalls.assignDriver(delivery.id, select.value), `Driver assigned to delivery #${delivery.id}`);
        }));
        if (canCancelDelivery(delivery, ROLES.MANAGER)) block.append(button('Cancel delivery',
          () => act(order, deliveryCalls.changeStatus(delivery.id, 'cancelled'), `Delivery #${delivery.id} cancelled`), 'btn ghost'));
      }
      return block;
    }

    function card(order, delivery, drivers) {
      const next = nextManagerStatus(order);
      const actions = el('div', { class: 'order-actions' });
      if (next) actions.append(button('Mark ' + statusLabel(next).toLowerCase(),
        () => act(order, orderCalls.changeStatus(order.id, next), `Order #${order.id} is ${statusLabel(next).toLowerCase()}`)));
      if (canCancel(order, ROLES.MANAGER)) actions.append(button('Cancel order',
        () => act(order, orderCalls.cancel(order.id), `Order #${order.id} cancelled`), 'btn ghost'));
      if (!actions.children.length) actions.append(el('p', { class: 'muted' },
        order.status === 'ready' ? 'Waiting for delivery.' : 'No further kitchen steps.'));
      return el('article', { class: 'order-card' },
        el('div', { class: 'order-card-head' }, el('h2', {}, 'Order #' + order.id), statusPill(order.status)),
        el('p', { class: 'muted' }, `${new Date(order.created_at).toLocaleString()} · Customer #${order.customer_id} · Restaurant #${order.restaurant_id}`),
        el('p', {}, 'Deliver to: ' + order.delivery_address),
        orderLines(order),
        deliveryControls(order, delivery, drivers),
        el('div', { class: 'order-card-foot' }, el('strong', {}, money(order.total)), actions));
    }

    async function load() {
      const orders = await call(orderCalls.listAll(filter));
      if (!current()) return;
      // Deliveries and drivers are only needed once an order has left the kitchen
      let byOrder = new Map();
      let drivers = [];
      if (orders.some(order => DELIVERY_STAGE.includes(order.status))) {
        const [deliveries, driverList] = await Promise.all([call(deliveryCalls.listAll()), call(deliveryCalls.drivers())]);
        if (!current()) return;
        byOrder = deliveriesByOrder(deliveries);
        drivers = driverList;
      }
      holder.textContent = '';
      if (!orders.length) {
        holder.append(el('div', { class: 'state' }, filter ? `No ${statusLabel(filter).toLowerCase()} orders.` : 'No orders have been placed yet.'));
        return;
      }
      holder.append(...orders.map(order => card(order, byOrder.get(order.id), drivers)));
    }

    try { await load(); }
    catch (error) { if (current()) { holder.textContent = ''; holder.append(el('div', { class: 'state error' }, 'Could not load the orders (' + error.message + ').')); } }
  }

  // ---------- My deliveries (drivers, 7.5) ----------
  async function showMyDeliveries() {
    app.textContent = '';
    app.append(el('a', { href: '#/', class: 'back' }, '← Restaurants'), el('h1', {}, 'My deliveries'));
    const user = getUser();
    if (!isDriver(user)) {
      app.append(el('div', { class: 'state' }, 'This page is only available to drivers. ',
        user ? '' : el('a', { href: '#/signin', class: 'text-link' }, 'Sign in')));
      return;
    }
    const current = active();
    const status = message();
    const holder = el('section', { class: 'order-list', 'aria-label': 'Deliveries' }, el('p', {}, 'Loading deliveries…'));
    app.append(el('p', { class: 'muted' }, 'Newest first. Mark a delivery picked up when you collect it, then delivered at the door.'),
      status, holder);

    async function advance(delivery, next) {
      holder.querySelectorAll('button').forEach(node => { node.disabled = true; });
      status.className = 'form-msg'; status.textContent = 'Updating delivery #' + delivery.id + '…';
      try {
        await call(deliveryCalls.changeStatus(delivery.id, next));
        if (!current()) return;
        status.textContent = '';
        toast(`Delivery #${delivery.id}: ${deliveryStatusLabel(next).toLowerCase()}`);
        await load();
      } catch (error) {
        if (!current()) return;
        report(status, error);
        holder.querySelectorAll('button').forEach(node => { node.disabled = false; });
      }
    }

    function card(delivery) {
      const next = nextDriverStatus(delivery);
      const actions = el('div', { class: 'order-actions' });
      if (next) actions.append(button(driverActionLabel(next), () => advance(delivery, next)));
      else actions.append(el('p', { class: 'muted' }, delivery.status === 'delivered' ? 'Done.' : 'Nothing to do.'));
      return el('article', { class: 'order-card' },
        el('div', { class: 'order-card-head' }, el('h2', {}, 'Delivery #' + delivery.id), deliveryPill(delivery.status)),
        el('p', { class: 'muted' }, `Order #${delivery.order_id} · Collect from restaurant #${delivery.restaurant_id}`),
        el('p', {}, 'Deliver to: ' + delivery.delivery_address),
        el('div', { class: 'order-card-foot' },
          el('span', { class: 'muted' }, 'Last update: ' + new Date(delivery.updated_at).toLocaleString()), actions));
    }

    async function load() {
      const deliveries = await call(deliveryCalls.mine());
      if (!current()) return;
      holder.textContent = '';
      if (!deliveries.length) { holder.append(el('div', { class: 'state' }, 'No deliveries are assigned to you yet.')); return; }
      holder.append(...deliveries.map(card));
    }

    try { await load(); }
    catch (error) { if (current()) { holder.textContent = ''; holder.append(el('div', { class: 'state error' }, 'Could not load your deliveries (' + error.message + ').')); } }
  }

  return { menuActions, showCart, showOrders, showOrder, showOrderQueue, showMyDeliveries };
}
