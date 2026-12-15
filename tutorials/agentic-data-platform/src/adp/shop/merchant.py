"""The merchant: UCP checkout, fulfillment and catalog operations, transport-agnostic.

Both bindings (rest.py, mcp_server.py) call these methods and get back an `Outcome`: an HTTP
status for REST and a body that is the UCP payload for either transport. Protocol failures
(bad profile, idempotency conflict) raise `ProtocolError` instead.

Business rules, in the order a checkout meets them:

1. The trust gate. The shop sells only while `mart.shop_catalog` is trusted by the control plane
   (owner, glossary term, passing tests, all the way upstream). Otherwise searches return no
   products and checkouts are refused with a `data_untrusted` error that says why.
2. Items. Every line item must be a product in the catalog. Stock is tracked only for SKUs that
   have an inventory row; a request for more than is on hand is clamped with a
   `quantity_adjusted` warning, and an item with none left is `out_of_stock`.
3. Buyer and fulfillment. An order needs a buyer email and a shipping destination; the shop
   offers shipping options for the destination's country and preselects the cheapest.
4. Payment, at completion: the test token handler only (`success_token` pays, `fail_token` is
   declined). Card numbers are refused outright.

Prices come from the catalog in pence; totals are subtotal + shipping (prices include VAT).
"""

from __future__ import annotations

import copy
import hashlib
import json
import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from . import schemas, ucp
from .catalog import Catalog
from .store import Store
from .trust import TrustGate

CURRENCY = "GBP"
CHECKOUT_TTL = timedelta(hours=6)
EU = {"AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR", "HU", "IE", "IT", "LV",
      "LT", "LU", "MT", "NL", "PL", "PT", "RO", "SK", "SI", "ES", "SE"}
COUNTRY_ALIASES = {"UK": "GB", "UNITED KINGDOM": "GB", "GBR": "GB", "GREAT BRITAIN": "GB"}


@dataclass(frozen=True)
class ShippingOption:
    id: str
    title: str
    description: str
    price: int
    free_from: int | None = None  # items subtotal (pence) at which it costs nothing


# The shop's delivery policy (merchant configuration, not data from the datasets).
SHIPPING: dict[str, tuple[ShippingOption, ...]] = {
    "GB": (ShippingOption("std-gb", "Standard delivery", "2-4 working days", 495, free_from=5000),
           ShippingOption("exp-gb", "Express delivery", "Next working day if ordered by 2pm", 995)),
    "EU": (ShippingOption("std-eu", "European delivery", "4-7 working days", 1250),
           ShippingOption("exp-eu", "European express", "2-3 working days", 2500)),
    "INTL": (ShippingOption("intl", "International delivery", "7-14 working days", 1995),),
}


@dataclass
class ShopConfig:
    base_url: str = "http://127.0.0.1:8182"
    name: str = "ADP Gift Shop (demo)"

    @property
    def rest_endpoint(self) -> str:
        return self.base_url.rstrip("/") + "/ucp"

    @property
    def mcp_endpoint(self) -> str:
        return self.base_url.rstrip("/") + "/ucp/mcp"

    def url(self, path: str) -> str:
        return self.base_url.rstrip("/") + path


@dataclass
class Outcome:
    status: int
    body: dict
    headers: dict = field(default_factory=dict)


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(t: datetime) -> str:
    return t.isoformat(timespec="seconds").replace("+00:00", "Z")


def _hash(payload) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def country_of(dest: dict) -> str:
    c = str(dest.get("address_country") or "").strip().upper()
    return COUNTRY_ALIASES.get(c, c)


def shipping_options(country: str) -> tuple[ShippingOption, ...]:
    if country == "GB":
        return SHIPPING["GB"]
    return SHIPPING["EU"] if country in EU else SHIPPING["INTL"]


class Merchant:
    def __init__(self, config: ShopConfig, catalog: Catalog, store: Store, trust: TrustGate,
                 profiles: ucp.ProfileResolver):
        self.config, self.catalog, self.store, self.trust, self.profiles = config, catalog, store, trust, profiles
        self.profiles.continue_url = self.profiles.continue_url or config.url("/")

    # =========================================================================== common
    def negotiate(self, profile_url: str | None) -> ucp.Negotiated:
        return self.profiles.negotiate(profile_url)

    def _incompatible(self, neg: ucp.Negotiated, capability: str, operation: str) -> Outcome | None:
        if neg.has(capability):
            return None
        body = ucp.error_response([ucp.message(
            "error", "capabilities_incompatible",
            f"The agent profile does not share {capability} at version {ucp.VERSION} with this business",
            severity="unrecoverable")], self.config.url("/"))
        body["ucp"]["capabilities"] = {}
        return Outcome(200, body)

    def _untrusted(self) -> dict | None:
        """An error message when the catalog is not trusted; None when the shop may sell."""
        self.catalog.refresh_if_changed()
        st = self.trust.status()
        if st.trusted and len(self.catalog):
            return None
        why = st.explain() if not st.trusted else "the catalog is empty"
        return ucp.message("error", "data_untrusted",
                           f"This shop is not taking orders: its catalog failed the data platform's trust "
                           f"check ({why}). Try again after the catalog's data checks pass.",
                           severity="unrecoverable")

    def _idempotent(self, key: str | None, scope: str, payload, run) -> Outcome:
        """Replay a stored response for a repeated key; refuse the same key with another payload."""
        if not key:
            return run()
        h = _hash(payload)
        prior = self.store.idempotent(key, scope)
        if prior:
            if prior[0] != h:
                raise ucp.ProtocolError(409, "idempotency_conflict",
                                        "This Idempotency-Key was already used with a different request")
            return Outcome(prior[1], prior[2], {"Idempotent-Replayed": "true"})
        out = run()
        if out.status < 500:
            self.store.remember(key, scope, h, out.status, out.body, _iso(_now()))
        return out

    # =========================================================================== catalog
    def search_catalog(self, neg: ucp.Negotiated, req: dict) -> Outcome:
        if (o := self._incompatible(neg, ucp.SEARCH, "search_catalog")):
            return o
        problems = schemas.check("search_request", req)
        if problems:
            return self._invalid(problems)
        env = neg.envelope("search_catalog")
        blocked = self._untrusted()
        if blocked:
            return Outcome(200, {"ucp": env, "products": [], "messages": [blocked]})
        pagination = req.get("pagination") or {}
        limit = max(1, min(int(pagination.get("limit") or 10), 50))
        price = (req.get("filters") or {}).get("price") or {}
        messages = []
        ctx_currency = (req.get("context") or {}).get("currency")
        if price and ctx_currency and ctx_currency != CURRENCY:
            messages.append(ucp.message("warning", "filter_ignored",
                                        f"Price filters are applied in {CURRENCY} only", "$.filters.price"))
            price = {}
        if (req.get("filters") or {}).get("categories"):
            messages.append(ucp.message("info", "filter_ignored",
                                        "This shop has no product categories yet; the category filter was "
                                        "not applied", "$.filters.categories"))
        products, total, cursor = self.catalog.search(req.get("query") or "", limit, pagination.get("cursor"),
                                                      price.get("min"), price.get("max"))
        body = {"ucp": env, "products": [self._product(p) for p in products],
                "pagination": {"has_next_page": cursor is not None, "total_count": total}}
        if cursor:
            body["pagination"]["cursor"] = cursor
        if messages:
            body["messages"] = messages
        return Outcome(200, body)

    def lookup_catalog(self, neg: ucp.Negotiated, req: dict) -> Outcome:
        if (o := self._incompatible(neg, ucp.LOOKUP, "lookup_catalog")):
            return o
        problems = schemas.check("lookup_request", req)
        if problems:
            return self._invalid(problems)
        ids = req.get("ids") or []
        if len(ids) > 50:
            return Outcome(400, ucp.error_response([ucp.message(
                "error", "request_too_large", "Look up at most 50 identifiers at a time", "$.ids",
                "unrecoverable")]))
        env = neg.envelope("lookup_catalog")
        blocked = self._untrusted()
        if blocked:
            return Outcome(200, {"ucp": env, "products": [], "messages": [blocked]})
        products, messages, seen = [], [], {}
        for i, pid in enumerate(ids):
            p = self.catalog.get(pid)
            if p is None:
                messages.append(ucp.message("info", "not_found", f"No product with id {pid!r}", f"$.ids[{i}]"))
                continue
            if p.sku in seen:
                seen[p.sku]["variants"][0]["inputs"].append({"id": pid, "match": "exact"})
                continue
            prod = self._product(p)
            prod["variants"][0]["inputs"] = [{"id": pid, "match": "exact"}]
            seen[p.sku] = prod
            products.append(prod)
        body = {"ucp": env, "products": products}
        if messages:
            body["messages"] = messages
        return Outcome(200, body)

    def get_product(self, neg: ucp.Negotiated, req: dict) -> Outcome:
        if (o := self._incompatible(neg, ucp.LOOKUP, "get_product")):
            return o
        problems = schemas.check("get_product_request", req)
        if problems:
            return self._invalid(problems)
        blocked = self._untrusted()
        if blocked:
            return Outcome(200, ucp.error_response([blocked], self.config.url("/")))
        p = self.catalog.get(req["id"])
        if p is None:
            return Outcome(200, ucp.error_response([ucp.message(
                "error", "not_found", f"No product with id {req['id']!r}", "$.id", "unrecoverable")],
                self.config.url("/")))
        return Outcome(200, {"ucp": neg.envelope("get_product"), "product": self._product(p)})

    def available(self, sku: str) -> bool:
        on_hand = self.store.stock(sku)
        return on_hand is None or on_hand > 0

    def _product(self, p) -> dict:
        return self.catalog.to_ucp(p, available=self.available(p.sku))

    def _invalid(self, problems: list[dict], status: int = 400) -> Outcome:
        return Outcome(status, ucp.error_response([
            ucp.message("error", "invalid_parameter", pr["message"], pr["path"], "unrecoverable")
            for pr in problems]))

    # =========================================================================== checkout
    def create_checkout(self, neg: ucp.Negotiated, req: dict, idempotency_key: str | None = None) -> Outcome:
        if (o := self._incompatible(neg, ucp.CHECKOUT, "create_checkout")):
            return o
        return self._idempotent(idempotency_key, f"create:{neg.profile_url}", req,
                                lambda: self._create(neg, req))

    def _create(self, neg: ucp.Negotiated, req: dict) -> Outcome:
        problems = schemas.check("checkout", req, "create")
        if problems:
            return self._invalid(problems)
        blocked = self._untrusted()
        if blocked:
            return Outcome(200, ucp.error_response([blocked], self.config.url("/")))
        now = _now()
        cid = "chk_" + secrets.token_hex(8)
        c = {"id": cid, "currency": CURRENCY, "expires_at": _iso(now + CHECKOUT_TTL)}
        fatal = self._apply(c, req, neg, creating=True)
        if fatal:
            return Outcome(200, ucp.error_response(fatal, self.config.url("/")))
        with self.store.tx() as con:
            self.store.put_checkout(c, neg.profile_url, _iso(now), con)
        return Outcome(201, self._render(c, neg))

    def get_checkout(self, neg: ucp.Negotiated, cid: str) -> Outcome:
        if (o := self._incompatible(neg, ucp.CHECKOUT, "get_checkout")):
            return o
        c = self._load(cid)
        if c is None:
            return self._not_found(cid)
        return Outcome(200, self._render(c, neg))

    def update_checkout(self, neg: ucp.Negotiated, cid: str, req: dict,
                        idempotency_key: str | None = None) -> Outcome:
        if (o := self._incompatible(neg, ucp.CHECKOUT, "update_checkout")):
            return o
        return self._idempotent(idempotency_key, f"update:{cid}", req, lambda: self._update(neg, cid, req))

    def _update(self, neg: ucp.Negotiated, cid: str, req: dict) -> Outcome:
        problems = schemas.check("checkout", req, "update")
        if problems:
            return self._invalid(problems)
        with self.store.lock:
            c = self._load(cid)
            if c is None:
                return self._not_found(cid)
            if c["status"] in ("completed", "canceled", "complete_in_progress"):
                return Outcome(200, self._render(c, neg, [self._terminal(c, "update")]))
            blocked = self._untrusted()
            if blocked:
                blocked["severity"] = "recoverable"
                return Outcome(200, self._render(c, neg, [blocked]))
            updated = copy.deepcopy(c)
            fatal = self._apply(updated, req, neg, creating=False)
            if fatal:  # e.g. an unknown item: keep the checkout as it was and say why
                return Outcome(200, self._render(c, neg, [dict(m, severity="recoverable") for m in fatal]))
            with self.store.tx() as con:
                self.store.put_checkout(updated, neg.profile_url, _iso(_now()), con)
        return Outcome(200, self._render(updated, neg))

    def cancel_checkout(self, neg: ucp.Negotiated, cid: str, idempotency_key: str | None = None) -> Outcome:
        if (o := self._incompatible(neg, ucp.CHECKOUT, "cancel_checkout")):
            return o
        return self._idempotent(idempotency_key, f"cancel:{cid}", {"id": cid}, lambda: self._cancel(neg, cid))

    def _cancel(self, neg: ucp.Negotiated, cid: str) -> Outcome:
        with self.store.lock:
            c = self._load(cid)
            if c is None:
                return self._not_found(cid)
            if c["status"] == "completed":
                return Outcome(200, self._render(c, neg, [self._terminal(c, "cancel")]))
            if c["status"] != "canceled":
                c["status"] = "canceled"
                c["messages"] = []
                with self.store.tx() as con:
                    self.store.put_checkout(c, neg.profile_url, _iso(_now()), con)
        return Outcome(200, self._render(c, neg))

    def complete_checkout(self, neg: ucp.Negotiated, cid: str, req: dict,
                          idempotency_key: str | None = None) -> Outcome:
        if (o := self._incompatible(neg, ucp.CHECKOUT, "complete_checkout")):
            return o
        return self._idempotent(idempotency_key, f"complete:{cid}", req, lambda: self._complete(neg, cid, req))

    def _complete(self, neg: ucp.Negotiated, cid: str, req: dict) -> Outcome:
        with self.store.lock:
            c = self._load(cid)
            if c is None:
                return self._not_found(cid)
            if c["status"] == "completed":  # immutable: the same order again, nothing new placed
                return Outcome(200, self._render(c, neg))
            if c["status"] == "canceled":
                return Outcome(200, self._render(c, neg, [self._terminal(c, "complete")]))
            problems = schemas.check("checkout", req, "complete")
            if problems:
                return Outcome(200, self._render(c, neg, [
                    ucp.message("error", "invalid_parameter", p["message"], p["path"]) for p in problems]))
            blocked = self._untrusted()
            if blocked:
                blocked["severity"] = "recoverable"
                return Outcome(200, self._render(c, neg, [blocked]))
            # Re-price against today's catalog and stock before taking money.
            fresh = copy.deepcopy(c)
            fatal = self._apply(fresh, self._as_request(c), neg, creating=False)
            if fatal or fresh["status"] != "ready_for_complete":
                return Outcome(200, self._render(fresh, neg, fatal or [ucp.message(
                    "error", "not_ready", "The checkout is not ready to complete; see the other messages",
                    "$.status")]))
            paid, why, path = self._pay(req.get("payment") or {}, fresh)
            if not paid:
                return Outcome(200, self._render(fresh, neg, [ucp.message("error", "payment_failed", why, path)]))
            now = _now()
            order_id = "ord_" + secrets.token_hex(6)
            fresh["order"] = {"id": order_id, "label": "ADP-" + order_id[-6:].upper(),
                              "permalink_url": self.config.url(f"/orders/{order_id}")}
            fresh["status"] = "completed"
            fresh["messages"] = []
            fresh["payment"] = {"instruments": [self._display_instrument(i) for i in
                                                (req.get("payment") or {}).get("instruments", [])]}
            try:
                with self.store.tx() as con:  # stock, order, order lines and checkout commit together
                    for i, li in enumerate(fresh["line_items"]):
                        if not self.store.take_stock(li["item"]["id"], li["quantity"], con):
                            raise _Rollback(self._render(c, neg, [ucp.message(
                                "error", "out_of_stock", f"{li['item']['title']} sold out while checking out",
                                f"$.line_items[{i}]")]))
                    self.store.put_order(self._order(fresh, neg), self._order_lines(fresh, neg, _iso(now)),
                                         neg.profile_url, _iso(now), con)
                    self.store.put_checkout(fresh, neg.profile_url, _iso(now), con)
            except _Rollback as r:
                return Outcome(200, r.body)
        return Outcome(200, self._render(fresh, neg))

    # --------------------------------------------------------------------------- internals
    def _load(self, cid: str) -> dict | None:
        c = self.store.get_checkout(cid)
        if c and c["status"] not in ("completed", "canceled") and c.get("expires_at", "") < _iso(_now()):
            c["status"] = "canceled"
            c["messages"] = [ucp.message("info", "expired", "This checkout session expired")]
        return c

    def _not_found(self, cid: str) -> Outcome:
        return Outcome(404, ucp.error_response([ucp.message(
            "error", "not_found", f"No checkout session {cid!r}", "$.id", "unrecoverable")], self.config.url("/")))

    def _terminal(self, c: dict, op: str) -> dict:
        state = c["status"]
        code = "already_completed" if state == "completed" else "already_canceled"
        return ucp.message("error", code, f"Cannot {op} a checkout that is already {state}", "$.status",
                           "unrecoverable")

    @staticmethod
    def _as_request(c: dict) -> dict:
        req = {"line_items": [{"id": li["id"], "item": {"id": li["item"]["id"]}, "quantity": li["quantity"]}
                              for li in c["line_items"]]}
        for k in ("buyer", "context", "fulfillment"):
            if c.get(k):
                req[k] = c[k]
        return req

    def _apply(self, c: dict, req: dict, neg: ucp.Negotiated, creating: bool) -> list[dict] | None:
        """Price `req` into checkout `c`. Returns fatal errors (nothing usable), else None."""
        messages: list[dict] = []
        old_ids = {li["id"] for li in c.get("line_items", [])}
        line_items, fatal, used = [], [], set()
        for i, rli in enumerate(req.get("line_items") or []):
            item_id = str((rli.get("item") or {}).get("id", ""))
            p = self.catalog.get(item_id)
            if p is None:
                fatal.append(ucp.message("error", "item_unavailable",
                                         f"Item {item_id!r} was not found in this shop's catalog",
                                         f"$.line_items[{i}].item.id", "unrecoverable"))
                continue
            qty = int(rli.get("quantity") or 1)
            on_hand = self.store.stock(p.sku)
            if on_hand is not None and on_hand <= 0:
                fatal.append(ucp.message("error", "out_of_stock", f"{p.title} is out of stock",
                                         f"$.line_items[{i}]", "unrecoverable"))
                continue
            if on_hand is not None and qty > on_hand:
                messages.append(ucp.message("warning", "quantity_adjusted",
                                            f"Quantity adjusted: requested {qty} units of {p.title} but only "
                                            f"{on_hand} available", f"$.line_items[{len(line_items)}].quantity"))
                qty = on_hand
            lid = rli.get("id") if (not creating and rli.get("id") in old_ids) else None
            if not lid or lid in used:
                n = len(line_items) + 1
                while f"li_{n}" in used or f"li_{n}" in old_ids:
                    n += 1
                lid = f"li_{n}"
            used.add(lid)
            amount = p.price * qty
            line_items.append({"id": lid, "item": {"id": p.sku, "title": p.title, "price": p.price},
                               "quantity": qty,
                               "totals": [{"type": "subtotal", "amount": amount}, {"type": "total", "amount": amount}]})
        if fatal and (creating or not line_items):
            return fatal
        if fatal:  # some items unknown on update: refuse the whole update, keep the old state
            return fatal
        c["line_items"] = line_items
        for k in ("buyer", "context"):
            if req.get(k) is not None:
                c[k] = req[k]
            else:
                c.pop(k, None)
        subtotal = sum(li["totals"][0]["amount"] for li in line_items)
        ship_total, ship_messages = self._fulfillment(c, req.get("fulfillment"), neg, subtotal)
        messages += ship_messages
        if req.get("payment") and req["payment"].get("instruments"):
            c["payment"] = {"instruments": [self._display_instrument(x) for x in req["payment"]["instruments"]]}
        else:
            c.pop("payment", None)
        totals = [{"type": "subtotal", "amount": subtotal}]
        if ship_total is not None:
            totals.append({"type": "fulfillment", "display_text": "Shipping", "amount": ship_total})
        totals.append({"type": "total", "amount": subtotal + (ship_total or 0)})
        c["totals"] = totals
        if not (c.get("buyer") or {}).get("email"):
            messages.append(ucp.message("error", "missing", "A buyer email is needed to place the order",
                                        "$.buyer.email"))
        blocking = [m for m in messages if m["type"] == "error"]
        c["status"] = "incomplete" if blocking else "ready_for_complete"
        c["messages"] = messages
        return None

    def _fulfillment(self, c: dict, req_f: dict | None, neg: ucp.Negotiated, subtotal: int):
        """Build checkout.fulfillment from the request; returns (shipping total or None, messages)."""
        all_ids = [li["id"] for li in c["line_items"]]
        if not neg.has(ucp.FULFILLMENT):
            c.pop("fulfillment", None)
            return None, [ucp.message("error", "fulfillment_unsupported",
                                      "These goods are shipped: the agent profile must support "
                                      f"{ucp.FULFILLMENT} to buy them", "$.fulfillment", "requires_buyer_input")]
        methods = (req_f or {}).get("methods") or []
        if not methods:
            c["fulfillment"] = {"methods": []}
            return None, [ucp.message("error", "missing", "Add a shipping method with a destination address",
                                      "$.fulfillment.methods")]
        out_methods, messages, ship_total = [], [], None
        for mi, rm in enumerate(methods[:1]):  # one shipping method covers every line item
            if rm.get("type", "shipping") != "shipping":
                messages.append(ucp.message("error", "fulfillment_unsupported",
                                            "Only shipping is offered: this shop has no pickup locations",
                                            f"$.fulfillment.methods[{mi}].type"))
                continue
            dests = []
            for di, d in enumerate(rm.get("destinations") or []):
                d = {k: v for k, v in d.items() if v is not None}
                d["id"] = d.get("id") or f"dest_{di + 1}"
                d["type"] = "shipping_address"
                dests.append(d)
            selected = rm.get("selected_destination_id")
            if selected not in {d["id"] for d in dests}:
                selected = dests[0]["id"] if len(dests) == 1 else None
            method = {"id": rm.get("id") or "ship_1", "type": "shipping", "line_item_ids": all_ids,
                      "destinations": dests, "selected_destination_id": selected}
            if selected is None:
                messages.append(ucp.message("error", "missing", "Add and select a shipping destination",
                                            f"$.fulfillment.methods[{mi}].selected_destination_id"))
                method["groups"] = []
                out_methods.append(method)
                continue
            dest = next(d for d in dests if d["id"] == selected)
            country = country_of(dest)
            if not country:
                messages.append(ucp.message("error", "invalid_address", "The destination needs an address_country",
                                            f"$.fulfillment.methods[{mi}].destinations"))
                method["groups"] = []
                out_methods.append(method)
                continue
            options = [{"id": o.id, "title": o.title, "description": o.description,
                        "totals": [{"type": "total",
                                    "amount": 0 if o.free_from is not None and subtotal >= o.free_from else o.price}]}
                       for o in shipping_options(country)]
            rgroups = rm.get("groups") or []
            wanted = next((g.get("selected_option_id") for g in rgroups if g.get("selected_option_id")), None)
            valid = {o["id"] for o in options}
            if wanted and wanted not in valid:
                messages.append(ucp.message("warning", "option_unavailable",
                                            f"Shipping option {wanted!r} does not deliver to {country}; the "
                                            f"cheapest option was selected instead",
                                            f"$.fulfillment.methods[{mi}].groups[0].selected_option_id"))
                wanted = None
            chosen = wanted or min(options, key=lambda o: o["totals"][0]["amount"])["id"]
            group_id = (rgroups[0].get("id") if rgroups else None) or "pkg_1"
            method["groups"] = [{"id": group_id, "line_item_ids": all_ids, "options": options,
                                 "selected_option_id": chosen}]
            ship_total = next(o["totals"][0]["amount"] for o in options if o["id"] == chosen)
            out_methods.append(method)
        if len(methods) > 1:
            messages.append(ucp.message("warning", "fulfillment_merged",
                                        "All items ship together: only the first fulfillment method was used",
                                        "$.fulfillment.methods"))
        c["fulfillment"] = {"methods": out_methods}
        return ship_total, messages

    @staticmethod
    def _display_instrument(i: dict) -> dict:
        """What may be echoed back: never the credential (token values are response-omitted)."""
        return {k: v for k, v in i.items() if k in ("id", "handler_id", "type", "display", "billing_address",
                                                      "selected")}

    @staticmethod
    def _pay(payment: dict, c: dict) -> tuple[bool, str, str]:
        instruments = payment.get("instruments") or []
        if not instruments:
            return False, "Add a payment instrument from the shop's payment handler", "$.payment.instruments"
        inst = next((i for i in instruments if i.get("selected")), instruments[0])
        idx = instruments.index(inst)
        path = f"$.payment.instruments[{idx}]"
        if inst.get("handler_id") != ucp.PAYMENT_HANDLER_ID:
            return False, f"Unknown payment handler {inst.get('handler_id')!r}", path + ".handler_id"
        cred = inst.get("credential") or {}
        if any(k in cred for k in ("number", "pan", "card_number", "cvc", "cvv")):
            return False, "This shop never accepts card numbers: send a token from the payment handler", \
                path + ".credential"
        token = cred.get("token")
        if token == "success_token":
            return True, "", path
        if token == "fail_token":
            return False, "The payment was declined (test token)", path + ".credential.token"
        return False, "The payment handler did not recognise this token", path + ".credential.token"

    def _order(self, c: dict, neg: ucp.Negotiated) -> dict:
        return {"id": c["order"]["id"], "label": c["order"]["label"], "checkout_id": c["id"],
                "permalink_url": c["order"]["permalink_url"], "currency": c["currency"],
                "line_items": c["line_items"], "totals": c["totals"], "buyer": c.get("buyer"),
                "fulfillment": c.get("fulfillment"), "agent_profile": neg.profile_url}

    @staticmethod
    def _order_lines(c: dict, neg: ucp.Negotiated, at: str) -> list[dict]:
        t = {x["type"]: x["amount"] for x in c["totals"]}
        country = None
        for m in (c.get("fulfillment") or {}).get("methods", []):
            d = next((d for d in m.get("destinations", []) if d["id"] == m.get("selected_destination_id")), None)
            country = country or (country_of(d) if d else None)
        return [{"order_id": c["order"]["id"], "checkout_id": c["id"], "line_item_id": li["id"],
                 "sku": li["item"]["id"], "title": li["item"]["title"], "quantity": li["quantity"],
                 "unit_price_minor": li["item"]["price"], "line_total_minor": li["totals"][0]["amount"],
                 "currency": c["currency"], "ordered_at": at.replace("Z", ""), "agent_profile": neg.profile_url,
                 "ship_country": country, "fulfillment_minor": t.get("fulfillment", 0),
                 "order_total_minor": t["total"]} for li in c["line_items"]]

    def _render(self, c: dict, neg: ucp.Negotiated, extra: list[dict] | None = None) -> dict:
        body = {"ucp": neg.envelope("get_checkout")}
        body.update({k: v for k, v in c.items() if k != "messages"})
        messages = list(c.get("messages") or []) + list(extra or [])
        if messages:
            body["messages"] = messages
        body["links"] = [
            {"type": "terms_of_service", "url": self.config.url("/policies/terms"), "title": "Terms of sale"},
            {"type": "privacy_policy", "url": self.config.url("/policies/privacy"), "title": "Privacy notice"},
            {"type": "shipping_policy", "url": self.config.url("/policies/shipping"), "title": "Delivery"},
        ]
        body["continue_url"] = self.config.url(f"/checkout/{c['id']}")
        return body

    # =========================================================================== orders (non-UCP)
    def order(self, order_id: str) -> dict | None:
        return self.store.get_order(order_id)


class _Rollback(Exception):
    def __init__(self, body: dict):
        super().__init__("rollback")
        self.body = body
