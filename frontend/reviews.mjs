import { ROLES } from './roles.mjs';

const json = body => ({ method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
export const ratingText = summary => summary?.review_count
  ? `${Number(summary.average_rating).toFixed(2)} / 5 (${summary.review_count} verified ${summary.review_count === 1 ? 'review' : 'reviews'})`
  : 'No food reviews yet';

// Callers supply a route guard; responses from a previous page/account cannot replace its view.
export function createReviews({ el, request, getUser }) {
  const button = (label, action) => {
    const node = el('button', { type: 'button', class: 'btn ghost' }, label);
    node.addEventListener('click', action);
    return node;
  };
  const reviewCard = review => el('article', { class: 'food-review' },
    el('strong', {}, `${review.rating} / 5`), el('span', { class: 'verified-purchase' }, 'Verified purchase'),
    el('time', { dateTime: review.created_at }, new Date(review.created_at).toLocaleDateString()),
    review.comment ? el('p', {}, review.comment) : '');

  function orderSection(order, isCurrent) {
    const user = getUser();
    if (user?.role !== ROLES.CUSTOMER || order.customer_id !== user.id || order.status !== 'delivered') return null;
    const current = () => isCurrent() && getUser()?.id === user.id;
    const panel = el('section', { class: 'food-review-panel', 'aria-label': 'Review your food' },
      el('h3', {}, 'How was your food?'), el('p', { class: 'muted' }, 'Rate the items from this delivered order. One review per item in this order.'));
    const content = el('div', {}, 'Loading your reviews…');
    panel.append(content);
    async function load() {
      content.textContent = 'Loading your reviews…';
      try {
        const saved = await request(`/orders/${order.id}/reviews`);
        if (!current()) return;
        content.textContent = '';
        for (const item of order.items) {
          const existing = saved.find(review => review.menu_item_id === item.menu_item_id);
          const row = el('div', { class: 'food-review-entry' }, el('h4', {}, item.name));
          if (existing) row.append(el('p', { class: 'muted' }, 'Your review'), reviewCard(existing));
          else row.append(formFor(item));
          content.append(row);
        }
      } catch (error) {
        if (!current()) return;
        content.textContent = '';
        content.append(el('p', { class: 'form-msg error', role: 'status' }, error.message), button('Retry loading reviews', load));
      }
    }
    function formFor(item) {
      const rating = el('select', { class: 'field', required: true, 'aria-label': `Rating for ${item.name}` },
        el('option', { value: '' }, 'Choose a rating'),
        [5, 4, 3, 2, 1].map(value => el('option', { value }, `${value} / 5`)));
      const comment = el('textarea', { class: 'field', rows: 3, maxLength: 1000,
        'aria-label': `Comment for ${item.name}`, placeholder: 'What did you enjoy? (optional)' });
      const submit = el('button', { class: 'btn', type: 'submit' }, 'Submit review');
      const message = el('p', { class: 'form-msg', role: 'status' });
      const form = el('form', { class: 'food-review-form' },
        el('label', {}, 'Food rating', rating), el('label', {}, 'Comment (optional, up to 1000 characters)', comment),
        el('p', { class: 'muted' }, 'Your rating and comment will be public. Please leave out personal information.'), submit, message);
      let busy = false;
      form.addEventListener('submit', async event => {
        event.preventDefault();
        if (busy || !current() || !form.reportValidity()) return;
        busy = true; submit.disabled = true;
        message.className = 'form-msg'; message.textContent = 'Saving review…';
        try {
          const saved = await request(`/orders/${order.id}/reviews`, json({
            menu_item_id: item.menu_item_id, rating: Number(rating.value), comment: comment.value.trim(),
          }));
          if (!current()) return;
          form.textContent = '';
          form.append(el('p', { role: 'status' }, 'Thanks! Your review is saved.'), reviewCard(saved));
        } catch (error) {
          if (!current()) return;
          message.className = 'form-msg error'; message.textContent = error.message;
          // A prior successful POST may have lost its response. Reconcile before offering another try.
          if (error.status === 409) await load();
        } finally { busy = false; submit.disabled = false; }
      });
      return form;
    }
    void load();
    return panel;
  }

  function menuRatings(restaurantId, items, isCurrent) {
    const nodes = new Map(items.map(item => [item.id, el('section', {
      class: 'menu-food-reviews', 'aria-label': `Food reviews for ${item.name}`,
    }, el('p', { class: 'muted' }, 'Loading food ratings…'))]));
    async function loadRatings() {
      try {
        const ratings = await request(`/restaurants/${restaurantId}/ratings`, { auth: false });
        if (!isCurrent()) return;
        for (const item of items) {
          const holder = nodes.get(item.id);
          const summary = ratings.find(rating => rating.menu_item_id === item.id);
          holder.textContent = '';
          holder.append(el('p', { class: 'food-rating-summary' }, ratingText(summary)));
          if (summary?.review_count) holder.append(reviewList(restaurantId, item.id, isCurrent));
        }
      } catch (error) {
        if (!isCurrent()) return;
        for (const holder of nodes.values()) {
          holder.textContent = '';
          holder.append(el('p', { class: 'muted', role: 'status' }, 'Food ratings unavailable.'), button('Retry ratings', loadRatings));
        }
      }
    }
    void loadRatings();
    return nodes;
  }

  function reviewList(restaurantId, itemId, isCurrent) {
    const list = el('div', { class: 'food-review-list' });
    const message = el('p', { class: 'form-msg', role: 'status' });
    let offset = 0, busy = false;
    const more = button('Read reviews', async () => {
      if (busy || !isCurrent()) return;
      busy = true; more.disabled = true; message.textContent = 'Loading…';
      try {
        const page = await request(`/restaurants/${restaurantId}/menu/${itemId}/reviews?offset=${offset}&limit=20`, { auth: false });
        if (!isCurrent()) return;
        list.append(...page.reviews.map(reviewCard));
        offset += page.reviews.length;
        more.textContent = 'Show more reviews';
        more.hidden = offset >= page.review_count;
        message.textContent = page.review_count ? '' : 'No food reviews yet';
      } catch (error) {
        if (isCurrent()) { message.className = 'form-msg error'; message.textContent = error.message; }
      } finally { busy = false; more.disabled = false; }
    });
    return el('div', {}, list, more, message);
  }
  return { orderSection, menuRatings };
}
