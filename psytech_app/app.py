from flask import Flask, render_template, redirect, url_for, request, flash, send_file
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime
import pdfkit, os, json

app = Flask(__name__)
app.config.from_object('config.Config')
db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = 'login'

# ---------------- MODELS ----------------
class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(100), unique=True)
    password_hash = db.Column(db.String(200))
    role = db.Column(db.String(20), default='user')  # admin or user

    def set_password(self, p):
        self.password_hash = generate_password_hash(p)

    def check_password(self, p):
        return check_password_hash(self.password_hash, p)

class Category(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), unique=True)
    products = db.relationship('Product', backref='category', lazy=True)

class Product(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100))
    price = db.Column(db.Float)
    quantity = db.Column(db.Integer)
    category_id = db.Column(db.Integer, db.ForeignKey('category.id'))

class Sale(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    items = db.Column(db.Text)
    total = db.Column(db.Float)
    date = db.Column(db.DateTime, default=datetime.utcnow)

@login_manager.user_loader
def load_user(uid):
    return User.query.get(int(uid))

# ---------------- ROUTES ----------------
@app.route('/login', methods=['GET','POST'])
def login():
    if request.method=='POST':
        u = request.form['username']
        p = request.form['password']
        user = User.query.filter_by(username=u).first()
        if user and user.check_password(p):
            login_user(user)
            return redirect(url_for('dashboard') if user.role=='admin' else url_for('user_shop'))
        flash("Invalid login")
    return render_template('login.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('login'))

# Admin Dashboard
@app.route('/')
@login_required
def dashboard():
    if current_user.role != 'admin':
        return redirect(url_for('user_shop'))

    total_sales = sum(s.total for s in Sale.query.all())
    total_items = sum(p.quantity for p in Product.query.all())
    low_stock = Product.query.filter(Product.quantity<5).all()
    return render_template('dashboard.html', total_sales=total_sales,
                           total_items=total_items, low_stock=low_stock)

# Products CRUD
@app.route('/products')
@login_required
def products():
    if current_user.role != 'admin':
        return redirect(url_for('user_shop'))

    s = request.args.get('search')
    cid = request.args.get('category')
    q = Product.query
    if s: q = q.filter(Product.name.contains(s))
    if cid: q = q.filter_by(category_id=int(cid))
    return render_template('products.html', products=q.all(), categories=Category.query.all())

@app.route('/add_product', methods=['GET','POST'])
@login_required
def add_product():
    if current_user.role != 'admin':
        return redirect(url_for('user_shop'))

    cats = Category.query.all()
    if request.method=='POST':
        n = request.form['name']
        pr = float(request.form['price'])
        qt = int(request.form['quantity'])
        cid = int(request.form['category'])
        p = Product(name=n, price=pr, quantity=qt, category_id=cid)
        db.session.add(p)
        db.session.commit()
        return redirect(url_for('products'))
    return render_template('add_product.html', categories=cats)

@app.route('/update_product/<int:pid>', methods=['POST'])
@login_required
def update_product(pid):
    if current_user.role != 'admin':
        return "Forbidden", 403

    p = Product.query.get_or_404(pid)
    data = request.get_json()
    p.name = data['name']
    p.price = float(data['price'])
    p.quantity = int(data['quantity'])
    p.category_id = int(data['category_id'])
    db.session.commit()
    return '', 200

@app.route('/delete_product/<int:pid>', methods=['POST'])
@login_required
def delete_product(pid):
    if current_user.role != 'admin':
        return "Forbidden", 403

    p = Product.query.get_or_404(pid)
    db.session.delete(p)
    db.session.commit()
    return '', 200

# Sell (Admin or User)
@app.route('/sell', methods=['GET','POST'])
@login_required
def sell():
    prods = Product.query.all()
    if request.method=='POST':
        items=[]
        total=0
        for k,v in request.form.items():
            if k.startswith('product_') and v:
                try:
                    pid = int(k.split('_')[1])
                    qty = int(v)
                except ValueError:
                    continue
                if qty>0:
                    p = Product.query.get(pid)
                    if qty > p.quantity:
                        return f"Not enough stock for {p.name}"
                    items.append({'name':p.name,'qty':qty,'price':p.price,'total':p.price*qty})
                    total += p.price*qty
                    p.quantity -= qty
        if not items:
            return "No items selected"
        sale = Sale(items=json.dumps(items), total=total)
        db.session.add(sale)
        db.session.commit()
        route = 'user_receipt' if current_user.role=='user' else 'receipt'
        return redirect(url_for(route, sale_id=sale.id))
    return render_template('sell.html', products=prods)

# Receipts
@app.route('/receipt/<int:sale_id>')
@login_required
def receipt(sale_id):
    s = Sale.query.get_or_404(sale_id)
    items = json.loads(s.items)
    html = render_template('receipt.html', sale=s, items=items)
    pdf_path = f"receipt_{s.id}.pdf"
    WKHTMLTOPDF_PATH = r"C:\Program Files\wkhtmltopdf\bin\wkhtmltopdf.exe"
    try:
        config = pdfkit.configuration(wkhtmltopdf=WKHTMLTOPDF_PATH)
        pdfkit.from_string(html, pdf_path, configuration=config)
        return send_file(pdf_path, as_attachment=True)
    except Exception as e:
        print("PDF generation failed:", e)
        return html

@app.route('/user/receipt/<int:sale_id>')
@login_required
def user_receipt(sale_id):
    s = Sale.query.get_or_404(sale_id)
    items = json.loads(s.items)
    return render_template('user_receipt.html', sale=s, items=items)

# User shop
@app.route('/shop', methods=['GET','POST'])
@login_required
def user_shop():
    if current_user.role=='admin':
        return redirect(url_for('dashboard'))

    products = Product.query.filter(Product.quantity>0).all()
    if request.method=='POST':
        order=[]
        total=0
        for k,v in request.form.items():
            if k.startswith('product_') and v:
                pid=int(k.split('_')[1])
                qty=int(v)
                if qty>0:
                    p=Product.query.get(pid)
                    if qty>p.quantity:
                        return f"Not enough stock for {p.name}"
                    order.append({'name':p.name,'qty':qty,'price':p.price,'total':p.price*qty})
                    total += p.price*qty
                    p.quantity -= qty
        if not order: return "No items selected"
        sale = Sale(items=json.dumps(order), total=total)
        db.session.add(sale)
        db.session.commit()
        return redirect(url_for('user_receipt', sale_id=sale.id))
    return render_template('user_shop.html', products=products)

# Admin: Manage Users
@app.route('/users')
@login_required
def manage_users():
    if current_user.role != 'admin':
        return redirect(url_for('user_shop'))
    users = User.query.all()
    return render_template('users.html', users=users)

@app.route('/users/add', methods=['POST'])
@login_required
def add_user():
    if current_user.role != 'admin':
        return redirect(url_for('user_shop'))
    username = request.form['username']
    password = request.form['password']
    role = request.form.get('role', 'user')
    if User.query.filter_by(username=username).first():
        flash("Username already exists")
    else:
        new_user = User(username=username, role=role)
        new_user.set_password(password)
        db.session.add(new_user)
        db.session.commit()
    return redirect(url_for('manage_users'))

@app.route('/users/delete/<int:user_id>', methods=['POST'])
@login_required
def delete_user(user_id):
    if current_user.role != 'admin':
        return redirect(url_for('user_shop'))
    user = User.query.get_or_404(user_id)
    db.session.delete(user)
    db.session.commit()
    return redirect(url_for('manage_users'))

@app.route('/users/edit/<int:user_id>', methods=['GET','POST'])
@login_required
def edit_user(user_id):
    if current_user.role != 'admin':
        return redirect(url_for('user_shop'))
    user = User.query.get_or_404(user_id)
    if request.method=='POST':
        user.username = request.form['username']
        if request.form['password']:
            user.set_password(request.form['password'])
        user.role = request.form.get('role', 'user')
        db.session.commit()
        return redirect(url_for('manage_users'))
    return render_template('edit_user.html', user=user)

# ---------------- INITIAL DB ----------------
with app.app_context():
    db.create_all()
    if not User.query.filter_by(username='admin').first():
        admin = User(username='admin', role='admin')
        admin.set_password('admin123')
        db.session.add(admin)
        for name in ['Laptops','Phones','Accessories','Consoles']:
            if not Category.query.filter_by(name=name).first():
                db.session.add(Category(name=name))
        db.session.commit()

# ---------------- RUN ----------------
if __name__=='__main__':
    app.run(debug=True)
