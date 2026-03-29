import xmlrpc.client

url = "http://localhost:8069"  # change if using cloud
db = "your_db"
username = "your_email"
password = "your_api_key"

common = xmlrpc.client.ServerProxy(f"{url}/xmlrpc/2/common")
uid = common.authenticate(db, username, password, {})

print("UID:", uid)

if not uid:
    print("❌ Authentication failed")
    exit()

models = xmlrpc.client.ServerProxy(f"{url}/xmlrpc/2/object")

partners = models.execute_kw(
    db, uid, password,
    'res.partner', 'search_read',
    [[]],
    {'fields': ['name', 'email'], 'limit': 5}
)

print("✅ Data:", partners)