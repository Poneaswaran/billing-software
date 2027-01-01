import json
import urllib.request
import urllib.error
from datetime import datetime
from sqlalchemy import text
from sqlalchemy.orm import joinedload, selectinload
from app.db import get_db, init_db, DB_PATH
from app.orm_models import Product, Bill, BillItem, ProductCodeAlias, Customer
from app.models import SettingsModel

_migrated_db_urls = set()

try:
    from PyQt6.QtCore import QThread, pyqtSignal
    HAS_PYQT = True
except ImportError:
    HAS_PYQT = False


def ensure_db_columns_once():
    """Runs schema/index migrations once per database URL per process."""
    session = get_db()
    try:
        db_url = str(session.get_bind().url)
    finally:
        session.close()

    if db_url != 'sqlite:///:memory:' and db_url in _migrated_db_urls:
        return
    ensure_db_columns()
    if db_url != 'sqlite:///:memory:':
        _migrated_db_urls.add(db_url)


def ensure_db_columns():
    """Safely adds cloud sync columns and alias table to SQLite database if not present."""
    init_db()
    session = get_db()
    try:
        engine = session.get_bind()
        with engine.connect() as conn:
            # Check products columns
            res = conn.execute(text("PRAGMA table_info(products)")).fetchall()
            existing_product_cols = [r[1] for r in res]
            for column in ('is_manual', 'manual_synced'):
                if column not in existing_product_cols:
                    conn.execute(text(f"ALTER TABLE products ADD COLUMN {column} INTEGER DEFAULT 0"))
            
            if 'cloud_id' not in existing_product_cols:
                conn.execute(text("ALTER TABLE products ADD COLUMN cloud_id VARCHAR"))
            if 'stock_qty' not in existing_product_cols:
                conn.execute(text("ALTER TABLE products ADD COLUMN stock_qty INTEGER DEFAULT 0"))
            if 'gst_rate_bps' not in existing_product_cols:
                conn.execute(text("ALTER TABLE products ADD COLUMN gst_rate_bps INTEGER DEFAULT 1800"))
            if 'hsn_code' not in existing_product_cols:
                conn.execute(text("ALTER TABLE products ADD COLUMN hsn_code VARCHAR"))
            if 'image_url' not in existing_product_cols:
                conn.execute(text("ALTER TABLE products ADD COLUMN image_url VARCHAR"))
                
            # Add customer sync metadata without replacing any existing records.
            customer_cols = [r[1] for r in conn.execute(text("PRAGMA table_info(customers)")).fetchall()]
            for column, definition in (
                ('sync_id', 'VARCHAR'), ('cloud_id', 'VARCHAR'),
                ('sync_version', 'INTEGER DEFAULT 1'), ('synced_version', 'INTEGER DEFAULT 0'),
            ):
                if column not in customer_cols:
                    conn.execute(text(f"ALTER TABLE customers ADD COLUMN {column} {definition}"))
            conn.execute(text("UPDATE customers SET sync_id = 'pos_customer_' || lower(hex(randomblob(16))) WHERE sync_id IS NULL OR sync_id = ''"))

            # Check bills columns
            res_bills = conn.execute(text("PRAGMA table_info(bills)")).fetchall()
            existing_bill_cols = [r[1] for r in res_bills]
            
            if 'synced' not in existing_bill_cols:
                conn.execute(text("ALTER TABLE bills ADD COLUMN synced INTEGER DEFAULT 0"))
            if 'cloud_order_id' not in existing_bill_cols:
                conn.execute(text("ALTER TABLE bills ADD COLUMN cloud_order_id VARCHAR"))
            if 'local_bill_id' not in existing_bill_cols:
                conn.execute(text("ALTER TABLE bills ADD COLUMN local_bill_id VARCHAR"))

            if 'sync_version' not in existing_bill_cols:
                conn.execute(text("ALTER TABLE bills ADD COLUMN sync_version INTEGER NOT NULL DEFAULT 1"))
                # Previously synced bills whose edits were rejected need an update revision.
                conn.execute(text("UPDATE bills SET sync_version = 2 WHERE synced = 0 AND cloud_order_id IS NOT NULL"))

            item_cols = [r[1] for r in conn.execute(text("PRAGMA table_info(bill_items)")).fetchall()]
            if 'discount_amount' not in item_cols:
                conn.execute(text("ALTER TABLE bill_items ADD COLUMN discount_amount FLOAT DEFAULT 0"))

            # Ensure product_code_aliases table exists
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS product_code_aliases (
                    code VARCHAR PRIMARY KEY,
                    cloud_id VARCHAR NOT NULL,
                    is_primary BOOLEAN DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
            """))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_alias_code ON product_code_aliases(code);"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_alias_cloud_id ON product_code_aliases(cloud_id);"))

            # Performance indexes to keep queries fast at 1,000+ / 100,000+ bills
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_products_code ON products(code);"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_products_name_nocase ON products(name COLLATE NOCASE);"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_products_code_nocase ON products(code COLLATE NOCASE);"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_customers_name ON customers(name);"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_customers_name_nocase ON customers(name COLLATE NOCASE);"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_bills_customer_id ON bills(customer_id);"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_bills_date_time ON bills(date_time);"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_bills_payment_method ON bills(payment_method);"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_bills_status ON bills(status);"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_bills_status_synced ON bills(status, synced);"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_bills_status_date ON bills(status, date_time);"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_bills_payment_status ON bills(payment_method, status);"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_bills_status_date_pay_total ON bills(status, date_time, payment_method, grand_total);"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_bill_items_bill_id ON bill_items(bill_id);"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_bill_items_product_id ON bill_items(product_id);"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_bill_items_bill_prod_qty ON bill_items(bill_id, product_name, quantity);"))

            # Partial indexes for O(pending) queries at 200k+ bills / 20k+ customers / 10k+ products
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_bills_unsynced_paid ON bills(id) WHERE status = 'PAID' AND (synced = 0 OR synced IS NULL);"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_bills_held ON bills(id) WHERE status = 'HELD';"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_bills_unpaid_debt ON bills(customer_id, id) WHERE payment_method = 'Debt' AND status != 'PAID';"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_customers_unsynced ON customers(id) WHERE cloud_id IS NULL OR synced_version < sync_version;"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_products_unsynced_manual ON products(id) WHERE is_manual = 1 AND manual_synced = 0;"))
                
            conn.commit()
    except Exception as e:
        print(f"[Sync] DB migration notice: {e}")
    finally:
        session.close()


def normalize_pos_code(code: str) -> str:
    """Normalizes scanned code or barcode to uppercase trimmed string."""
    return str(code or "").strip().upper()


def reconcile_alias(session, code: str, cloud_id: str, is_primary: bool):
    """
    Fail-closed alias reconciliation:
    Prevents corrupt or invalid payloads from silently rebinding an existing alias
    from Product A to Product B.
    """
    clean_code = normalize_pos_code(code)
    if not clean_code:
        return

    existing = session.execute(
        text("SELECT cloud_id, is_primary FROM product_code_aliases WHERE code = :code"),
        {"code": clean_code}
    ).mappings().first()

    if existing:
        if existing["cloud_id"] != cloud_id:
            # Fail-closed: Never silently rebind an alias belonging to another product!
            raise ValueError(
                f"Alias collision: code '{clean_code}' already belongs to cloud_id '{existing['cloud_id']}', cannot reassign to '{cloud_id}'"
            )
        session.execute(
            text("UPDATE product_code_aliases SET is_primary = :is_primary WHERE code = :code"),
            {"is_primary": 1 if is_primary else 0, "code": clean_code}
        )
    else:
        session.execute(
            text("INSERT INTO product_code_aliases (code, cloud_id, is_primary) VALUES (:code, :cloud_id, :is_primary)"),
            {"code": clean_code, "cloud_id": cloud_id, "is_primary": 1 if is_primary else 0}
        )


def upsert_product_and_aliases(session, item: dict):
    """Upserts product into SQLite and reconciles aliases into product_code_aliases."""
    cloud_id = str(item.get("id") or "")
    name = str(item.get("name") or "Toy")
    code = normalize_pos_code(item.get("barcode") or item.get("sku") or cloud_id)
    price = float(item.get("priceRupees", (item.get("pricePaise", 0) / 100.0)))
    categories_raw = item.get("categories") or item.get("categoryNames")
    if isinstance(categories_raw, list) and categories_raw:
        category = ", ".join(str(c).strip() for c in categories_raw if str(c).strip()) or "General"
    else:
        category = str(item.get("category", "General")).strip() or "General"

    stock = int(item.get("stock", 0))
    gst_bps = int(item.get("gstRateBps", 1800))
    hsn = str(item.get("hsnCode", "95030090"))
    image_url = str(item.get("imageUrl") or item.get("image") or "")

    prod = session.query(Product).filter(
        (Product.cloud_id == cloud_id) | (Product.code == code)
    ).first()

    if prod:
        prod.name = name
        prod.code = code
        prod.price_per_unit = price
        prod.category = category
        prod.stock_qty = stock
        prod.gst_rate_bps = gst_bps
        prod.hsn_code = hsn
        prod.cloud_id = cloud_id
        if image_url:
            prod.image_url = image_url
    else:
        new_prod = Product(
            name=name,
            code=code,
            base_unit="Pieces",
            price_per_unit=price,
            category=category,
            stock_qty=stock,
            gst_rate_bps=gst_bps,
            hsn_code=hsn,
            cloud_id=cloud_id,
            image_url=image_url
        )
        session.add(new_prod)

    # Reconcile primary code and aliases
    session.execute(text("UPDATE product_code_aliases SET is_primary = 0 WHERE cloud_id = :cloud_id"), {"cloud_id": cloud_id})
    reconcile_alias(session, code, cloud_id, is_primary=True)
    for alias in item.get("aliases", []):
        if normalize_pos_code(alias) != code:
            reconcile_alias(session, alias, cloud_id, is_primary=False)


def upsert_catalog_batch(session, items: list, is_full_purge: bool = False):
    """Batch-upserts a page of catalog products and aliases in O(1) SQL queries per page."""
    if not items:
        return

    parsed = []
    cloud_ids = set()
    codes = set()
    all_alias_codes = set()

    for item in items:
        cloud_id = str(item.get("id") or "")
        name = str(item.get("name") or "Toy")
        code = normalize_pos_code(item.get("barcode") or item.get("sku") or cloud_id)
        price = float(item.get("priceRupees", (item.get("pricePaise", 0) / 100.0)))
        categories_raw = item.get("categories") or item.get("categoryNames")
        if isinstance(categories_raw, list) and categories_raw:
            category = ", ".join(str(c).strip() for c in categories_raw if str(c).strip()) or "General"
        else:
            category = str(item.get("category", "General")).strip() or "General"
        stock = int(item.get("stock", 0))
        gst_bps = int(item.get("gstRateBps", 1800))
        hsn = str(item.get("hsnCode", "95030090"))
        image_url = str(item.get("imageUrl") or item.get("image") or "")
        aliases = []
        for a in item.get("aliases", []):
            ca = normalize_pos_code(a)
            if ca and ca != code:
                aliases.append(ca)
                all_alias_codes.add(ca)
        if cloud_id:
            cloud_ids.add(cloud_id)
        if code:
            codes.add(code)
            all_alias_codes.add(code)
        parsed.append((cloud_id, name, code, price, category, stock, gst_bps, hsn, image_url, aliases))

    prod_by_cloud = {}
    prod_by_code = {}
    if not is_full_purge:
        if cloud_ids:
            for p in session.query(Product).filter(Product.cloud_id.in_(cloud_ids)).all():
                if p.cloud_id:
                    prod_by_cloud[p.cloud_id] = p
                if p.code:
                    prod_by_code[normalize_pos_code(p.code)] = p
        if codes:
            for p in session.query(Product).filter(Product.code.in_(codes)).all():
                if p.cloud_id:
                    prod_by_cloud[p.cloud_id] = p
                if p.code:
                    prod_by_code[normalize_pos_code(p.code)] = p

        if cloud_ids:
            session.query(ProductCodeAlias).filter(
                ProductCodeAlias.cloud_id.in_(cloud_ids)
            ).update({ProductCodeAlias.is_primary: 0}, synchronize_session=False)

    alias_by_code = {}
    if all_alias_codes and not is_full_purge:
        for a in session.query(ProductCodeAlias).filter(ProductCodeAlias.code.in_(all_alias_codes)).all():
            alias_by_code[a.code] = a

    for cloud_id, name, code, price, category, stock, gst_bps, hsn, image_url, aliases in parsed:
        prod = prod_by_cloud.get(cloud_id) or prod_by_code.get(code)
        if prod:
            prod.name = name
            prod.code = code
            prod.price_per_unit = price
            prod.category = category
            prod.stock_qty = stock
            prod.gst_rate_bps = gst_bps
            prod.hsn_code = hsn
            prod.cloud_id = cloud_id
            if image_url:
                prod.image_url = image_url
        else:
            prod = Product(
                name=name,
                code=code,
                base_unit="Pieces",
                price_per_unit=price,
                category=category,
                stock_qty=stock,
                gst_rate_bps=gst_bps,
                hsn_code=hsn,
                cloud_id=cloud_id,
                image_url=image_url
            )
            session.add(prod)
        if cloud_id:
            prod_by_cloud[cloud_id] = prod
        if code:
            prod_by_code[code] = prod

        # Reconcile primary + secondary aliases fail-closed
        for clean_code, is_prim in [(code, True)] + [(a, False) for a in aliases]:
            if not clean_code:
                continue
            existing = alias_by_code.get(clean_code)
            if existing is not None:
                if existing.cloud_id != cloud_id:
                    raise ValueError(
                        f"Alias collision: code '{clean_code}' already belongs to cloud_id '{existing.cloud_id}', cannot reassign to '{cloud_id}'"
                    )
                existing.is_primary = 1 if is_prim else 0
            else:
                new_alias = ProductCodeAlias(code=clean_code, cloud_id=cloud_id, is_primary=1 if is_prim else 0)
                session.add(new_alias)
                alias_by_code[clean_code] = new_alias


class ToyPopSyncClient:
    """Client for synchronizing the desktop offline billing software with ToyPop Cloud."""

    DEFAULT_URL = "http://localhost:3000"
    DEFAULT_KEY = "tppos_live_toypop_pos_terminal_secret_2026"
    DEFAULT_TERMINAL = "CHENNAI-POS-01"

    def __init__(self, base_url=None, api_key=None, terminal_id=None):
        ensure_db_columns_once()
        self.base_url = (
            base_url
            or SettingsModel.get_setting("cloud_api_url", self.DEFAULT_URL)
        ).rstrip("/")
        self.api_key = (
            api_key
            or SettingsModel.get_setting("cloud_api_key", self.DEFAULT_KEY)
        )
        self.terminal_id = (
            terminal_id
            or SettingsModel.get_setting("cloud_terminal_id", self.DEFAULT_TERMINAL)
        )

    def _make_request(self, endpoint, method="GET", data=None, timeout=15):
        url = f"{self.base_url}{endpoint}"
        headers = {
            "x-pos-api-key": self.api_key,
            "x-terminal-id": self.terminal_id,
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "ToyPop-Billing-Terminal/1.0",
        }

        body_bytes = None
        if data is not None:
            body_bytes = json.dumps(data).encode("utf-8")

        req = urllib.request.Request(url, data=body_bytes, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                status = response.getcode()
                raw = response.read().decode("utf-8")
                return {"status": status, "data": json.loads(raw)}
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8")
            try:
                parsed_err = json.loads(err_body)
            except Exception:
                parsed_err = {"error": err_body}
            return {"status": e.code, "error": parsed_err}
        except Exception as e:
            return {"status": 0, "error": str(e)}

    def is_connected(self):
        """Quick check to see if ToyPop Cloud is reachable and responsive."""
        try:
            res = self._make_request("/api/pos/bootstrap", timeout=3)
            return res.get("status") == 200
        except Exception:
            return False

    def bootstrap(self):
        """Fetches terminal configuration, store info, and tax rules from ToyPop."""
        res = self._make_request("/api/pos/bootstrap")
        if res.get("status") == 200:
            store = res["data"].get("store", {})
            if store.get("name"):
                SettingsModel.set_setting("store_name", store["name"])
            if store.get("phone"):
                SettingsModel.set_setting("store_phone", store["phone"])
            if store.get("gstin"):
                SettingsModel.set_setting("store_gstin", store["gstin"])
            return {"success": True, "data": res["data"]}
        return {"success": False, "error": res.get("error", "Failed to connect")}

    def sync_catalog(self, limit=200):
        """
        Generation 2 Revision-based Catalog Synchronization Protocol:
        Handles race-free full snapshots, incremental revision pagination with 200 ceiling,
        and fail-closed alias updates.
        """
        current_generation = int(SettingsModel.get_setting("pos_sync_generation", "0") or 0)
        current_sync_token = SettingsModel.get_setting("pos_sync_token", "0") or "0"

        total_upserted = 0
        total_removed = 0
        has_more = True
        iterations = 0

        while has_more and iterations < 2000:
            iterations += 1
            endpoint = f"/api/pos/catalog?generation={current_generation}&sinceRevision={current_sync_token}&limit={limit}"
            res = self._make_request(endpoint)
            if res.get("status") != 200:
                return {"success": False, "error": res.get("error", "Catalog sync request failed")}

            res_data = res.get("data", {})
            mode = res_data.get("mode", "incremental")
            server_gen = res_data.get("generation", 2)
            sync_token = str(res_data.get("syncToken", "0"))
            items = res_data.get("items", [])
            removed_ids = res_data.get("removedCloudIds", [])
            has_more = bool(res_data.get("hasMore", False))

            session = get_db()
            try:
                if mode == "full":
                    # Mandatory Post-Migration Full Sync Invariant:
                    # Purge SQLite tables completely, populate snapshot, commit, THEN save token.
                    session.execute(text("DELETE FROM product_code_aliases"))
                    session.execute(text("DELETE FROM products WHERE COALESCE(is_manual, 0) = 0"))

                    upsert_catalog_batch(session, items, is_full_purge=True)

                    session.commit()

                    # Atomic SQLite commit succeeded -> Persist new generation and syncToken
                    SettingsModel.set_setting("pos_sync_generation", str(server_gen))
                    SettingsModel.set_setting("pos_sync_token", sync_token)
                    current_generation = server_gen
                    current_sync_token = sync_token
                    total_upserted += len(items)
                    has_more = False  # Full sync returns complete state
                else:
                    # Incremental Batch Sync
                    upsert_catalog_batch(session, items, is_full_purge=False)
                    total_upserted += len(items)

                    if removed_ids:
                        session.query(Product).filter(Product.cloud_id.in_(removed_ids)).delete(synchronize_session=False)
                        session.query(ProductCodeAlias).filter(ProductCodeAlias.cloud_id.in_(removed_ids)).delete(synchronize_session=False)
                        total_removed += len(removed_ids)

                    session.commit()

                    # Persist advancing syncToken after successful commit
                    SettingsModel.set_setting("pos_sync_generation", str(server_gen))
                    SettingsModel.set_setting("pos_sync_token", sync_token)
                    if has_more and sync_token == current_sync_token and not items and not removed_ids:
                        has_more = False
                    current_sync_token = sync_token
            except Exception as e:
                session.rollback()
                return {"success": False, "error": f"SQLite sync error: {e}"}
            finally:
                session.close()

        today_str = datetime.now().strftime("%Y-%m-%d")
        time_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        SettingsModel.set_setting("last_catalog_sync_date", today_str)
        SettingsModel.set_setting("last_catalog_sync_time", time_str)

        return {
            "success": True,
            "upserted": total_upserted,
            "removed": total_removed,
            "generation": current_generation,
            "syncToken": current_sync_token,
        }

    def is_first_time_sync(self) -> bool:
        """Returns True if local products database has 0 products or has never been synced."""
        session = get_db()
        try:
            prod_count = session.query(Product).count()
            last_date = SettingsModel.get_setting("last_catalog_sync_date", "")
            return prod_count == 0 or not last_date
        finally:
            session.close()

    def is_daily_sync_needed(self) -> bool:
        """Returns True if local DB is empty or has not been synced today."""
        if self.is_first_time_sync():
            return True
        last_date = SettingsModel.get_setting("last_catalog_sync_date", "")
        today = datetime.now().strftime("%Y-%m-%d")
        return last_date != today

    def _flush_bill_sync_updates(self, updates):
        if not updates:
            return 0
        count = 0
        session = get_db()
        try:
            for bill_id, bill_version, cloud_order_id, local_bill_id in updates:
                # A newer local edit made during upload must remain pending.
                count += session.query(Bill).filter(
                    Bill.id == bill_id,
                    Bill.sync_version == bill_version,
                    Bill.status == 'PAID'
                ).update({
                    Bill.synced: 1,
                    Bill.cloud_order_id: cloud_order_id,
                    Bill.local_bill_id: local_bill_id,
                }, synchronize_session=False)
            session.commit()
            return count
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def _flush_customer_sync_updates(self, updates):
        if not updates:
            return 0
        count = 0
        session = get_db()
        try:
            for customer_id, cloud_id, version in updates:
                customer = session.get(Customer, customer_id)
                if customer:
                    customer.cloud_id = cloud_id
                    # A concurrent edit keeps a higher version pending for the next retry.
                    customer.synced_version = max(customer.synced_version or 0, version)
                    count += 1
            session.commit()
            return count
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def sync_pending_bills(self, batch_size=None):
        """Pushes locally completed offline bills to ToyPop Cloud using keyset chunking, eager loading, and fail-fast offline handling."""
        manual_res = self.sync_manual_items()
        if isinstance(manual_res, dict) and manual_res.get("offline"):
            return {
                "success": False,
                "synced_bills": 0,
                "pending": None,
                "errors": manual_res.get("errors", []),
                "offline": True,
            }

        cust_res = self.sync_pending_customers()
        if isinstance(cust_res, dict) and cust_res.get("offline"):
            return {
                "success": False,
                "synced_bills": 0,
                "pending": None,
                "errors": cust_res.get("errors", []),
                "offline": True,
            }

        pending_filter = (
            (Bill.synced == 0) | (Bill.synced == None),
            Bill.status == "PAID",
        )
        session = get_db()
        try:
            total_pending = session.query(Bill.id).filter(*pending_filter).count()
        except Exception as e:
            return {"success": False, "error": str(e)}
        finally:
            session.close()

        if total_pending == 0:
            return {"success": True, "count": 0, "synced_bills": 0, "pending": 0, "message": "No pending bills to sync"}

        synced_bills = 0
        errors = []
        offline = False
        last_bill_id = 0
        processed_count = 0
        CHUNK_SIZE = 100
        COMMIT_CHUNK = 25

        while True:
            remaining_limit = (batch_size - processed_count) if batch_size else CHUNK_SIZE
            if batch_size and remaining_limit <= 0:
                break
            fetch_limit = min(CHUNK_SIZE, remaining_limit) if batch_size else CHUNK_SIZE

            session = get_db()
            snapshots = []
            max_seen_id = last_bill_id
            try:
                unsynced = (
                    session.query(Bill)
                    .options(
                        joinedload(Bill.customer),
                        selectinload(Bill.items).joinedload(BillItem.product),
                    )
                    .filter(*pending_filter, Bill.id > last_bill_id)
                    .order_by(Bill.id.asc())
                    .limit(fetch_limit)
                    .all()
                )
                if not unsynced:
                    break

                for bill in unsynced:
                    max_seen_id = bill.id
                    processed_count += 1
                    bill_version = bill.sync_version or 1
                    if bill.customer and (
                        not bill.customer.cloud_id or
                        (bill.customer.synced_version or 0) < (bill.customer.sync_version or 1)
                    ):
                        errors.append(f"Bill {bill.bill_number}: customer is waiting to sync")
                        continue

                    try:
                        dt_str = str(bill.date_time).strip()
                        if "T" in dt_str:
                            base_dt = dt_str.split("+")[0].split("Z")[0]
                            billed_at_iso = f"{base_dt}+05:30"
                        else:
                            parsed_dt = datetime.strptime(dt_str, "%Y-%m-%d %H:%M:%S")
                            billed_at_iso = parsed_dt.strftime("%Y-%m-%dT%H:%M:%S+05:30")
                    except Exception:
                        billed_at_iso = datetime.now().strftime("%Y-%m-%dT%H:%M:%S+05:30")

                    items_payload = []
                    for bi in bill.items[:50]:
                        prod_cloud_id = bi.product.cloud_id if bi.product and bi.product.cloud_id else f"local_{bi.product_id}"
                        items_payload.append({
                            "productId": prod_cloud_id,
                            "isManual": bool(bi.product and bi.product.is_manual),
                            "name": bi.product_name,
                            "sku": bi.product.code if bi.product and bi.product.code else str(bi.product_id),
                            "barcode": bi.product.code if bi.product and bi.product.code else "",
                            "quantity": min(int(bi.quantity), 500),
                            "unitPricePaise": int(round(bi.price * 100)),
                            "mrpPaise": int(round(bi.price * 100)),
                            "discountPaise": int(round((bi.discount_amount or 0) * 100)),
                            "gstRateBps": getattr(bi.product, 'gst_rate_bps', 1800) if bi.product else 1800,
                            "hsnCode": (getattr(bi.product, 'hsn_code', None) or "") if bi.product else ""
                        })

                    method = (bill.payment_method or "Cash").lower()
                    clean_method = "cash" if "cash" in method else ("upi" if "upi" in method else "card")

                    payload = {
                        "localBillId": bill.local_bill_id or f"BILL-{bill.id}-{bill.bill_number}",
                        "revision": bill_version,
                        "billNumber": bill.bill_number,
                        "terminalId": self.terminal_id,
                        "billedAt": billed_at_iso,
                        "paymentMethod": clean_method,
                        "paymentStatus": "paid",
                        "customer": {
                            "localCustomerId": bill.customer.sync_id if bill.customer else None,
                            "name": bill.customer.name if bill.customer else "Walk-in Customer",
                            "phone": bill.customer.phone if bill.customer else None
                        },
                        "items": items_payload,
                        "subtotalPaise": int(round(bill.subtotal * 100)),
                        "discountPaise": int(round((bill.discount_amount or 0) * 100)),
                        "taxPaise": int(round((bill.tax_amount or 0) * 100)),
                        "totalPaise": int(round(bill.grand_total * 100)),
                        "notes": f"Synchronized from Terminal {self.terminal_id}"
                    }
                    snapshots.append((bill.id, bill.bill_number, bill_version, payload))
            except Exception as e:
                return {"success": False, "synced_bills": synced_bills, "error": str(e)}
            finally:
                session.close()

            last_bill_id = max_seen_id
            pending_updates = []
            try:
                for bill_id, bill_number, bill_version, payload in snapshots:
                    res = self._make_request("/api/pos/orders", method="POST", data=payload)
                    if res.get("status") in (200, 201) and res.get("data", {}).get("success"):
                        pending_updates.append((
                            bill_id,
                            bill_version,
                            res["data"].get("orderId"),
                            payload["localBillId"],
                        ))
                        if len(pending_updates) >= COMMIT_CHUNK:
                            synced_bills += self._flush_bill_sync_updates(pending_updates)
                            pending_updates.clear()
                    elif res.get("status") == 0:
                        err_msg = res.get("error", "Server unreachable")
                        errors.append(f"Bill {bill_number}: {err_msg}")
                        offline = True
                        break
                    else:
                        err_msg = res.get("error", "Unknown ingestion error")
                        errors.append(f"Bill {bill_number}: {err_msg}")

                if pending_updates:
                    synced_bills += self._flush_bill_sync_updates(pending_updates)
                    pending_updates.clear()
            except Exception as e:
                if pending_updates:
                    try:
                        synced_bills += self._flush_bill_sync_updates(pending_updates)
                    except Exception:
                        pass
                return {"success": False, "synced_bills": synced_bills, "error": str(e)}

            if offline or len(unsynced) < fetch_limit:
                break

        return {
            "success": len(errors) == 0,
            "synced_bills": synced_bills,
            "pending": max(0, total_pending - synced_bills),
            "errors": errors,
            "offline": offline,
        }

    def sync_pending_customers(self):
        """Upload durable customer snapshots in keyset chunks (O(chunk) memory)."""
        from uuid import uuid4
        synced = 0
        errors = []
        offline = False
        last_id = 0
        CHUNK_SIZE = 200
        COMMIT_CHUNK = 25

        while True:
            session = get_db()
            snapshots = []
            max_seen_id = last_id
            try:
                pending = (
                    session.query(Customer)
                    .filter(
                        (Customer.cloud_id == None) |
                        (Customer.synced_version < Customer.sync_version),
                        Customer.id > last_id
                    )
                    .order_by(Customer.id.asc())
                    .limit(CHUNK_SIZE)
                    .all()
                )
                if not pending:
                    break
                dirty_ids = False
                for customer in pending:
                    max_seen_id = customer.id
                    if not customer.sync_id:
                        customer.sync_id = f"pos_customer_{uuid4().hex}"
                        dirty_ids = True
                    snapshots.append({
                        'id': customer.id,
                        'localCustomerId': customer.sync_id,
                        'version': customer.sync_version or 1,
                        'name': customer.name,
                        'phone': customer.phone or '',
                        'address': customer.address or '',
                    })
                if dirty_ids:
                    session.commit()
            except Exception as exc:
                session.rollback()
                return {'success': False, 'error': str(exc)}
            finally:
                session.close()

            last_id = max_seen_id
            pending_updates = []
            for snapshot in snapshots:
                payload = {key: value for key, value in snapshot.items() if key != 'id'}
                response = self._make_request('/api/pos/customers', method='POST', data=payload)
                data = response.get('data', {})
                if response.get('status') in (200, 201) and data.get('success') and data.get('customerId'):
                    pending_updates.append((snapshot['id'], data['customerId'], snapshot['version']))
                    if len(pending_updates) >= COMMIT_CHUNK:
                        try:
                            synced += self._flush_customer_sync_updates(pending_updates)
                        except Exception as exc:
                            errors.append(str(exc))
                        pending_updates.clear()
                elif response.get('status') == 0:
                    errors.append(str(response.get('error', 'Server unreachable')))
                    offline = True
                    break
                else:
                    errors.append(str(response.get('error', 'Customer upload failed')))

            if pending_updates:
                try:
                    synced += self._flush_customer_sync_updates(pending_updates)
                except Exception as exc:
                    errors.append(str(exc))

            if offline or len(snapshots) < CHUNK_SIZE:
                break

        return {'success': not errors, 'synced': synced, 'errors': errors, 'offline': offline}

    def sync_manual_items(self):
        """Retry durable name-only uploads; the server makes retries idempotent."""
        session = get_db()
        try:
            pending = session.query(Product.id, Product.cloud_id, Product.name).filter(
                Product.is_manual == 1, Product.manual_synced == 0
            ).all()
        except Exception as exc:
            return {"success": False, "errors": [str(exc)]}
        finally:
            session.close()

        if not pending:
            return {"success": True, "errors": [], "offline": False}

        errors = []
        succeeded_ids = []
        offline = False
        for prod_id, cloud_id, name in pending:
            result = self._make_request("/api/pos/manual-items", method="POST", data={
                "localItemId": cloud_id, "name": name,
            })
            if result.get("status") in (200, 201):
                succeeded_ids.append(prod_id)
            elif result.get("status") == 0:
                errors.append(str(result.get("error", "Server unreachable")))
                offline = True
                break
            else:
                errors.append(str(result.get("error", "Upload failed")))

        if succeeded_ids:
            session = get_db()
            try:
                session.query(Product).filter(Product.id.in_(succeeded_ids)).update(
                    {Product.manual_synced: 1}, synchronize_session=False
                )
                session.commit()
            except Exception as exc:
                session.rollback()
                errors.append(str(exc))
            finally:
                session.close()

        return {"success": not errors, "errors": errors, "offline": offline}

    def full_sync(self):
        """Executes full catalog download and offline bill upload."""
        cat_res = self.sync_catalog()
        bill_res = self.sync_pending_bills()
        return {
            "success": cat_res.get("success", False) and bill_res.get("success", False),
            "catalog": cat_res,
            "bills": bill_res,
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        }


if HAS_PYQT:
    class SyncWorker(QThread):
        """Background QThread for non-blocking POS Cloud Synchronization."""
        progress = pyqtSignal(str)
        finished = pyqtSignal(dict)
        error = pyqtSignal(str)

        def __init__(self, mode="full", parent=None):
            super().__init__(parent)
            self.mode = mode
            self.client = ToyPopSyncClient()

        def run(self):
            try:
                self.progress.emit("Connecting to ToyPop Cloud...")
                if self.mode == "bootstrap":
                    res = self.client.bootstrap()
                elif self.mode == "catalog":
                    self.progress.emit("Downloading updated product catalog...")
                    res = self.client.sync_catalog()
                elif self.mode == "bills":
                    self.progress.emit("Uploading offline retail bills...")
                    res = self.client.sync_pending_bills(batch_size=50)
                elif self.mode == "bills_all":
                    self.progress.emit("Uploading all offline retail bills...")
                    res = self.client.sync_pending_bills(batch_size=None)
                elif self.mode == "manual":
                    items = self.client.sync_manual_items()
                    customers = self.client.sync_pending_customers()
                    res = {'success': items.get('success', False) and customers.get('success', False),
                           'items': items, 'customers': customers}
                else:
                    self.progress.emit("Synchronizing catalog & uploading bills...")
                    res = self.client.full_sync()

                if res.get("success"):
                    self.finished.emit(res)
                else:
                    self.error.emit(str(res.get("error", "Sync failed")))
            except Exception as e:
                self.error.emit(str(e))

    class CloudConnectionChecker(QThread):
        """Asynchronously probes ToyPop Cloud connectivity without freezing the UI."""
        status_checked = pyqtSignal(bool, dict)

        def __init__(self, client=None, parent=None):
            super().__init__(parent)
            self.client = client

        def run(self):
            try:
                c = self.client or ToyPopSyncClient()
                res = c.bootstrap()
                if res.get("success"):
                    self.status_checked.emit(True, res.get("data", {}))
                else:
                    self.status_checked.emit(False, {})
            except Exception:
                self.status_checked.emit(False, {})

    class DailyCatalogSyncWorker(QThread):
        """Background thread that automatically downloads/updates catalog if first time or daily update needed."""
        sync_started = pyqtSignal(str)
        sync_completed = pyqtSignal(bool, dict)

        def __init__(self, parent=None):
            super().__init__(parent)
            self.client = ToyPopSyncClient()

        def run(self):
            try:
                if not self.client.is_connected():
                    self.sync_completed.emit(False, {"skipped": True, "reason": "offline"})
                    return

                is_first = self.client.is_first_time_sync()
                is_daily = self.client.is_daily_sync_needed()

                if is_first:
                    self.sync_started.emit("First time setup: downloading product catalog from ToyPop Cloud...")
                    res = self.client.sync_catalog(limit=200)
                    res["is_first_time"] = True
                    self.sync_completed.emit(res.get("success", False), res)
                elif is_daily:
                    self.sync_started.emit("Daily update: synchronizing product catalog with ToyPop Cloud...")
                    res = self.client.sync_catalog(limit=200)
                    res["is_daily"] = True
                    self.sync_completed.emit(res.get("success", False), res)
                else:
                    self.sync_completed.emit(False, {"skipped": True, "reason": "already_synced_today"})
            except Exception as e:
                self.sync_completed.emit(False, {"error": str(e)})
