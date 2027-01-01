from app.db import get_db
from app.orm_models import Product, Customer, Bill, BillItem, Setting, ProductCodeAlias
from sqlalchemy import or_, text
from sqlalchemy.orm import joinedload
from datetime import datetime

class ProductModel:
    @staticmethod
    def add_manual_product(name):
        """Persist a name-only item without requiring catalog details."""
        from uuid import uuid4
        name = name.strip()
        if not name or len(name) > 255:
            raise ValueError("Item name must contain 1 to 255 characters.")
        session = get_db()
        try:
            existing = session.query(Product).filter(
                Product.is_manual == 1, Product.name.collate('NOCASE') == name
            ).first()
            if existing:
                return existing.to_dict()
            identifier = f"manual_{uuid4().hex}"
            product = Product(name=name, code=identifier, cloud_id=identifier,
                              base_unit="pc", price_per_unit=0, category="Manual",
                              gst_rate_bps=0, is_manual=1, manual_synced=0)
            session.add(product)
            session.commit()
            return product.to_dict()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @staticmethod
    def add_product(name, code, base_unit, price, category="General", image_url=None):
        session = get_db()
        try:
            product = Product(name=name, code=code, base_unit=base_unit, price_per_unit=price, category=category, image_url=image_url)
            session.add(product)
            session.commit()
            return product.id
        finally:
            session.close()

    @staticmethod
    def get_all_products():
        session = get_db()
        try:
            rows = session.execute(text(
                "SELECT id, name, code, base_unit, price_per_unit, category, cloud_id, "
                "stock_qty, gst_rate_bps, hsn_code, image_url, is_manual FROM products"
            )).fetchall()
            alias_map = {}
            try:
                alias_rows = session.execute(text("SELECT cloud_id, code FROM product_code_aliases")).fetchall()
                for cid, c in alias_rows:
                    alias_map.setdefault(cid, []).append(c)
            except Exception:
                pass
            res = []
            for r in rows:
                cat = r[5]
                cats = [c.strip() for c in (cat or '').split(',') if c.strip()]
                cid = r[6]
                res.append({
                    'id': r[0],
                    'name': r[1],
                    'code': r[2],
                    'base_unit': r[3],
                    'price_per_unit': r[4],
                    'category': cat,
                    'categories': cats,
                    'cloud_id': cid,
                    'stock_qty': r[7],
                    'gst_rate_bps': r[8],
                    'hsn_code': r[9],
                    'image_url': r[10],
                    'is_manual': bool(r[11]),
                    'aliases': alias_map.get(cid, []) if cid else [],
                })
            return res
        finally:
            session.close()

    @staticmethod
    def search_products_paginated(query="", limit=200, offset=0):
        """Paginated SQL product search for scalable UI tables."""
        session = get_db()
        try:
            q = (query or "").strip()
            base = session.query(Product)
            if q:
                like_q = f"%{q}%"
                base = base.filter(
                    or_(
                        Product.name.like(like_q),
                        Product.code.like(like_q),
                        Product.category.like(like_q),
                    )
                )
            total = base.count()
            rows = base.order_by(Product.id.desc()).limit(limit).offset(offset).all()
            return [p.to_dict() for p in rows], total
        finally:
            session.close()

    @staticmethod
    def get_product_by_code_or_alias(code):
        session = get_db()
        try:
            clean_code = str(code or "").strip()
            if not clean_code:
                return None
            norm_code = clean_code.upper()
            prod = session.query(Product).filter(
                Product.code.collate('NOCASE') == clean_code
            ).first()
            if prod:
                return prod.to_dict()

            try:
                row = session.execute(
                    text("SELECT p.* FROM products p JOIN product_code_aliases a ON a.cloud_id = p.cloud_id WHERE a.code = :code LIMIT 1"),
                    {"code": norm_code}
                ).mappings().first()
                if row:
                    return dict(row)
            except Exception:
                pass

            return None
        finally:
            session.close()

    @staticmethod
    def search_products(query, limit=100):
        session = get_db()
        try:
            products = session.query(Product).filter(
                or_(
                    Product.name.like(f'%{query}%'),
                    Product.code.like(f'%{query}%'),
                    Product.category.like(f'%{query}%')
                )
            ).limit(limit).all()
            return [p.to_dict() for p in products]
        finally:
            session.close()

    @staticmethod
    def update_product(product_id, name, code, base_unit, price, category, image_url=None):
        session = get_db()
        try:
            product = session.get(Product, product_id)
            if product:
                product.name = name
                product.code = code
                product.base_unit = base_unit
                product.price_per_unit = price
                product.category = category
                if image_url is not None:
                    product.image_url = image_url
                session.commit()
        finally:
            session.close()

    @staticmethod
    def delete_product(product_id):
        session = get_db()
        try:
            product = session.get(Product, product_id)
            if product:
                session.delete(product)
                session.commit()
        finally:
            session.close()

class CustomerModel:
    @staticmethod
    def add_customer(name, phone, address):
        session = get_db()
        try:
            customer = Customer(name=name.strip(), phone=phone.strip(), address=(address or '').strip())
            session.add(customer)
            session.commit()
            return customer.id
        except Exception:
            session.rollback()
            return None
        finally:
            session.close()

    @staticmethod
    def get_all_customers():
        session = get_db()
        try:
            customers = session.query(Customer).all()
            return [c.to_dict() for c in customers]
        finally:
            session.close()

    @staticmethod
    def get_customer_by_id(customer_id):
        session = get_db()
        try:
            customer = session.get(Customer, customer_id)
            return customer.to_dict() if customer else None
        finally:
            session.close()

    @staticmethod
    def get_customer_by_phone(phone):
        session = get_db()
        try:
            customer = session.query(Customer).filter(Customer.phone == str(phone).strip()).first()
            return customer.to_dict() if customer else None
        finally:
            session.close()

    @staticmethod
    def search_customer(query, limit=25):
        session = get_db()
        try:
            q = (query or "").strip()
            if not q:
                return []
            customers = session.query(Customer).filter(
                or_(Customer.name.like(f'%{q}%'), Customer.phone.like(f'%{q}%'))
            ).limit(limit).all()
            return [c.to_dict() for c in customers]
        finally:
            session.close()

    @staticmethod
    def search_customers_paginated(query="", limit=200, offset=0):
        """Paginated SQL customer search for scalable UI tables."""
        session = get_db()
        try:
            q = (query or "").strip()
            base = session.query(Customer)
            if q:
                base = base.filter(
                    or_(Customer.name.like(f'%{q}%'), Customer.phone.like(f'%{q}%'))
                )
            total = base.count()
            rows = base.order_by(Customer.id.desc()).limit(limit).offset(offset).all()
            return [c.to_dict() for c in rows], total
        finally:
            session.close()

    @staticmethod
    def update_customer(customer_id, name, phone, address):
        session = get_db()
        try:
            customer = session.get(Customer, customer_id)
            if customer:
                customer.name = name
                customer.phone = phone
                customer.address = address
                customer.sync_version = (customer.sync_version or 1) + 1
                session.commit()
                return True
            return False
        except Exception:
            session.rollback()
            return False
        finally:
            session.close()

    @staticmethod
    def delete_customer(customer_id):
        session = get_db()
        try:
            customer = session.get(Customer, customer_id)
            if customer:
                session.delete(customer)
                session.commit()
                return True
            return False
        except Exception:
            session.rollback()
            return False
        finally:
            session.close()

class BillModel:
    @staticmethod
    def create_bill(bill_data, items):
        session = get_db()
        try:
            bill = Bill(
                bill_number=bill_data['bill_number'],
                customer_id=bill_data.get('customer_id'),
                date_time=bill_data['date_time'],
                subtotal=bill_data['subtotal'],
                tax_percent=bill_data.get('tax_percent', 0),
                tax_amount=bill_data.get('tax_amount', 0),
                discount_amount=bill_data.get('discount_amount', 0),
                grand_total=bill_data['grand_total'],
                payment_method=bill_data['payment_method']
            )
            session.add(bill)
            session.flush() # Get ID

            for item in items:
                bill_item = BillItem(
                    bill_id=bill.id,
                    product_id=item['product_id'],
                    product_name=item['product_name'],
                    quantity=item['quantity'],
                    unit=item['unit'],
                    price=item['price'],
                    discount_amount=item.get('discount_amount', 0),
                    total=item['total']
                )
                session.add(bill_item)
            
            session.commit()
            return bill.id
        except Exception as e:
            session.rollback()
            raise e
        finally:
            session.close()

    @staticmethod
    def get_bill_by_id(bill_id):
        session = get_db()
        try:
            bill = (
                session.query(Bill)
                .options(joinedload(Bill.customer))
                .filter(Bill.id == bill_id)
                .first()
            )
            return bill.to_dict() if bill else None
        finally:
            session.close()

    @staticmethod
    def get_bill_by_number(bill_number):
        session = get_db()
        try:
            bill = (
                session.query(Bill)
                .options(joinedload(Bill.customer))
                .filter(Bill.bill_number == bill_number)
                .first()
            )
            return bill.to_dict() if bill else None
        finally:
            session.close()

    @staticmethod
    def update_bill(bill_id, bill_data, items):
        session = get_db()
        try:
            bill = session.get(Bill, bill_id)
            if not bill:
                raise ValueError(f"Bill #{bill_id} not found")
            bill.customer_id = bill_data.get('customer_id')
            bill.subtotal = bill_data['subtotal']
            bill.tax_percent = bill_data.get('tax_percent', 0)
            bill.tax_amount = bill_data.get('tax_amount', 0)
            bill.discount_amount = bill_data.get('discount_amount', 0)
            bill.grand_total = bill_data['grand_total']
            if bill_data.get('payment_method'):
                bill.payment_method = bill_data['payment_method']
            # Editing a sale keeps its original date and durable cloud identity.
            bill.sync_version = (bill.sync_version or 1) + 1
            bill.synced = 0

            # Delete old items and insert updated items
            session.query(BillItem).filter(BillItem.bill_id == bill_id).delete()
            for item in items:
                bill_item = BillItem(
                    bill_id=bill.id,
                    product_id=item['product_id'],
                    product_name=item['product_name'],
                    quantity=item['quantity'],
                    unit=item['unit'],
                    price=item['price'],
                    discount_amount=item.get('discount_amount', 0),
                    total=item['total']
                )
                session.add(bill_item)

            session.commit()
            return bill.id
        except Exception as e:
            session.rollback()
            raise e
        finally:
            session.close()

    @staticmethod
    def get_recent_bills(limit=10):
        session = get_db()
        try:
            bills = (
                session.query(Bill)
                .options(joinedload(Bill.customer))
                .order_by(Bill.id.desc())
                .limit(limit)
                .all()
            )
            return [b.to_dict() for b in bills]
        finally:
            session.close()

    @staticmethod
    def delete_all_bills():
        session = get_db()
        try:
            session.query(BillItem).delete()
            session.query(Bill).delete()
            session.commit()
        finally:
            session.close()

    @staticmethod
    def get_debt_bills():
        """Get all unpaid debt bills with customer info"""
        session = get_db()
        try:
            bills = (
                session.query(Bill)
                .options(joinedload(Bill.customer))
                .filter(
                    Bill.payment_method == 'Debt',
                    Bill.status != 'PAID'
                )
                .order_by(Bill.id.desc())
                .all()
            )
            return [b.to_dict() for b in bills]
        finally:
            session.close()

    @staticmethod
    def get_debt_by_customer():
        """Get total debt grouped by customer"""
        session = get_db()
        try:
            from sqlalchemy import func
            results = session.query(
                Customer.id,
                Customer.name,
                Customer.phone,
                func.sum(Bill.grand_total).label('total_debt'),
                func.count(Bill.id).label('bill_count')
            ).join(Customer, Bill.customer_id == Customer.id).filter(
                Bill.payment_method == 'Debt',
                Bill.status != 'PAID'
            ).group_by(Customer.id, Customer.name, Customer.phone).all()
            
            return [{
                'customer_id': r.id,
                'customer_name': r.name,
                'customer_phone': r.phone,
                'total_debt': r.total_debt,
                'bill_count': r.bill_count
            } for r in results]
        finally:
            session.close()

    @staticmethod
    def mark_bill_as_paid(bill_id):
        """Mark a debt bill as paid"""
        session = get_db()
        try:
            bill = session.get(Bill, bill_id)
            if bill:
                bill.status = 'PAID'
                session.commit()
                return True
            return False
        except Exception:
            session.rollback()
            return False
        finally:
            session.close()

    @staticmethod
    def mark_bills_as_paid(bill_ids):
        """Mark multiple debt bills as paid in a single transaction."""
        if not bill_ids:
            return True
        session = get_db()
        try:
            session.query(Bill).filter(Bill.id.in_(bill_ids)).update(
                {Bill.status: 'PAID'}, synchronize_session=False
            )
            session.commit()
            return True
        except Exception:
            session.rollback()
            return False
        finally:
            session.close()

    @staticmethod
    def get_customer_debt_bills(customer_id):
        """Get all debt bills for a specific customer"""
        session = get_db()
        try:
            bills = (
                session.query(Bill)
                .options(joinedload(Bill.customer))
                .filter(
                    Bill.customer_id == customer_id,
                    Bill.payment_method == 'Debt',
                    Bill.status != 'PAID'
                )
                .order_by(Bill.id.desc())
                .all()
            )
            return [b.to_dict() for b in bills]
        finally:
            session.close()

    @staticmethod
    def get_sales_trends(days=30):
        """Get daily sales sum for the last N days"""
        session = get_db()
        try:
            from sqlalchemy import func
            from datetime import datetime, timedelta
            
            # Calculate start date
            start_date = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
            
            # SQLite specific: substr(date_time, 1, 10) extracts YYYY-MM-DD
            results = session.query(
                func.substr(Bill.date_time, 1, 10).label('date'),
                func.sum(Bill.grand_total).label('total')
            ).filter(
                Bill.date_time >= start_date,
                Bill.status == 'PAID'
            ).group_by(
                func.substr(Bill.date_time, 1, 10)
            ).all()
            
            return {r.date: r.total for r in results}
        finally:
            session.close()

    @staticmethod
    def get_top_selling_products(limit=5, days=None):
        """Get top selling products by quantity (optionally bounded to recent N days)."""
        session = get_db()
        try:
            from sqlalchemy import func, desc
            from datetime import datetime, timedelta
            q = session.query(
                BillItem.product_name,
                func.sum(BillItem.quantity).label('total_qty')
            ).join(Bill).filter(Bill.status == 'PAID')
            if days is not None:
                start_date = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
                q = q.filter(Bill.date_time >= start_date)
            results = q.group_by(
                BillItem.product_name
            ).order_by(
                desc('total_qty')
            ).limit(limit).all()
            
            return [{'name': r.product_name, 'qty': r.total_qty} for r in results]
        finally:
            session.close()

    @staticmethod
    def get_payment_method_stats(days=None):
        """Get distribution of payment methods (optionally bounded to recent N days)."""
        session = get_db()
        try:
            from sqlalchemy import func
            from datetime import datetime, timedelta
            q = session.query(
                Bill.payment_method,
                func.count(Bill.id).label('count'),
                func.sum(Bill.grand_total).label('total')
            ).filter(Bill.status == 'PAID')
            if days is not None:
                start_date = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
                q = q.filter(Bill.date_time >= start_date)
            results = q.group_by(Bill.payment_method).all()
            
            return [{'method': r.payment_method or 'Unknown', 'count': r.count, 'total': r.total} for r in results]
        finally:
            session.close()

    @staticmethod
    def get_report_summary(start_ts, end_ts):
        """Fast SQL summary (count, total_sales) for a date range."""
        session = get_db()
        try:
            from sqlalchemy import func
            row = session.query(
                func.count(Bill.id),
                func.coalesce(func.sum(Bill.grand_total), 0.0)
            ).filter(Bill.date_time.between(start_ts, end_ts)).one()
            return int(row[0] or 0), float(row[1] or 0.0)
        finally:
            session.close()

    @staticmethod
    def get_report_bills_paginated(start_ts, end_ts, limit=500, offset=0):
        """Lightweight paginated report query without building heavy ORM objects."""
        session = get_db()
        try:
            rows = (
                session.query(
                    Bill.date_time,
                    Bill.bill_number,
                    Customer.name,
                    Bill.payment_method,
                    Bill.grand_total,
                )
                .outerjoin(Customer, Bill.customer_id == Customer.id)
                .filter(Bill.date_time.between(start_ts, end_ts))
                .order_by(Bill.date_time.desc(), Bill.id.desc())
                .limit(limit)
                .offset(offset)
                .all()
            )
            return [{
                'date_time': r[0],
                'bill_number': r[1],
                'customer_name': r[2] or 'Walk-in',
                'payment_method': r[3] or '',
                'grand_total': float(r[4] or 0.0),
            } for r in rows]
        finally:
            session.close()

    @staticmethod
    def get_report_bills_for_export(start_ts, end_ts):
        """Lightweight tuple projection for Excel export across large date ranges."""
        session = get_db()
        try:
            rows = (
                session.query(
                    Bill.date_time,
                    Bill.bill_number,
                    Customer.name,
                    Bill.payment_method,
                    Bill.grand_total,
                )
                .outerjoin(Customer, Bill.customer_id == Customer.id)
                .filter(Bill.date_time.between(start_ts, end_ts))
                .order_by(Bill.date_time.desc(), Bill.id.desc())
                .all()
            )
            return [{
                'date_time': r[0],
                'bill_number': r[1],
                'customer_name': r[2] or 'Walk-in',
                'payment_method': r[3] or '',
                'grand_total': float(r[4] or 0.0),
            } for r in rows]
        finally:
            session.close()

    @staticmethod
    def hold_bill(bill_data, items):
        """Save bill with status 'HELD'"""
        session = get_db()
        try:
            bill = Bill(
                bill_number=bill_data['bill_number'],
                customer_id=bill_data.get('customer_id'),
                date_time=bill_data['date_time'],
                subtotal=bill_data['subtotal'],
                tax_percent=bill_data.get('tax_percent', 0),
                tax_amount=bill_data.get('tax_amount', 0),
                discount_amount=bill_data.get('discount_amount', 0),
                grand_total=bill_data['grand_total'],
                payment_method='Held',
                status='HELD'
            )
            session.add(bill)
            session.flush()

            for item in items:
                bill_item = BillItem(
                    bill_id=bill.id,
                    product_id=item['product_id'],
                    product_name=item['product_name'],
                    quantity=item['quantity'],
                    unit=item['unit'],
                    price=item['price'],
                    discount_amount=item.get('discount_amount', 0),
                    total=item['total']
                )
                session.add(bill_item)
            
            session.commit()
            return bill.id
        except Exception as e:
            session.rollback()
            raise e
        finally:
            session.close()

    @staticmethod
    def get_held_bills():
        """Get all held bills"""
        session = get_db()
        try:
            bills = (
                session.query(Bill)
                .options(joinedload(Bill.customer))
                .filter(Bill.status == 'HELD')
                .all()
            )
            # Eager load customer to prevent N+1 queries; items load when resuming
            return [b.to_dict() for b in bills]
        finally:
            session.close()

    @staticmethod
    def get_bill_items(bill_id):
        """Get items for a specific bill"""
        session = get_db()
        try:
            items = session.query(BillItem).filter(BillItem.bill_id == bill_id).all()
            return [{
                'product_id': i.product_id,
                'product_name': i.product_name,
                'quantity': i.quantity,
                'unit': i.unit,
                'price': i.price,
                'discount_amount': i.discount_amount or 0,
                'total': i.total
            } for i in items]
        finally:
            session.close()

    @staticmethod
    def delete_bill(bill_id):
        """Delete a bill (used when resuming a held bill)"""
        session = get_db()
        try:
            bill = session.get(Bill, bill_id)
            if bill:
                session.delete(bill) # Cascade should delete items
                session.commit()
                return True
            return False
        except Exception:
            session.rollback()
            return False
        finally:
            session.close()

class SettingsModel:
    @staticmethod
    def get_setting(key, default=None):
        session = get_db()
        try:
            setting = session.query(Setting).filter_by(key=key).first()
            return setting.value if setting else default
        finally:
            session.close()

    @staticmethod
    def set_setting(key, value):
        session = get_db()
        try:
            setting = session.query(Setting).filter_by(key=key).first()
            if setting:
                setting.value = value
            else:
                setting = Setting(key=key, value=value)
                session.add(setting)
            session.commit()
        finally:
            session.close()
