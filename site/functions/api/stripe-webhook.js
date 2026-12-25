// POST /api/stripe-webhook  (Stripe sends checkout.session.completed and charge.refunded here)
// Marks the order paid, queues it for the pet-making worker, emails the customer a confirmation and the owner
// (OWNER_EMAIL, a Pages variable) a "New order" notice.
// A refund (full or partial) is saved on the order (refunded_cents) for the owner's orders page; the pet code
// keeps working (owner's call, Nov 21).
import { json, validId, getOrder, putOrder, verifyStripeSignature, sendEmail, confirmationEmail, newOrderEmail, stripeFee, stripeGet } from '../../lib/orders.js';

export async function onRequestPost({ request, env, waitUntil }) {
  const raw = await request.text();
  if (!(await verifyStripeSignature(raw, request.headers.get('stripe-signature'), env.STRIPE_WEBHOOK_SECRET))) {
    return json({ error: 'bad signature' }, 400);
  }
  const event = JSON.parse(raw);
  if (event.type === 'charge.refunded') return refunded(env, event.data.object);
  if (event.type !== 'checkout.session.completed' && event.type !== 'checkout.session.async_payment_succeeded') {
    return json({ ignored: event.type });
  }
  const s = event.data.object;
  const id = s.metadata?.order_id || s.client_reference_id;
  if (!validId(id)) return json({ error: 'no order id' }, 400);
  // 'no_payment_required' = a 100%-off promo code (team testing): treat it like a paid order
  if (s.payment_status !== 'paid' && s.payment_status !== 'no_payment_required') return json({ waiting: s.payment_status });

  const order = await getOrder(env, id);
  if (!order) return json({ error: 'unknown order' }, 404);
  if (order.status !== 'awaiting_payment') return json({ already: order.status });   // Stripe retries: stay idempotent

  Object.assign(order, {
    status: 'paid', paid_at: new Date().toISOString(), amount_total: s.amount_total, currency: s.currency,
    payment_intent: s.payment_intent, livemode: event.livemode,
    email: s.customer_details?.email || order.email,
  });
  // marked before the order is queued, so the worker never sends a second "New order" email
  if (env.OWNER_EMAIL) order.owner_notified_at = order.paid_at;
  await putOrder(env, order);
  await env.ORDERS.put(`queue/paid/${id}`, order.paid_at);
  const notice = env.OWNER_EMAIL
    ? sendEmail(env, { to: env.OWNER_EMAIL, ...newOrderEmail(order) }).catch((e) => console.error('owner email failed', id, e.message))
    : Promise.resolve();

  const send = sendEmail(env, { to: order.email, ...confirmationEmail(order) })
    .then(async (r) => { if (r?.MessageID) { order.confirmation_email = r.MessageID; await putOrder(env, order); } })
    .catch((e) => console.error('confirmation email failed', id, e.message));
  // Stripe's exact fee, for the owner's orders page (best effort: $0 promo orders have no payment)
  // (after the email step, which also saves the order, so the two writes never overwrite each other)
  const fee = send.then(() => (order.payment_intent ? stripeFee(env, order.payment_intent) : (order.amount_total === 0 ? 0 : null)))
    .then(async (f) => { if (f !== null) { const o = (await getOrder(env, id)) || order; o.stripe_fee_cents = f; await putOrder(env, o); } })
    .catch(() => {});
  const all = Promise.all([notice, fee]);
  waitUntil ? waitUntil(all) : await all;
  return json({ ok: true });
}

// charge.refunded: Stripe sends the charge with its running refund total (amount_refunded, cumulative), so
// repeated / partial refunds just overwrite the total (idempotent).
export async function refunded(env, charge) {
  let id = charge.metadata?.order_id;
  if (!validId(id) && charge.payment_intent) {   // older charges: the order id is on the payment
    const pi = await stripeGet(env, `payment_intents/${encodeURIComponent(charge.payment_intent)}`);
    id = pi?.metadata?.order_id;
  }
  if (!validId(id)) return json({ ignored: 'refund without an order id' });
  const order = await getOrder(env, id);
  if (!order) return json({ error: 'unknown order' }, 404);
  order.refunded_cents = charge.amount_refunded || 0;
  order.refunded_full = !!charge.refunded;
  order.refunded_at = order.refunded_at || new Date().toISOString();
  await putOrder(env, order);
  return json({ ok: true, refunded_cents: order.refunded_cents });
}
