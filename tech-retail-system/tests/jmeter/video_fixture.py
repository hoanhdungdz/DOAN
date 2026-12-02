"""Disposable MySQL tables for local, write-heavy JMeter tests. No app changes."""
import argparse
import copy
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'be'))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')


def boot():
    import django
    django.setup()


def snapshot():
    from django.apps import apps
    result = {}
    for model in apps.get_models():
        rows = list(model.objects.order_by('pk').values())
        result[model._meta.label] = {
            'count': len(rows),
            'sha256': hashlib.sha256(json.dumps(rows, default=str, sort_keys=True).encode()).hexdigest(),
        }
    return result


def remap(metadata):
    from django.apps import apps
    for model in apps.get_models(include_auto_created=True):
        model._meta.db_table = metadata['tables'][model._meta.label]['isolated']
        model._meta.constraints = copy.deepcopy(model._meta.constraints)
        model._meta.indexes = copy.deepcopy(model._meta.indexes)
        for item in model._meta.constraints + model._meta.indexes:
            original = item.name
            item.name = (metadata['prefix'] + original)[:21] + hashlib.sha256(original.encode()).hexdigest()[:8]
        model._meta._expire_cache()
        for field in model._meta.local_fields:
            # Baseline reads can cache a Col carrying the old SQL alias.
            field.__dict__.pop('cached_col', None)


def guard_queries(metadata):
    """Fail closed if the local test server attempts to query a real app table."""
    from django.db import connections
    from django.db.backends.signals import connection_created
    originals = {v['original'] for v in metadata['tables'].values()}
    pattern = re.compile(r'(?<![A-Za-z0-9_])(?:' + '|'.join(re.escape(t) for t in sorted(originals, key=len, reverse=True)) + r')(?![A-Za-z0-9_])')

    def reject_original(execute, sql, params, many, context):
        if pattern.search(sql):
            raise RuntimeError('Isolated load test attempted to access an original application table')
        return execute(sql, params, many, context)

    def install(sender, connection, **kwargs):
        connection.execute_wrappers.append(reject_original)

    connection_created.connect(install, weak=False, dispatch_uid='jmeter-video-isolation')
    for connection in connections.all():
        if connection.connection is not None:
            connection.execute_wrappers.append(reject_original)


def setup(run, count):
    from django.apps import apps
    from django.db import connection
    from django.contrib.auth.hashers import make_password
    from django.contrib.sessions.backends.db import SessionStore
    from django.contrib.sessions.models import Session
    from django.middleware.csrf import _get_new_csrf_string, _mask_cipher_secret
    from django.utils import timezone
    from datetime import timedelta
    assert not (run / 'manifest.json').exists(), 'Do not overwrite an existing cleanup manifest'
    prefix = 'jl' + secrets.token_hex(3) + '_'
    metadata = {'prefix': prefix, 'database': connection.settings_dict['NAME'], 'users': count,
                'baseline': snapshot(), 'tables': {
                    m._meta.label: {'original': m._meta.db_table, 'isolated': prefix + m._meta.db_table}
                    for m in apps.get_models(include_auto_created=True)}}
    assert all(len(v['isolated']) <= 64 for v in metadata['tables'].values())
    (run / 'manifest.json').write_text(json.dumps(metadata, indent=2))
    remap(metadata)
    # All foreign keys remain within the remapped model set. No migrations of
    # the original schema or copying of real user/payment data are performed.
    with connection.schema_editor() as schema:
        for model in apps.get_models():
            schema.create_model(model)
    labels = ['products.Category', 'products.Brand', 'stores.Store', 'stores.Warehouse',
              'products.Product', 'products.ProductVariant', 'products.ProductImage',
              'products.SpecificationDefinition', 'products.ProductSpecification',
              'inventory.InventoryBalance']
    quote = connection.ops.quote_name
    with connection.cursor() as cursor:
        cursor.execute('SET FOREIGN_KEY_CHECKS=0')
        try:
            for label in labels:
                table = metadata['tables'][label]
                columns = ','.join(quote(field.column) for field in apps.get_model(label)._meta.local_concrete_fields)
                cursor.execute(f"INSERT INTO {quote(table['isolated'])} ({columns}) SELECT {columns} FROM {quote(table['original'])}")
        finally:
            cursor.execute('SET FOREIGN_KEY_CHECKS=1')
    guard_queries(metadata)
    User = apps.get_model('accounts.User')
    Customer = apps.get_model('customers.Customer')
    Variant = apps.get_model('products.ProductVariant')
    Warehouse = apps.get_model('stores.Warehouse')
    Balance = apps.get_model('inventory.InventoryBalance')
    Cart = apps.get_model('orders.Cart')
    CartItem = apps.get_model('orders.CartItem')
    variants = list(Variant.objects.filter(is_active=True, product__is_active=True,
                    product__category__is_active=True, product__brand__is_active=True, price__gt=0).order_by('pk')[:2])
    warehouse = Warehouse.objects.filter(is_active=True, store__is_active=True).order_by('pk').first()
    assert len(variants) == 2 and warehouse
    for variant in variants:
        Balance.objects.update_or_create(warehouse=warehouse, variant=variant,
                                         defaults={'on_hand': count + 100, 'reserved': 0})
    password = secrets.token_urlsafe(24)
    encoded = make_password(password)
    User.objects.bulk_create([User(email=f'load{i:04d}@example.test', full_name=f'JMeter {i:04d}',
                              password=encoded, is_active=True) for i in range(1, count+1)])
    users = list(User.objects.order_by('pk'))
    Customer.objects.bulk_create([Customer(user_id=u.pk, name=u.full_name, email=u.email) for u in users])
    customers = dict(Customer.objects.values_list('user_id', 'pk'))
    Cart.objects.bulk_create([Cart(user_id=u.pk) for u in users])
    carts = dict(Cart.objects.values_list('user_id', 'pk'))
    CartItem.objects.bulk_create([CartItem(cart_id=carts[u.pk], variant_id=v.pk, quantity=1) for u in users for v in variants])
    sessions = []
    rows = []
    for i, user in enumerate(users, 1):
        session_key = secrets.token_hex(16)
        data = {'_auth_user_id': str(user.pk), '_auth_user_backend': 'django.contrib.auth.backends.ModelBackend',
                '_auth_user_hash': user.get_session_auth_hash()}
        sessions.append(Session(session_key=session_key, session_data=SessionStore().encode(data),
                                expire_date=timezone.now()+timedelta(hours=2)))
        csrf = _get_new_csrf_string()
        rows.append([i, user.email, password, f'198.18.{(i-1)//250}.{(i-1)%250+1}',
                     csrf, _mask_cipher_secret(csrf), session_key, secrets.token_hex(12),
                     warehouse.pk, variants[0].pk, variants[1].pk,
                     str(sum(v.price for v in variants)), customers[user.pk]])
    Session.objects.bulk_create(sessions)
    with (run / 'users.csv').open('w', encoding='utf-8', newline='') as f:
        csv.writer(f).writerows(rows)
    metadata.update(warehouse=warehouse.pk, variants=[v.pk for v in variants],
                    opening_on_hand=count+100, customer_count=Customer.objects.count())
    (run / 'manifest.json').write_text(json.dumps(metadata, indent=2))
    print(json.dumps({'isolated_tables': len(metadata['tables']), 'test_users': len(users),
                      'stock_per_selected_variant': count+100, 'prefix': prefix}))


def verify(run, metadata):
    from django.apps import apps
    from django.db.models import Sum
    Order = apps.get_model('orders.Order')
    Item = apps.get_model('orders.OrderItem')
    Record = apps.get_model('common.IdempotencyRecord')
    Balance = apps.get_model('inventory.InventoryBalance')
    Reservation = apps.get_model('inventory.InventoryReservation')
    # The run tag excludes the small schema/endpoint smoke checks.
    ids = list(Record.objects.filter(key__startswith='video-').exclude(order_id=None).values_list('order_id', flat=True))
    orders = list(Order.objects.filter(pk__in=ids).values('id', 'customer_id', 'status', 'grand_total','payment_status'))
    counts = dict(Item.objects.filter(order_id__in=ids).values('order_id').annotate(n=__import__('django.db.models',fromlist=['Count']).Count('id')).values_list('order_id', 'n'))
    balances = []
    for variant in metadata['variants']:
        balance = Balance.objects.get(warehouse_id=metadata['warehouse'], variant_id=variant)
        reserved = Reservation.objects.filter(balance=balance, status='ACTIVE').aggregate(total=Sum('quantity'))['total'] or 0
        balances.append({'variant': variant, 'on_hand': balance.on_hand, 'reserved': balance.reserved,
                         'active_reservation_quantity': reserved, 'valid': balance.on_hand==metadata['opening_on_hand'] and balance.on_hand>=balance.reserved and balance.reserved==reserved})
    expected_total = sum(apps.get_model('products.ProductVariant').objects.filter(pk__in=metadata['variants']).values_list('price',flat=True))
    result = {'main_orders': len(orders), 'distinct_customers': len({o['customer_id'] for o in orders}),
              'two_items_per_main_order': all(counts.get(o['id'])==2 for o in orders),
              'all_main_orders_pending': all(o['status']=='PENDING' for o in orders),
              'all_main_orders_unpaid': all(o['payment_status']=='UNPAID' for o in orders),
              'all_main_totals_correct': all(o['grand_total']==expected_total for o in orders),
              'balances': balances,
              'orders': [{'id':o['id'],'customer_id':o['customer_id']} for o in orders]}
    (run / 'database-results.json').write_text(json.dumps(result, indent=2))
    print(json.dumps({k:v for k,v in result.items() if k!='orders'}))


def cleanup(run, metadata):
    from django.db import connection
    assert connection.settings_dict['NAME'] == metadata['database']
    assert re.fullmatch(r'jl[0-9a-f]{6}_', metadata['prefix'])
    expected = {v['isolated'] for v in metadata['tables'].values()}
    existing = set(connection.introspection.table_names())
    targets = sorted(expected & existing)
    assert all(t.startswith(metadata['prefix']) and t not in {v['original'] for v in metadata['tables'].values()} for t in targets)
    quote = connection.ops.quote_name
    with connection.cursor() as cursor:
        cursor.execute('SET FOREIGN_KEY_CHECKS=0')
        try:
            for table in targets:
                cursor.execute('DROP TABLE ' + quote(table))
        finally:
            cursor.execute('SET FOREIGN_KEY_CHECKS=1')
    result = {'dropped_isolated_tables': len(targets), 'remaining_isolated_tables':
              sorted(t for t in connection.introspection.table_names() if t.startswith(metadata['prefix'])),
              'original_data_unchanged': snapshot() == metadata['baseline']}
    (run / 'cleanup-results.json').write_text(json.dumps(result, indent=2))
    (run / 'users.csv').unlink(missing_ok=True)
    print(json.dumps(result))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['setup','serve','verify','cleanup'])
    parser.add_argument('--run-dir', required=True)
    parser.add_argument('--users', type=int, default=1000)
    parser.add_argument('--port', type=int, default=8002)
    parser.add_argument('--server', choices=['development','waitress'], default='development')
    args=parser.parse_args()
    run=Path(args.run_dir).resolve()
    assert run.is_relative_to(ROOT / '.runtime/jmeter'), 'Use a run directory under .runtime/jmeter'
    run.mkdir(parents=True, exist_ok=True)
    if args.action=='serve' and args.server=='waitress':
        os.environ.setdefault('DJANGO_DEBUG','false')
        os.environ.setdefault('DB_CONN_MAX_AGE','60')
    boot()
    if args.action == 'setup':
        setup(run,args.users)
    else:
        metadata=json.loads((run/'manifest.json').read_text())
        if args.action == 'cleanup':
            cleanup(run,metadata)
        else:
            remap(metadata);guard_queries(metadata)
            if args.action == 'verify':verify(run,metadata)
            elif args.server=='waitress':
                from django.core.wsgi import get_wsgi_application
                from common.server import serve_application
                print('Isolated Waitress API on port '+str(args.port),flush=True)
                serve_application(get_wsgi_application(), port=args.port,simulate_client_ips=True)
            else:
                from django.core.management import execute_from_command_line
                execute_from_command_line(['manage.py','runserver',f'127.0.0.1:{args.port}','--noreload'])
