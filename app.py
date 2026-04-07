import os
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify
from flask_login import LoginManager, login_user, logout_user, login_required, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from models import db, User, Product

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'ev-dunyasi-gizli-anahtar-2025')
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///evdunyasi.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['UPLOAD_FOLDER'] = os.path.join(os.path.dirname(__file__), 'uploads')
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

db.init_app(app)
login_manager = LoginManager(app)
login_manager.login_view = 'giris'
login_manager.login_message = 'Lütfen giriş yapın.'

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

def veritabani_olustur():
    db.create_all()
    if not User.query.filter_by(username='admin').first():
        admin = User(username='admin',
                     password=generate_password_hash('admin123'),
                     is_admin=True)
        db.session.add(admin)
        db.session.commit()
        print('✓ Varsayılan admin oluşturuldu (admin / admin123)')

with app.app_context():
    veritabani_olustur()

# ── AUTH ──────────────────────────────────────────────────
@app.route('/giris', methods=['GET', 'POST'])
def giris():
    if current_user.is_authenticated:
        return redirect(url_for('sorgula'))
    if request.method == 'POST':
        u = User.query.filter_by(username=request.form['username']).first()
        if u and check_password_hash(u.password, request.form['password']):
            login_user(u)
            return redirect(url_for('admin_dashboard' if u.is_admin else 'sorgula'))
        flash('Kullanıcı adı veya şifre hatalı!', 'danger')
    return render_template('login.html')

@app.route('/cikis')
@login_required
def cikis():
    logout_user()
    return redirect(url_for('giris'))

@app.route('/sifre-degistir', methods=['GET', 'POST'])
@login_required
def sifre_degistir():
    if request.method == 'POST':
        mevcut = request.form['mevcut_sifre']
        yeni = request.form['yeni_sifre']
        tekrar = request.form['yeni_sifre_tekrar']
        if not check_password_hash(current_user.password, mevcut):
            flash('Mevcut şifre hatalı!', 'danger')
        elif len(yeni) < 6:
            flash('Yeni şifre en az 6 karakter olmalı!', 'warning')
        elif yeni != tekrar:
            flash('Yeni şifreler eşleşmiyor!', 'warning')
        else:
            current_user.password = generate_password_hash(yeni)
            db.session.commit()
            flash('Şifreniz güncellendi!', 'success')
            return redirect(url_for('sorgula'))
    return render_template('sifre_degistir.html')

# ── SORGULAMA ─────────────────────────────────────────────
@app.route('/')
@app.route('/sorgula')
@login_required
def sorgula():
    return render_template('index.html')

@app.route('/api/sorgula')
@login_required
def api_sorgula():
    q = request.args.get('q', '').strip()
    if not q:
        return jsonify({'hata': 'Kod giriniz'}), 400
    # Önce barkod, sonra stok kodu
    urun = Product.query.filter_by(barcode=q).first()
    if not urun:
        urun = Product.query.filter_by(stock_code=q).first()
    if not urun:
        # Parçalı arama (LIKE)
        urun = Product.query.filter(
            (Product.stock_code.ilike(f'%{q}%')) |
            (Product.barcode.ilike(f'%{q}%')) |
            (Product.name.ilike(f'%{q}%'))
        ).first()
    if not urun:
        return jsonify({'hata': 'Ürün bulunamadı'}), 404
    fiyatlar = []
    if urun.price_cash:
        fiyatlar.append({'tip': 'Peşin Fiyat', 'toplam': urun.price_cash, 'aylik': None, 'taksit': None})
    for ts, fiyat in [(3, urun.price_3), (6, urun.price_6), (9, urun.price_9), (12, urun.price_12)]:
        if fiyat:
            fiyatlar.append({'tip': f'{ts} Taksit', 'toplam': fiyat, 'aylik': round(fiyat / ts, 2), 'taksit': ts})
    return jsonify({
        'ad': urun.name,
        'stok_kodu': urun.stock_code,
        'barkod': urun.barcode or '',
        'birim': urun.unit or 'adet',
        'fiyatlar': fiyatlar
    })

# ── BARKOD ATAMA (Admin) ─────────────────────────────────
@app.route('/admin/barkod-ata')
@login_required
def barkod_ata():
    if not current_user.is_admin:
        return redirect(url_for('sorgula'))
    urunler = Product.query.order_by(Product.name).all()
    return render_template('admin/barkod_ata.html', urunler=urunler)

@app.route('/api/barkod-ata', methods=['POST'])
@login_required
def api_barkod_ata():
    if not current_user.is_admin:
        return jsonify({'hata': 'Yetkiniz yok'}), 403
    data = request.get_json()
    urun_id = data.get('urun_id')
    barkod = data.get('barkod', '').strip()
    if not urun_id or not barkod:
        return jsonify({'hata': 'Ürün ve barkod gerekli'}), 400
    # Barkod başka üründe var mı?
    mevcut = Product.query.filter_by(barcode=barkod).first()
    if mevcut and mevcut.id != int(urun_id):
        return jsonify({'hata': f'Bu barkod zaten "{mevcut.name}" ürününe atanmış'}), 409
    urun = Product.query.get(int(urun_id))
    if not urun:
        return jsonify({'hata': 'Ürün bulunamadı'}), 404
    urun.barcode = barkod
    urun.updated_at = datetime.utcnow()
    db.session.commit()
    return jsonify({'mesaj': f'Barkod atandı: {urun.name} → {barkod}', 'urun_ad': urun.name})

@app.route('/api/barkod-sil', methods=['POST'])
@login_required
def api_barkod_sil():
    if not current_user.is_admin:
        return jsonify({'hata': 'Yetkiniz yok'}), 403
    data = request.get_json()
    urun_id = data.get('urun_id')
    urun = Product.query.get(int(urun_id))
    if not urun:
        return jsonify({'hata': 'Ürün bulunamadı'}), 404
    urun.barcode = None
    urun.updated_at = datetime.utcnow()
    db.session.commit()
    return jsonify({'mesaj': f'Barkod silindi: {urun.name}'})

# ── ADMIN ─────────────────────────────────────────────────
@app.route('/admin')
@login_required
def admin_dashboard():
    if not current_user.is_admin:
        return redirect(url_for('sorgula'))
    urun_sayisi = Product.query.count()
    barkodlu = Product.query.filter(Product.barcode.isnot(None)).count()
    kullanici_sayisi = User.query.count()
    return render_template('admin/dashboard.html',
                           urun_sayisi=urun_sayisi, barkodlu=barkodlu,
                           kullanici_sayisi=kullanici_sayisi)

@app.route('/admin/kullanicilar', methods=['GET', 'POST'])
@login_required
def admin_kullanicilar():
    if not current_user.is_admin:
        return redirect(url_for('sorgula'))
    if request.method == 'POST':
        username = request.form['username'].strip()
        password = request.form['password']
        is_admin = 'is_admin' in request.form
        if User.query.filter_by(username=username).first():
            flash('Bu kullanıcı adı zaten var!', 'danger')
        elif len(password) < 6:
            flash('Şifre en az 6 karakter olmalı!', 'warning')
        else:
            u = User(username=username, password=generate_password_hash(password), is_admin=is_admin)
            db.session.add(u)
            db.session.commit()
            flash(f'"{username}" kullanıcısı oluşturuldu.', 'success')
    users = User.query.order_by(User.created_at.desc()).all()
    return render_template('admin/users.html', users=users)

@app.route('/admin/kullanici-sil/<int:uid>')
@login_required
def admin_kullanici_sil(uid):
    if not current_user.is_admin:
        return redirect(url_for('sorgula'))
    u = User.query.get(uid)
    if u and u.id != current_user.id:
        db.session.delete(u)
        db.session.commit()
        flash(f'"{u.username}" silindi.', 'info')
    elif u and u.id == current_user.id:
        flash('Kendinizi silemezsiniz!', 'danger')
    return redirect(url_for('admin_kullanicilar'))

@app.route('/admin/excel-yukle', methods=['GET', 'POST'])
@login_required
def admin_excel_yukle():
    if not current_user.is_admin:
        return redirect(url_for('sorgula'))
    ozet = None
    if request.method == 'POST':
        f = request.files.get('excel')
        if not f or not f.filename.endswith(('.xlsx', '.xls')):
            flash('Lütfen geçerli bir Excel dosyası yükleyin.', 'danger')
            return redirect(url_for('admin_excel_yukle'))
        path = os.path.join(app.config['UPLOAD_FOLDER'], secure_filename(f.filename))
        f.save(path)
        try:
            from openpyxl import load_workbook
            wb = load_workbook(path, read_only=True)
            ws = wb.active
            eklenen, guncellenen, hatali = 0, 0, 0
            for row in ws.iter_rows(min_row=2, values_only=True):
                if not row or not row[0]:
                    continue
                stok = str(row[0]).strip()
                ad = str(row[1]).strip() if row[1] else stok
                def flt(v):
                    if v is None:
                        return None
                    try:
                        return float(v)
                    except:
                        return None
                p_cash = flt(row[2] if len(row) > 2 else None)
                p_3 = flt(row[3] if len(row) > 3 else None)
                p_6 = flt(row[4] if len(row) > 4 else None)
                p_9 = flt(row[5] if len(row) > 5 else None)
                p_12 = flt(row[6] if len(row) > 6 else None)
                birim = str(row[7]).strip() if len(row) > 7 and row[7] else 'adet'
                barkod = str(row[8]).strip() if len(row) > 8 and row[8] else None

                urun = Product.query.filter_by(stock_code=stok).first()
                if urun:
                    urun.name = ad
                    urun.price_cash = p_cash
                    urun.price_3 = p_3
                    urun.price_6 = p_6
                    urun.price_9 = p_9
                    urun.price_12 = p_12
                    urun.unit = birim
                    if barkod:
                        urun.barcode = barkod
                    urun.updated_at = datetime.utcnow()
                    guncellenen += 1
                else:
                    urun = Product(stock_code=stok, name=ad, price_cash=p_cash,
                                   price_3=p_3, price_6=p_6, price_9=p_9, price_12=p_12,
                                   unit=birim, barcode=barkod)
                    db.session.add(urun)
                    eklenen += 1
            db.session.commit()
            wb.close()
            ozet = {'eklenen': eklenen, 'guncellenen': guncellenen, 'hatali': hatali}
            flash(f'Excel yüklendi: {eklenen} yeni, {guncellenen} güncellendi.', 'success')
        except Exception as e:
            flash(f'Excel işlenirken hata: {str(e)}', 'danger')
        finally:
            if os.path.exists(path):
                os.remove(path)
    return render_template('admin/upload.html', ozet=ozet)

# ── HATA SAYFALARI ────────────────────────────────────────
@app.errorhandler(404)
def sayfa_bulunamadi(e):
    return render_template('hata.html', kod=404, mesaj='Sayfa bulunamadı'), 404

@app.errorhandler(500)
def sunucu_hatasi(e):
    return render_template('hata.html', kod=500, mesaj='Sunucu hatası'), 500

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=True)
