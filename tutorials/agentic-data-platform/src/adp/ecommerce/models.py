"""The open ecommerce warehouse: models, their metadata, and their data quality tests.

Layers (DuckDB schemas): raw (the open datasets as downloaded) → stg (typed, cleaned) →
core (business entities) → mart (questions people ask). Reports read marts.

Each model carries what the catalog needs: description, owning team, domain, glossary terms,
column docs, tests and column-level lineage for the columns that matter. Table-level lineage
is not declared: it is read from the SQL (`Model.depends_on`), so it cannot drift from what runs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

from adp.ontology import Binding, Link, load
from adp.ontology.compile import checks

# ------------------------------------------------------------------ glossary, teams, domains
GLOSSARY = "Ecommerce"
# The glossary is the ontology's: every skos:Concept in eco:Glossary (src/adp/ontology/ecommerce.ttl),
# with its definition and related terms. name -> (description, related terms)
TERMS: dict[str, tuple[str, list[str]]] = {t.label: (t.definition, list(t.related)) for t in load().glossary()}

TEAMS = {
    "data-platform": "Owns ingestion and the raw layer.",
    "sales-analytics": "Owns sales models and reports.",
    "catalog-team": "Owns the product catalog models and reports.",
    "commerce-team": "Owns the agent-facing shop: its catalog, checkout and agent orders.",
}
DOMAINS = {
    "Sales": "Orders, revenue and customers (UCI Online Retail II).",
    "Catalog": "Product catalog (Open Food Facts).",
    "Commerce": "The UCP merchant shop: the catalog it sells to agents, and the orders agents place.",
}

SCHEMAS = ("raw", "stg", "core", "mart")
_REF = re.compile(r"\b(raw|stg|core|mart)\.([a-z_]+)\b")

# ------------------------------------------------------------------ tests


@dataclass(frozen=True)
class Test:
    """A data quality test. `failing_sql` counts failing rows (or groups); 0 means it passes."""

    name: str
    kind: str  # not_null | unique | accepted_values | row_count_between | custom
    columns: tuple[str, ...] = ()
    values: tuple[str, ...] = ()
    min_rows: int | None = None
    max_rows: int | None = None
    sql: str | None = None  # custom: a query returning the failing rows
    description: str = ""

    def failing_sql(self, table: str) -> str:
        cols = ", ".join(self.columns)
        if self.kind == "not_null":
            return f"SELECT count(*) FROM {table} WHERE {self.columns[0]} IS NULL"
        if self.kind == "unique":
            return (f"SELECT count(*) FROM (SELECT {cols} FROM {table} GROUP BY ALL "
                    f"HAVING count(*) > 1)")
        if self.kind == "accepted_values":
            allowed = ", ".join("'" + v.replace("'", "''") + "'" for v in self.values)
            return (f"SELECT count(*) FROM {table} WHERE {self.columns[0]} IS NOT NULL "
                    f"AND CAST({self.columns[0]} AS VARCHAR) NOT IN ({allowed})")
        if self.kind == "row_count_between":
            lo = self.min_rows if self.min_rows is not None else 0
            hi = f" OR n > {self.max_rows}" if self.max_rows is not None else ""
            return f"SELECT (n < {lo}{hi})::INT FROM (SELECT count(*) AS n FROM {table})"
        if self.kind == "custom":
            return f"SELECT count(*) FROM ({self.sql.format(table=table)})"
        raise ValueError(self.kind)


def not_null(col: str) -> Test:
    return Test(f"{col}_not_null", "not_null", (col,))


def unique(*cols: str) -> Test:
    return Test(f"{'_'.join(cols)}_unique", "unique", cols)


def accepted(col: str, *values: str) -> Test:
    return Test(f"{col}_accepted_values", "accepted_values", (col,), values)


def row_count(min_rows: int = 1, max_rows: int | None = None) -> Test:
    return Test("row_count_between", "row_count_between", min_rows=min_rows, max_rows=max_rows)


def custom(name: str, sql: str, description: str) -> Test:
    return Test(name, "custom", sql=sql, description=description)


# ------------------------------------------------------------------ models


@dataclass(frozen=True)
class Model:
    name: str  # schema.table
    sql: str
    description: str
    owner: str
    domain: str
    terms: tuple[str, ...] = ()
    columns: dict[str, tuple[str, tuple[str, ...]]] = field(default_factory=dict)
    """column -> (description, glossary terms)"""
    tests: tuple[Test, ...] = ()
    column_lineage: dict[str, tuple[str, ...]] = field(default_factory=dict)
    """column -> upstream columns as 'schema.table.column'"""
    source: str | None = None  # raw models: which open dataset
    binding: Binding | None = None
    """what one row is in the ontology, and which columns hold which properties (docs/ONTOLOGY.md)"""
    about: tuple[str, ...] = ()
    """for aggregates: the classes, properties and metrics the table is about"""

    @property
    def schema(self) -> str:
        return self.name.split(".")[0]

    @property
    def depends_on(self) -> tuple[str, ...]:
        refs = {f"{s}.{t}" for s, t in _REF.findall(self.sql)}
        refs.discard(self.name)
        return tuple(sorted(refs))


@dataclass(frozen=True)
class Report:
    name: str
    title: str
    description: str
    owner: str
    domain: str
    reads: tuple[str, ...]
    terms: tuple[str, ...] = ()


def _cols(**kw: str | tuple[str, tuple[str, ...]]) -> dict[str, tuple[str, tuple[str, ...]]]:
    return {k: (v, ()) if isinstance(v, str) else v for k, v in kw.items()}


LINE_TYPES = ("product", "shipping", "fee", "discount", "sample", "adjustment", "voucher", "test")

MODELS: tuple[Model, ...] = (
    # ---------------------------------------------------------------- raw
    Model(
        "raw.online_retail_lines",
        "SELECT * FROM read_parquet('{raw_dir}/online_retail_lines.parquet')",
        "UCI Online Retail II as published: both workbook sheets, every line, unchanged. "
        "Licence CC BY 4.0.",
        "data-platform", "Sales", ("Order Line",), source="online_retail_ii",
        columns=_cols(
            invoice="Invoice number. Starts with C for a cancellation, A for a bad-debt adjustment.",
            stock_code="Product or service code.",
            description="Product name as typed on the line; can be empty.",
            quantity="Units on the line; negative on cancellations and stock adjustments.",
            invoice_ts="Invoice date and time.",
            price="Unit price in GBP.",
            customer_id="Customer ID; empty for guest checkouts.",
            country="Country the order ships to.",
            source_sheet="Workbook sheet the line came from.",
            source_row="Row number in that sheet.",
        ),
        tests=(row_count(1), not_null("invoice"), not_null("stock_code"), not_null("invoice_ts")),
    ),
    Model(
        "raw.off_products",
        "SELECT * FROM read_parquet('{raw_dir}/off_products.parquet')",
        "Open Food Facts products sold in the UK, a few categories, as returned by the search API. "
        "Licence ODbL 1.0.",
        "data-platform", "Catalog", ("Product",), source="open_food_facts",
        columns=_cols(
            code="Barcode (EAN/UPC).", product_name="Product name; can be empty.",
            brands="Comma-separated brands.", categories_tags="Category taxonomy tags.",
            nutriscore_grade="Nutri-Score grade a-e, or unknown / not-applicable.",
            nova_group="NOVA processing group 1-4.", search_category="Category the product was fetched for.",
        ),
        tests=(row_count(1), not_null("code"), unique("code")),
    ),
    Model(
        "raw.shop_order_lines",
        "SELECT * FROM read_parquet('{raw_dir}/shop_order_lines.parquet')",
        "Order lines placed by AI agents through the shop's UCP checkout, exported from the shop's "
        "operational store (shop.db). Empty until an agent buys something.",
        "commerce-team", "Commerce", ("Agent Order", "Order Line"), source="ucp_shop",
        columns=_cols(
            order_id=("Order ID the shop returned to the agent.", ("Agent Order",)),
            checkout_id="UCP checkout session the order came from.",
            line_item_id="Line item ID within the checkout.",
            sku=("Product SKU (stock code).", ("Product",)),
            title="Product title at the time of the order.",
            quantity="Units ordered.",
            unit_price_minor=("Unit price charged, in pence.", ("List Price",)),
            line_total_minor="quantity × unit price, in pence.",
            currency="ISO 4217 currency code.",
            ordered_at="When the checkout completed (UTC).",
            agent_profile="Profile URL of the agent platform that placed the order (UCP-Agent).",
            ship_country="Country of the shipping destination.",
            fulfillment_minor="Shipping charged on the order, in pence.",
            order_total_minor="Order total, in pence.",
        ),
        tests=(not_null("order_id"), not_null("sku"), unique("order_id", "line_item_id")),
        binding=Binding(
            "eco:AgentOrderLine", ("order_id", "line_item_id"),
            props={"quantity": "eco:quantity", "unit_price_minor": "eco:unitPriceMinor",
                   "ordered_at": "eco:orderedAt", "title": "eco:name"},
            links={"order_id": Link("eco:partOfOrder", "eco:AgentOrder"),
                   "sku": Link("eco:ofProduct", "eco:SalesProduct")},
        ),
    ),
    # ---------------------------------------------------------------- staging
    Model(
        "stg.order_lines",
        """
        WITH without_overlap AS (
            -- The workbook's sheets overlap on 1-9 Dec 2010: keep those days from the second sheet only.
            SELECT * FROM raw.online_retail_lines
            WHERE NOT (source_sheet = 'Year 2009-2010' AND invoice_ts >= TIMESTAMP '2010-12-01')
        ),
        consolidated AS (
            -- Identical lines on the same invoice are merged; quantities add up, revenue is unchanged.
            SELECT invoice, invoice_ts, stock_code, description, price AS unit_price, customer_id,
                   country, CAST(sum(quantity) AS INTEGER) AS quantity, count(*) AS source_lines
            FROM without_overlap
            GROUP BY ALL
        )
        SELECT invoice, invoice_ts, CAST(invoice_ts AS DATE) AS invoice_date, stock_code, description,
               quantity, unit_price, round(quantity * unit_price, 2) AS line_amount, customer_id, country,
               CASE
                   WHEN stock_code IN ('POST', 'DOT', 'C2') THEN 'shipping'
                   WHEN stock_code IN ('BANK CHARGES', 'AMAZONFEE', 'CRUK') THEN 'fee'
                   WHEN stock_code = 'D' THEN 'discount'
                   WHEN stock_code = 'S' THEN 'sample'
                   WHEN upper(stock_code) IN ('M', 'B') OR stock_code LIKE 'ADJUST%' THEN 'adjustment'
                   WHEN stock_code LIKE 'gift\\_%' ESCAPE '\\' THEN 'voucher'
                   WHEN upper(stock_code) LIKE 'TEST%' THEN 'test'
                   ELSE 'product'
               END AS line_type,
               starts_with(invoice, 'C') AS is_cancellation,
               CAST(source_lines AS INTEGER) AS source_lines
        FROM consolidated
        """,
        "Order lines with the sheet overlap removed, duplicate lines merged, and each line typed "
        "(product, shipping, fee, discount, ...). Revenue models use product lines only.",
        "sales-analytics", "Sales", ("Order Line",),
        columns=_cols(
            invoice=("Invoice number.", ("Order",)),
            invoice_ts="Invoice date and time.", invoice_date="Invoice date.",
            stock_code=("Product or service code.", ("Product",)),
            description="Product name as typed on the line.",
            quantity="Units; negative on cancellations.",
            unit_price="Unit price in GBP.",
            line_amount=("quantity × unit_price, GBP.", ("Net Revenue",)),
            customer_id=("Customer ID; null for guest checkouts.", ("Customer",)),
            country=("Ship-to country.", ("Market",)),
            line_type="product, shipping, fee, discount, sample, adjustment, voucher or test.",
            is_cancellation=("True when the invoice is a cancellation.", ("Cancellation",)),
            source_lines="How many identical raw lines were merged into this one.",
        ),
        tests=(
            row_count(1), not_null("invoice_ts"),
            unique("invoice", "invoice_ts", "stock_code", "description", "unit_price", "customer_id",
                   "country"),
            accepted("line_type", *LINE_TYPES),
        ),
        column_lineage={
            "line_amount": ("raw.online_retail_lines.quantity", "raw.online_retail_lines.price"),
            "quantity": ("raw.online_retail_lines.quantity",),
            "description": ("raw.online_retail_lines.description",),
            "customer_id": ("raw.online_retail_lines.customer_id",),
            "country": ("raw.online_retail_lines.country",),
        },
        binding=Binding(
            "eco:OrderLine", ("invoice", "invoice_ts", "stock_code", "description", "unit_price",
                              "customer_id", "country"),
            # first match wins; see docs/ONTOLOGY.md for the stock write-offs
            types=(("line_type = 'product' AND is_cancellation", "eco:CancellationLine"),
                   ("line_type = 'product' AND quantity < 0 AND unit_price = 0", "eco:StockWriteOff"),
                   ("line_type = 'product'", "eco:SaleLine")),
            props={"quantity": "eco:quantity", "unit_price": "eco:unitPrice", "line_amount": "eco:lineAmount",
                   "invoice_ts": "eco:orderedAt", "description": "eco:name"},
            links={"invoice": Link("eco:partOfOrder", "eco:Order"),
                   "stock_code": Link("eco:ofProduct", "eco:SalesProduct", when="line_type = 'product'"),
                   "country": Link("eco:shipsTo", "eco:Market")},
        ),
    ),
    Model(
        "stg.products",
        """
        WITH named AS (
            SELECT stock_code, description, count(*) AS n
            FROM stg.order_lines
            WHERE line_type = 'product' AND description IS NOT NULL
            GROUP BY ALL
        ),
        best_name AS (
            SELECT stock_code, description FROM named
            QUALIFY row_number() OVER (PARTITION BY stock_code ORDER BY n DESC, description) = 1
        )
        SELECT l.stock_code, b.description,
               CAST(count(DISTINCT l.description) AS INTEGER) AS description_variants,
               median(l.unit_price) FILTER (WHERE l.unit_price > 0) AS typical_price,
               min(l.invoice_date) AS first_sold, max(l.invoice_date) AS last_sold
        FROM stg.order_lines l
        LEFT JOIN best_name b USING (stock_code)
        WHERE l.line_type = 'product'
        GROUP BY l.stock_code, b.description
        """,
        "One row per product stock code, named by its most common description.",
        "sales-analytics", "Sales", ("Product",),
        columns=_cols(
            stock_code=("Product code.", ("Product",)),
            description="Most common description on its order lines.",
            description_variants="How many different descriptions the code was sold under.",
            typical_price="Median positive unit price, GBP.",
            first_sold="First date sold.", last_sold="Last date sold.",
        ),
        tests=(unique("stock_code"), not_null("description")),
        column_lineage={"description": ("stg.order_lines.description",)},
        binding=Binding("eco:SalesProduct", ("stock_code",),
                        props={"stock_code": "eco:stockCode", "description": "eco:name",
                               "typical_price": "eco:typicalPrice"}),
    ),
    Model(
        "stg.customers",
        """
        WITH by_country AS (
            SELECT customer_id, country, count(DISTINCT invoice) AS orders,
                   min(invoice_ts) AS first_ts, max(invoice_ts) AS last_ts
            FROM stg.order_lines WHERE customer_id IS NOT NULL
            GROUP BY ALL
        )
        SELECT customer_id,
               arg_max(country, orders) AS country,
               CAST(count(*) AS INTEGER) AS countries,
               min(first_ts) AS first_order_ts, max(last_ts) AS last_order_ts
        FROM (SELECT * FROM by_country ORDER BY customer_id, orders DESC, country)
        GROUP BY customer_id
        """,
        "Registered customers with their main ship-to country.",
        "sales-analytics", "Sales", ("Customer",),
        columns=_cols(
            customer_id=("Customer ID.", ("Customer",)),
            country=("Country with most of the customer's orders.", ("Market",)),
            countries="Number of countries the customer ordered to.",
            first_order_ts="First order.", last_order_ts="Latest order.",
        ),
        tests=(unique("customer_id"), not_null("country")),
        binding=Binding("eco:Customer", ("customer_id",), props={"customer_id": "eco:customerId"},
                        links={"country": Link("eco:basedIn", "eco:Market")}),
    ),
    Model(
        "stg.catalog_products",
        """
        SELECT code AS product_code,
               coalesce(product_name, generic_name) AS name,
               trim(split_part(brands, ',', 1)) AS brand,
               search_category AS category,
               list_filter(categories_tags, lambda t: regexp_matches(t, '^[a-z]{2}:[a-z0-9-]+$')) AS category_tags,
               CAST(len(categories_tags)
                    - len(list_filter(categories_tags, lambda t: regexp_matches(t, '^[a-z]{2}:[a-z0-9-]+$')))
                    AS INTEGER) AS dropped_tags,
               CASE WHEN nutriscore_grade IN ('a', 'b', 'c', 'd', 'e') THEN upper(nutriscore_grade) END
                   AS nutri_score,
               CAST(nova_group AS INTEGER) AS nova_group,
               quantity,
               list_contains(labels_tags, 'en:organic') AS is_organic,
               ingredients_text AS ingredients,
               image_url,
               last_modified
        FROM raw.off_products
        -- A product without any name cannot be listed or searched: leave it out.
        WHERE coalesce(product_name, generic_name) IS NOT NULL
        """,
        "Catalog products with a name, a main brand, cleaned category tags, and Nutri-Score A-E "
        "(unknown grades become null).",
        "catalog-team", "Catalog", ("Product",),
        columns=_cols(
            product_code=("Barcode.", ("Product",)), name="Product name.", brand="Main brand.",
            category=("Category it was fetched for.", ("Product Category",)),
            category_tags=("Normalised taxonomy tags.", ("Product Category",)),
            dropped_tags="Tags removed because they were not in taxonomy form.",
            nutri_score=("Nutri-Score A-E; null when unknown.", ("Nutri-Score",)),
            nova_group=("NOVA group 1-4.", ("NOVA Group",)),
            is_organic="Carries the en:organic label.",
            ingredients="Ingredients text.", image_url="Front image (CC BY-SA).",
        ),
        tests=(unique("product_code"), not_null("name"), accepted("nutri_score", "A", "B", "C", "D", "E"),
               accepted("nova_group", "1", "2", "3", "4")),
        column_lineage={"name": ("raw.off_products.product_name",),
                        "nutri_score": ("raw.off_products.nutriscore_grade",)},
        binding=Binding(
            "eco:FoodProduct", ("product_code",),
            props={"product_code": "eco:gtin", "name": "eco:name", "brand": "eco:brand",
                   "nutri_score": "eco:nutriScore", "nova_group": "eco:novaGroup", "is_organic": "eco:isOrganic",
                   "image_url": "eco:image", "ingredients": "eco:ingredients", "quantity": "eco:netContent"},
            links={"category": Link("eco:inCategory", "eco:ProductCategory")},
        ),
    ),
    # ---------------------------------------------------------------- core
    Model(
        "core.orders",
        """
        SELECT invoice AS order_id,
               min(customer_id) AS customer_id,
               min(country) AS country,
               min(invoice_ts) AS order_ts,
               bool_or(is_cancellation) AS is_cancellation,
               CAST(count(*) FILTER (WHERE line_type = 'product') AS INTEGER) AS product_lines,
               round(coalesce(sum(line_amount) FILTER (WHERE line_type = 'product'), 0), 2) AS product_amount,
               round(sum(line_amount), 2) AS total_amount
        FROM stg.order_lines
        GROUP BY invoice
        """,
        "One row per order (invoice): customer, country, time, and amounts.",
        "sales-analytics", "Sales", ("Order",),
        columns=_cols(
            order_id=("Invoice number.", ("Order",)),
            customer_id=("Customer ID; null for guest checkouts.", ("Customer",)),
            country=("Ship-to country.", ("Market",)),
            order_ts="Order time.",
            is_cancellation=("Cancellation invoice.", ("Cancellation",)),
            product_lines="Product lines on the order.",
            product_amount=("Product lines only, GBP.", ("Net Revenue",)),
            total_amount="All lines including postage and fees, GBP.",
        ),
        tests=(
            unique("order_id"), not_null("order_ts"),
            custom("one_customer_per_order",
                   "SELECT invoice FROM stg.order_lines GROUP BY invoice "
                   "HAVING count(DISTINCT customer_id) > 1 OR count(DISTINCT country) > 1",
                   "Every line on an invoice has the same customer and country."),
        ),
        column_lineage={"product_amount": ("stg.order_lines.line_amount",)},
        binding=Binding(
            "eco:Order", ("order_id",), types=(("is_cancellation", "eco:Cancellation"),),
            props={"order_id": "eco:orderId", "order_ts": "eco:orderedAt", "total_amount": "eco:totalAmount"},
            links={"customer_id": Link("eco:placedBy", "eco:Customer"),
                   "country": Link("eco:shipsTo", "eco:Market")},
        ),
    ),
    Model(
        "core.agent_orders",
        """
        SELECT order_id,
               min(ordered_at) AS ordered_at,
               min(agent_profile) AS agent_profile,
               min(ship_country) AS ship_country,
               CAST(count(*) AS INTEGER) AS lines,
               CAST(sum(quantity) AS INTEGER) AS units,
               CAST(min(order_total_minor) AS INTEGER) AS order_total_minor,
               min(currency) AS currency
        FROM raw.shop_order_lines
        GROUP BY order_id
        """,
        "One row per order an AI agent placed through the shop: when, which agent platform, and the "
        "total. Agent order lines point at these rows, so an agent order is an entity in its own right "
        "(the ontology's SHACL check found it was only ever referenced).",
        "commerce-team", "Commerce", ("Agent Order",),
        columns=_cols(
            order_id=("Order ID the shop returned to the agent.", ("Agent Order",)),
            ordered_at="When the checkout completed (UTC).",
            agent_profile="Profile URL of the agent platform that placed the order (UCP-Agent).",
            ship_country="ISO 3166-1 alpha-2 code of the shipping destination.",
            lines="Line items on the order.", units="Units ordered.",
            order_total_minor="Order total including shipping, in pence.",
            currency="ISO 4217 currency code.",
        ),
        binding=Binding("eco:AgentOrder", ("order_id",),
                        props={"order_id": "eco:orderId", "ordered_at": "eco:orderedAt"},
                        links={"agent_profile": Link("eco:placedByAgent", "eco:ShoppingAgent")}),
        column_lineage={"order_total_minor": ("raw.shop_order_lines.order_total_minor",)},
    ),
    # ---------------------------------------------------------------- marts
    Model(
        "mart.monthly_revenue",
        """
        SELECT CAST(date_trunc('month', invoice_date) AS DATE) AS month, country,
               CAST(count(DISTINCT invoice) FILTER (WHERE NOT is_cancellation) AS INTEGER) AS orders,
               CAST(count(DISTINCT customer_id) FILTER (WHERE NOT is_cancellation) AS INTEGER) AS customers,
               CAST(coalesce(sum(quantity) FILTER (WHERE NOT is_cancellation), 0) AS BIGINT) AS units,
               round(coalesce(sum(line_amount) FILTER (WHERE NOT is_cancellation), 0), 2) AS gross_revenue,
               round(-coalesce(sum(line_amount) FILTER (WHERE is_cancellation), 0), 2) AS cancelled_revenue,
               round(sum(line_amount), 2) AS net_revenue
        FROM stg.order_lines
        WHERE line_type = 'product'
        GROUP BY ALL
        """,
        "Monthly revenue by country, product lines only. The last month in the data is partial.",
        "sales-analytics", "Sales", ("Net Revenue", "Gross Revenue"),
        columns=_cols(
            month="First day of the month.", country=("Ship-to country.", ("Market",)),
            orders=("Orders that were not cancellations.", ("Order",)),
            customers=("Distinct registered customers.", ("Customer",)),
            units="Units sold.",
            gross_revenue=("GBP, before cancellations.", ("Gross Revenue",)),
            cancelled_revenue=("GBP reversed by cancellations.", ("Cancellation",)),
            net_revenue=("GBP, gross minus cancellations.", ("Net Revenue",)),
        ),
        tests=(unique("month", "country"), not_null("month"),
               custom("net_not_above_gross",
                      "SELECT * FROM {table} WHERE net_revenue > gross_revenue + 0.01",
                      "Cancellations can only reduce revenue.")),
        column_lineage={"net_revenue": ("stg.order_lines.line_amount",),
                        "gross_revenue": ("stg.order_lines.line_amount",)},
        about=("eco:NetRevenue", "eco:GrossRevenue", "eco:Market"),
    ),
    Model(
        "mart.product_performance",
        """
        WITH sales AS (
            SELECT stock_code,
                   count(DISTINCT invoice) FILTER (WHERE NOT is_cancellation) AS orders,
                   coalesce(sum(quantity) FILTER (WHERE NOT is_cancellation), 0) AS units_sold,
                   coalesce(-sum(quantity) FILTER (WHERE is_cancellation), 0) AS units_cancelled,
                   sum(line_amount) AS net_revenue
            FROM stg.order_lines WHERE line_type = 'product'
            GROUP BY stock_code
        )
        SELECT p.stock_code, p.description, p.typical_price,
               CAST(s.orders AS INTEGER) AS orders, CAST(s.units_sold AS BIGINT) AS units_sold,
               CAST(s.units_cancelled AS BIGINT) AS units_cancelled,
               round(s.net_revenue, 2) AS net_revenue,
               round(s.units_cancelled / nullif(s.units_sold, 0), 4) AS cancellation_rate
        FROM stg.products p JOIN sales s USING (stock_code)
        """,
        "Sales, cancellations and revenue per product.",
        "sales-analytics", "Sales", ("Product", "Net Revenue"),
        columns=_cols(
            stock_code=("Product code.", ("Product",)), description="Product name.",
            typical_price="Median unit price, GBP.", orders=("Orders containing it.", ("Order",)),
            units_sold="Units on orders that were not cancelled.",
            units_cancelled=("Units on cancellations.", ("Cancellation",)),
            net_revenue=("GBP after cancellations.", ("Net Revenue",)),
            cancellation_rate="units_cancelled / units_sold.",
        ),
        tests=(unique("stock_code"), not_null("description")),
        column_lineage={"description": ("stg.products.description",),
                        "net_revenue": ("stg.order_lines.line_amount",)},
        about=("eco:SalesProduct", "eco:NetRevenue"),
    ),
    Model(
        "mart.customer_rfm",
        """
        WITH ref AS (SELECT max(order_ts) AS t FROM core.orders),
        agg AS (
            SELECT customer_id,
                   date_diff('day', max(order_ts) FILTER (WHERE NOT is_cancellation), (SELECT t FROM ref))
                       AS recency_days,
                   count(*) FILTER (WHERE NOT is_cancellation) AS frequency,
                   round(sum(product_amount), 2) AS monetary
            FROM core.orders WHERE customer_id IS NOT NULL
            GROUP BY customer_id
        ),
        scored AS (
            SELECT *,
                   ntile(5) OVER (ORDER BY recency_days DESC, customer_id) AS r,
                   ntile(5) OVER (ORDER BY frequency, customer_id) AS f,
                   ntile(5) OVER (ORDER BY monetary, customer_id) AS m
            FROM agg WHERE frequency > 0
        )
        SELECT s.customer_id, c.country, CAST(s.recency_days AS INTEGER) AS recency_days,
               CAST(s.frequency AS INTEGER) AS frequency, s.monetary,
               CAST(s.r AS INTEGER) AS r_score, CAST(s.f AS INTEGER) AS f_score,
               CAST(s.m AS INTEGER) AS m_score,
               CASE WHEN s.r >= 4 AND s.f >= 4 THEN 'Champions'
                    WHEN s.r >= 3 AND s.f >= 3 THEN 'Loyal'
                    WHEN s.r >= 4 THEN 'New or promising'
                    WHEN s.r <= 2 AND s.f >= 3 THEN 'At risk'
                    ELSE 'Hibernating' END AS segment
        FROM scored s JOIN stg.customers c USING (customer_id)
        """,
        "Recency, frequency and monetary scores (1-5) and a segment for every customer with an order.",
        "sales-analytics", "Sales", ("RFM Segment", "Customer"),
        columns=_cols(
            customer_id=("Customer ID.", ("Customer",)), country=("Main country.", ("Market",)),
            recency_days="Days from the customer's last order to the last order in the data.",
            frequency=("Orders that were not cancellations.", ("Order",)),
            monetary=("Product amount over all orders, GBP.", ("Net Revenue",)),
            r_score="Recency quintile, 5 = most recent.", f_score="Frequency quintile.",
            m_score="Monetary quintile.", segment=("RFM segment.", ("RFM Segment",)),
        ),
        tests=(unique("customer_id"),
               accepted("segment", "Champions", "Loyal", "New or promising", "At risk", "Hibernating")),
        binding=Binding("eco:Customer", ("customer_id",),
                        props={"customer_id": "eco:customerId", "segment": "eco:rfmSegment"},
                        links={"country": Link("eco:basedIn", "eco:Market")}),
    ),
    Model(
        "mart.catalog_category_summary",
        """
        SELECT category,
               CAST(count(*) AS INTEGER) AS products,
               CAST(count(DISTINCT brand) AS INTEGER) AS brands,
               round(avg(CAST(nutri_score IN ('A', 'B') AS INTEGER)), 3) AS share_nutri_score_ab,
               CAST(count(*) FILTER (WHERE nutri_score IS NULL) AS INTEGER) AS without_nutri_score,
               round(avg(nova_group), 2) AS avg_nova_group,
               round(avg(CAST(is_organic AS INTEGER)), 3) AS share_organic
        FROM stg.catalog_products
        GROUP BY category
        """,
        "Per catalog category: products, brands, nutrition and processing profile.",
        "catalog-team", "Catalog", ("Product Category",),
        columns=_cols(
            category=("Catalog category.", ("Product Category",)), products="Products listed.",
            brands="Distinct brands.",
            share_nutri_score_ab=("Share of graded products with Nutri-Score A or B.", ("Nutri-Score",)),
            without_nutri_score="Products with no grade.",
            avg_nova_group=("Average NOVA group.", ("NOVA Group",)), share_organic="Share labelled organic.",
        ),
        tests=(unique("category"), row_count(1)),
        about=("eco:ProductCategory", "eco:nutriScore", "eco:novaGroup"),
    ),
    # ---------------------------------------------------------------- commerce (the UCP shop)
    Model(
        "mart.shop_catalog",
        """
        WITH recent AS (
            -- what actually sold in the last 180 days of data: product lines, not cancelled, priced in
            -- whole pence (the real data sells "PADS TO MATCH ALL CUSHIONS" at £0.001, which the
            -- positive-price check caught, now OfferShape: the shop cannot charge a fraction of a penny)
            SELECT stock_code, description, unit_price, quantity, invoice
            FROM stg.order_lines
            WHERE line_type = 'product' AND NOT is_cancellation AND quantity > 0 AND unit_price >= 0.01
              AND invoice_date > (SELECT max(invoice_date) FROM stg.order_lines) - INTERVAL 180 DAY
        ),
        names AS (
            SELECT stock_code, regexp_replace(trim(description), '\\s+', ' ', 'g') AS title
            FROM recent WHERE description IS NOT NULL AND trim(description) <> ''
            GROUP BY 1, 2
            QUALIFY row_number() OVER (PARTITION BY stock_code ORDER BY count(*) DESC, title) = 1
        ),
        prices AS (
            SELECT stock_code, unit_price FROM recent GROUP BY 1, 2
            QUALIFY row_number() OVER (PARTITION BY stock_code ORDER BY count(*) DESC, unit_price) = 1
        )
        SELECT r.stock_code AS sku, n.title,
               CAST(round(p.unit_price * 100) AS INTEGER) AS list_price_minor, 'GBP' AS currency,
               CAST(sum(r.quantity) AS INTEGER) AS units_sold_180d,
               CAST(count(DISTINCT r.invoice) AS INTEGER) AS orders_180d,
               CAST(count(DISTINCT r.unit_price) AS INTEGER) AS price_points
        FROM recent r
        JOIN names n USING (stock_code)
        JOIN prices p USING (stock_code)
        GROUP BY ALL
        """,
        "What the shop sells to AI agents: every product sold in the last 180 days of data, named by "
        "its most common description and priced at its most common unit price. Built from "
        "stg.order_lines, not stg.products, so it does not inherit that table's failing test.",
        "commerce-team", "Commerce", ("Shop Catalog", "Offer"),
        columns=_cols(
            sku=("Product SKU (stock code); the UCP product and variant ID.", ("Product",)),
            title="Product title shown to agents.",
            list_price_minor=("Price the shop charges, in pence.", ("List Price",)),
            currency="ISO 4217 currency code (GBP).",
            units_sold_180d="Units sold in the last 180 days of data.",
            orders_180d="Invoices the product appeared on in that period.",
            price_points="How many different unit prices it sold at in that period.",
        ),
        tests=(
            row_count(1), unique("sku"), not_null("title"), accepted("currency", "GBP"),
            # listPrice > 0 is the ontology's (OfferShape): see onto_list_price_minor_above
        ),
        column_lineage={
            "title": ("stg.order_lines.description",),
            "list_price_minor": ("stg.order_lines.unit_price",),
        },
        binding=Binding(
            "eco:Offer", ("sku",),
            props={"title": "eco:name", "list_price_minor": "eco:listPrice", "currency": "eco:priceCurrency"},
            links={"sku": Link("eco:itemOffered", "eco:SalesProduct")},
        ),
    ),
    Model(
        "mart.agent_sales",
        """
        SELECT CAST(ordered_at AS DATE) AS order_date, agent_profile,
               CAST(count(DISTINCT order_id) AS INTEGER) AS orders,
               CAST(sum(quantity) AS INTEGER) AS units,
               round(sum(line_total_minor) / 100.0, 2) AS item_revenue_gbp
        FROM raw.shop_order_lines
        GROUP BY ALL
        """,
        "Sales placed by AI agents through the shop, per day and agent platform.",
        "commerce-team", "Commerce", ("Agent Order",),
        columns=_cols(
            order_date="Day the orders completed (UTC).",
            agent_profile="Agent platform profile URL.",
            orders=("Orders placed.", ("Agent Order",)),
            units="Units ordered.",
            item_revenue_gbp="Item revenue in GBP, before shipping.",
        ),
        tests=(unique("order_date", "agent_profile"),),
        column_lineage={"item_revenue_gbp": ("raw.shop_order_lines.line_total_minor",)},
        about=("eco:AgentOrder",),
    ),
)

REPORTS: tuple[Report, ...] = (
    Report("sales_overview", "Sales overview",
           "Monthly net revenue, top markets and customer segments.",
           "sales-analytics", "Sales", ("mart.monthly_revenue", "mart.customer_rfm"),
           ("Net Revenue", "RFM Segment")),
    Report("product_performance", "Product performance",
           "Best sellers and the products customers cancel most.",
           "sales-analytics", "Sales", ("mart.product_performance",), ("Product", "Net Revenue")),
    Report("catalog_overview", "Catalog overview",
           "What the open catalog contains, by category: brands, Nutri-Score, NOVA, organic.",
           "catalog-team", "Catalog", ("mart.catalog_category_summary",), ("Product Category",)),
)



def _with_ontology_tests(m: Model) -> Model:
    """Add the tests the ontology implies (src/adp/ontology/compile.py) that the model lacks."""
    if m.binding is None:
        return m
    found, _ = checks(m.binding, load(), m.tests)
    extra = tuple(Test(c.test, c.kind, c.columns, c.values, sql=c.sql, description=c.description)
                  for c in found if c.generated)
    return replace(m, tests=m.tests + extra)


HAND_WRITTEN = MODELS
MODELS = tuple(_with_ontology_tests(m) for m in MODELS)
BY_NAME = {m.name: m for m in MODELS}


def ordered() -> list[Model]:
    """Models in dependency order. Fails on unknown references or cycles."""
    done: list[Model] = []
    seen: set[str] = set()

    def visit(m: Model, path: tuple[str, ...]) -> None:
        if m.name in seen:
            return
        if m.name in path:
            raise ValueError(f"cycle: {' -> '.join(path + (m.name,))}")
        for dep in m.depends_on:
            if dep not in BY_NAME:
                raise ValueError(f"{m.name} reads unknown model {dep}")
            visit(BY_NAME[dep], path + (m.name,))
        seen.add(m.name)
        done.append(m)

    for m in MODELS:
        visit(m, ())
    return done
