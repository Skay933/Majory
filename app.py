from sentence_transformers import SentenceTransformer, util
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, flash
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
import pandas as pd
from flask import request, redirect, render_template, flash, url_for
from werkzeug.utils import secure_filename
from flask_mail import Message
from sqlalchemy import func
from flask_mail import Mail
import os, json

# Inisialisasi Aplikasi Flask
app = Flask(__name__)

app.config['MAIL_SERVER'] = 'smtp.gmail.com'
app.config['MAIL_PORT'] = 587
app.config['MAIL_USE_TLS'] = True
app.config['MAIL_USERNAME'] = 'riyanamagata@gmail.com'     # E-Mail Admin
app.config['MAIL_PASSWORD'] = 'uddtzuztwweulzat'       # Password APP E-Mail
app.config['MAIL_DEFAULT_SENDER'] = app.config['MAIL_USERNAME']

mail = Mail(app)

UPLOAD_FOLDER = "static/uploads"
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = 2 * 1024 * 1024   # 2 MB
ALLOWED_EXTENSIONS = {'csv', 'xlsx', 'xls'}
def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

# Kunci rahasia untuk sesi. Ganti dengan string yang rumit di produksi!
app.config['SECRET_KEY'] = 'kunci_super_rahasia_dan_sulit_ditebak' 

# --- Konfigurasi Database
app.config['SQLALCHEMY_DATABASE_URI'] = 'mysql+pymysql://root:@localhost/rekomendasi'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False 

db = SQLAlchemy(app)

# --- Konfigurasi Flask-Login ---
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login_form' # Rute yang akan dialihkan jika user belum login

@login_manager.user_loader
def load_user(user_id):
    """Fungsi ini dipanggil oleh Flask-Login untuk memuat objek user."""
    return User.query.get(int(user_id))


# --- Model Database (Merepresentasikan Tabel Users) ---
# UserMixin menambahkan properti dan metode penting untuk Flask-Login
class User(UserMixin, db.Model):
    __tablename__ = 'users' # Pastikan nama tabel sesuai dengan skema SQL Anda
    id_user = db.Column(db.Integer, primary_key=True)
    user_name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(255), unique=True, nullable=False)
    password = db.Column(db.String(255), nullable=False) # Menyimpan password yang sudah di-hash
    level = db.Column(db.Enum('admin', 'user'), default='user')
    
    def get_id(self):
        # Flask-Login memerlukan method ini
        return str(self.id_user)

    def __repr__(self):
        return f'<User {self.user_name}>'
 
class Dataset(db.Model):
    __tablename__ = "dataset"
    id_jurusan = db.Column(db.Integer, primary_key=True)
    jurusan = db.Column(db.String(150), nullable=False)
    minat = db.Column(db.Text, nullable=False)
    bert_embedding = db.Column(db.Text)

class HasilRekomendasi(db.Model):
    __tablename__ = 'hasil_rekomendasi'

    id_hasil = db.Column(db.Integer, primary_key=True)
    input_minat = db.Column(db.String(255), nullable=False)
    id_jurusan = db.Column(db.Integer, db.ForeignKey('dataset.id_jurusan'), nullable=False)
    id_user = db.Column(db.Integer, db.ForeignKey('users.id_user'), nullable=False)
    tanggal = db.Column(db.DateTime)

    user = db.relationship("User", backref="hasil_rekomendasi")
    jurusan_rel = db.relationship("Dataset", backref="hasil_rekomendasi")



class Laporan(db.Model):
    __tablename__ = 'laporan'
    id_laporan = db.Column(db.Integer, primary_key=True)
    id_user = db.Column(db.Integer, db.ForeignKey('users.id_user'))
    email = db.Column(db.String(255), nullable=False)
    tanggal = db.Column(db.DateTime)
    deskripsi_laporan = db.Column(db.Text, nullable=False)
    status = db.Column(db.Enum('Baru', 'Diproses', 'Selesai'), default='Baru')  # ✅ Tambah ini

    user = db.relationship("User", backref="laporan")

  
 
# Pastikan tabel dibuat di database (atau sudah di-import melalui Laragon)
with app.app_context():
    # Ini hanya untuk memastikan tabel ada, tapi biasanya sudah ada setelah Anda import .sql
    db.create_all()

@app.errorhandler(413)
def file_too_large(e):
    flash("Ukuran file terlalu besar! Maksimal 2 MB.", "error")
    return redirect(request.url)

# --- RUTE: Tampilan Form Login ---
@app.route('/')
@app.route('/login', methods=['GET'])
def login_form():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    # Asumsi file HTML Anda disimpan sebagai 'login.html'
    return render_template('login.html')

# --- RUTE: Proses Login ---
@app.route('/login', methods=['POST'])
def login():
    identifier = request.form.get('email')  # input bisa email atau username
    password = request.form.get('password')

    # Cari user berdasarkan email ATAU username
    user = User.query.filter(
        (User.email == identifier) | (User.user_name == identifier)
    ).first()

    if user and check_password_hash(user.password, password):
        login_user(user)
        flash('Login berhasil!', 'success')

        if user.level == "admin":
            return redirect(url_for('admin_dashboard'))
        return redirect(url_for('dashboard'))

    flash('Login Gagal. Email/Username atau Password salah.', 'error')
    return redirect(url_for('login'))


# --- RUTE: Registrasi User Baru (Optional: Tambahkan form registrasi di HTML Anda) ---
@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        user_name = request.form.get('user_name')
        email = request.form.get('email')
        password = request.form.get('password')
        confirm_password = request.form.get('confirm_password')

        # Cek password & konfirmasi password
        if password != confirm_password:
            flash('Password dan konfirmasi password tidak sama.', 'warning')
            return redirect(url_for('register'))

        # Cek apakah email sudah terdaftar
        if User.query.filter_by(email=email).first():
            flash('Email sudah terdaftar. Silakan gunakan email lain.', 'warning')
            return redirect(url_for('register'))

        # (Opsional) Cek apakah username sudah dipakai
        if User.query.filter_by(user_name=user_name).first():
            flash('Username sudah digunakan. Silakan pilih username lain.', 'warning')
            return redirect(url_for('register'))

        # Enkripsi Password sebelum disimpan
        hashed_password = generate_password_hash(password, method='pbkdf2:sha256')

        # Buat objek user baru
        new_user = User(
            user_name=user_name,
            email=email,
            password=hashed_password,
            level='user'
        )

        # Simpan ke database
        db.session.add(new_user)
        db.session.commit()

        flash('Akun berhasil dibuat! Silakan login.', 'success')
        return redirect(url_for('login_form'))

    return render_template('register.html')


# --- RUTE: Dashboard (Halaman setelah Login) ---
# --- RUTE: Dashboard User ---
@app.route('/dashboard')
@login_required
def dashboard():
    # Jika admin membuka /dashboard → redirect ke dashboard admin
    if current_user.level == "admin":
        return redirect(url_for('admin_dashboard'))

    return render_template("dashboard.html", user=current_user, rekomendasi=None)

# --- RUTE: Dashboard Admin ---
from sqlalchemy import func
from datetime import datetime, timedelta

@app.route('/admin/dashboard')
@login_required
def admin_dashboard():
    if current_user.level != "admin":
        flash("Anda tidak memiliki akses ke halaman admin!", "error")
        return redirect(url_for('dashboard'))

    # ─────────  COUNT DATA  ─────────
    total_users = User.query.count()
    total_riwayat = HasilRekomendasi.query.count()
    total_jurusan = Dataset.query.count()

    # ─────────  RIWAYAT TERBARU (LIMIT 5)  ─────────
    recent = (
        HasilRekomendasi.query
        .join(User)
        .order_by(HasilRekomendasi.tanggal.desc())
        .limit(5)
        .all()
    )

    # ─────────  GRAFIK AKTIVITAS 7 HARI ─────────
    today = datetime.today()
    seven_days_ago = today - timedelta(days=6)

    aktivitas = (
        db.session.query(
            func.date(HasilRekomendasi.tanggal).label("tanggal"),
            func.count().label("jumlah")
        )
        .filter(HasilRekomendasi.tanggal >= seven_days_ago)
        .group_by(func.date(HasilRekomendasi.tanggal))
        .order_by(func.date(HasilRekomendasi.tanggal))
        .all()
    )

    labels = [str(a.tanggal) for a in aktivitas]
    values = [a.jumlah for a in aktivitas]

    return render_template(
        "admin/dashboard.html",
        total_users=total_users,
        total_riwayat=total_riwayat,
        total_jurusan=total_jurusan,
        recent=recent,
        labels=labels,
        values=values,
    )


# --- RUTE: Admin History ---
@app.route('/admin/history')
@login_required
def admin_history():
    if current_user.level != "admin":
        flash("Anda tidak memiliki akses ke halaman admin!", "error")
        return redirect(url_for('dashboard'))

    # --- PAGINATION ---
    page = request.args.get('page', 1, type=int)
    per_page = 10

    # --- FILTER ---
    search = request.args.get('search', "")
    filter_date = request.args.get('date', "")

    # JOIN KE USER & DATASET (jurusan)
    query = HasilRekomendasi.query.join(User).join(Dataset)

    # Filter berdasarkan username
    if search:
        query = query.filter(User.user_name.ilike(f"%{search}%"))

    # Filter berdasarkan tanggal
    if filter_date:
        query = query.filter(func.date(HasilRekomendasi.tanggal) == filter_date)

    # Urutkan terbaru → lama + pagination
    pagination = query.order_by(HasilRekomendasi.tanggal.desc()).paginate(
        page=page, per_page=per_page
    )

    return render_template(
        "admin/history.html",
        riwayat=pagination.items,
        pagination=pagination,
        search=search,
        filter_date=filter_date
    )

# --- RUTE: Admin Laporan ---
@app.route("/admin/laporan")
@login_required
def admin_laporan():
    if current_user.level != "admin":
        return redirect(url_for("dashboard"))

    page = request.args.get('page', 1, type=int)
    laporan = Laporan.query.join(User).order_by(Laporan.tanggal.desc()).paginate(page=page, per_page=6)

    return render_template("admin/laporan.html", laporan=laporan.items, pagination=laporan)

@app.route("/admin/laporan/update/<int:id_laporan>", methods=["POST"])
@login_required
def update_laporan(id_laporan):
    laporan = Laporan.query.get_or_404(id_laporan)
    laporan.status = request.form.get("status")
    db.session.commit()

    flash("Status laporan berhasil diperbarui!", "success")
    return redirect(url_for("admin_laporan"))


@app.route("/admin/laporan/delete/<int:id_laporan>", methods=["POST"])
@login_required
def hapus_laporan(id_laporan):
    data = Laporan.query.get_or_404(id_laporan)
    db.session.delete(data)
    db.session.commit()
    flash("Laporan berhasil dihapus!", "success")
    return redirect(url_for("admin_laporan"))

# --- RUTE: Admin Unggah Dataset ---
@app.route("/admin/upload-dataset", methods=["GET", "POST"])
def upload_dataset():
    from sentence_transformers import SentenceTransformer
    import json

    bert_model = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")

    if request.method == "POST":
        file = request.files["file"]

        if file.filename == "":
            flash("Tidak ada file yang dipilih!", "error")
            return redirect(request.url)

        if file and allowed_file(file.filename):
            filename = secure_filename(file.filename)
            filepath = os.path.join(app.config["UPLOAD_FOLDER"], filename)
            file.save(filepath)

            # proses baca
            df = pd.read_csv(filepath) if filename.endswith(".csv") else pd.read_excel(filepath)

            if not {"jurusan", "minat"}.issubset(df.columns):
                flash("File tidak sesuai format template!", "error")
                return redirect(request.url)

            for _, row in df.iterrows():
                # Encode BERT sekali saja saat upload file
                embedding = bert_model.encode(row["minat"]).tolist()

                new_dataset = Dataset(
                    jurusan=row["jurusan"],
                    minat=row["minat"],
                    bert_embedding=json.dumps(embedding)  # <-- simpan list sebagai JSON
                )
                db.session.add(new_dataset)

            db.session.commit()
            flash("Dataset berhasil diunggah dan embedding BERT tersimpan!", "success")
            return redirect(url_for("upload_dataset"))

    datasets = Dataset.query.all()
    return render_template("admin/upload_dataset.html", datasets=datasets)



@app.route("/admin/delete-dataset/<int:id>")
def delete_dataset(id):
    data = Dataset.query.get(id)
    db.session.delete(data)
    db.session.commit()

    flash("Dataset berhasil dihapus!", "success")
    return redirect(url_for("upload_dataset"))

from sentence_transformers import SentenceTransformer
bert_model = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")

@app.route("/admin/add-dataset", methods=["POST"])
def add_dataset():
    jurusan = request.form["jurusan"]
    minat = request.form["minat"]

    embedding = bert_model.encode(minat).tolist()

    new_data = Dataset(
        jurusan=jurusan,
        minat=minat,
        bert_embedding=json.dumps(embedding)
    )

    db.session.add(new_data)
    db.session.commit()
    flash("Dataset berhasil ditambahkan!", "success")
    return redirect(url_for("upload_dataset"))


@app.route("/admin/edit-dataset", methods=["POST"])
def edit_dataset():
    id_jurusan = request.form["id_jurusan"]
    jurusan = request.form["jurusan"]
    minat = request.form["minat"]

    dataset = Dataset.query.get(id_jurusan)
    dataset.jurusan = jurusan
    dataset.minat = minat
    dataset.bert_embedding = json.dumps(bert_model.encode(minat).tolist())

    db.session.commit()
    flash("Dataset berhasil diperbarui!", "success")
    return redirect(url_for("upload_dataset"))


@app.route("/admin/manage-admin")
def admin_manage_admin():
    admins = User.query.filter_by(level="admin").all()
    return render_template("admin/admin_manage_admin.html", admins=admins)

@app.route("/admin/tambah-admin", methods=["POST"])
def tambah_admin():
    username = request.form["username"]
    email = request.form["email"]
    password = generate_password_hash(request.form["password"])

    new_admin = User(
        user_name=username,
        email=email,
        password=password,
        level="admin"
    )

    db.session.add(new_admin)
    db.session.commit()
    flash("Admin berhasil ditambahkan!", "success")
    return redirect(url_for("admin_manage_admin"))

@app.route("/admin/hapus-admin/<int:id>")
def hapus_admin(id):
    user = User.query.get(id)

    if user.id_user == current_user.id_user:
        flash("Tidak dapat menghapus akun Anda sendiri!", "error")
        return redirect(url_for("admin_manage_admin"))

    db.session.delete(user)
    db.session.commit()
    flash("Admin berhasil dihapus!", "success")
    return redirect(url_for("admin_manage_admin"))

@app.route("/admin/ubah-password-saya", methods=["POST"])
@login_required
def ubah_password_saya():
    new_pass = request.form.get("new_password")
    confirm_pass = request.form.get("confirm_password")

    if new_pass != confirm_pass:
        flash("Konfirmasi password tidak cocok!", "error")
        return redirect(url_for("kelola_admin"))

    current_user.password = generate_password_hash(new_pass)
    db.session.commit()

    flash("Password Anda berhasil diubah!", "success")
    return redirect(url_for("kelola_admin"))


# --- RUTE: Logout ---
@app.route('/logout')
@login_required
def logout():
    logout_user()
    flash('Anda telah logout.', 'info')
    return redirect(url_for('login_form'))

from itsdangerous import URLSafeTimedSerializer

# Token generator untuk reset password
serializer = URLSafeTimedSerializer(app.config['SECRET_KEY'])

# --- RUTE: Halaman Lupa Password ---
@app.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    if request.method == 'POST':
        email = request.form.get('email')

        #  Cek apakah email ada di database
        user = User.query.filter_by(email=email).first()

        if not user:
            flash("Email tidak ditemukan!", "error")
            return redirect(url_for('forgot_password'))

        #  Generate token reset password
        token = serializer.dumps(email, salt="reset-password")

        #  Buat URL reset password
        reset_link = url_for('reset_password', token=token, _external=True)

        #  Kirim email reset password
        msg = Message(
            subject='Reset Password — Majory App',
            sender='riyanamagata@gmail.com',
            recipients=[email]
        )
        msg.body = f"""
Halo, {user.user_name} 👋

Kami menerima permintaan untuk reset password akun Anda.

Klik link di bawah untuk mengatur password baru:

{reset_link}

Link hanya berlaku selama 30 menit.

Jika Anda tidak meminta reset password, abaikan email ini.
"""
        mail.send(msg)

        flash("Link reset password telah dikirim ke email Anda.", "success")
        return redirect(url_for('login_form'))

    return render_template('forgot-password.html')

# --- RUTE: Reset Password dari Link Token ---
@app.route('/reset-password/<token>', methods=['GET', 'POST'])
def reset_password(token):
    try:
        email = serializer.loads(token, salt="reset-password", max_age=1800)
    except:
        flash("Token tidak valid atau sudah kadaluarsa!", "error")
        return redirect(url_for('forgot_password'))

    if request.method == 'POST':
        new_password = request.form.get('password')
        confirm_password = request.form.get('confirm_password')

        #  Validasi: password dan konfirmasi harus sama
        if new_password != confirm_password:
            flash("Password tidak sama! Silakan coba lagi.", "error")
            return redirect(url_for('reset_password', token=token))

        #  Jika password valid, update password user
        user = User.query.filter_by(email=email).first()
        user.password = generate_password_hash(new_password)
        db.session.commit()

        flash("Password berhasil diubah. Silakan login.", "success")
        return redirect(url_for('login_form'))

    return render_template('reset-password.html', token=token)

# --- RUTE: Proses Rekomendasi Jurusan ---
@app.route("/rekomendasi", methods=["POST"])
@login_required
def rekomendasi():
    minat_input = request.form.get("minat")

    if not minat_input.strip() or not minat_input.strip():
        flash("Input tidak boleh kosong!", "error")
        return redirect(url_for("dashboard"))

    data = Dataset.query.all()

    #  Siapkan dataframe tapi tanpa embedding BERT
    df = pd.DataFrame([(d.id_jurusan, d.jurusan, d.minat, d.bert_embedding)
                       for d in data],
                      columns=["id_jurusan", "jurusan", "minat", "bert_embedding"])

    # ==== TF-IDF (tetap dihitung setiap input user, ini ringan) ====
    vectorizer = TfidfVectorizer()
    X_tfidf = vectorizer.fit_transform(df['minat'])
    x_tfidf = vectorizer.transform([minat_input])
    sim_tfidf = cosine_similarity(x_tfidf, X_tfidf).flatten()

    # ==== BERT hanya encode input user ====
    import json
    bert_model = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")
    x_bert = bert_model.encode(minat_input)

    sim_bert = []
    for emb in df["bert_embedding"]:
        emb_array = json.loads(emb)
        sim_bert.append(util.cos_sim(x_bert, emb_array)[0].item())

    sim_bert = pd.Series(sim_bert)

    # ==== Hybrid scoring ====
    max_tfidf = sim_tfidf.max()
    alpha = min(1, max_tfidf * 2)
    beta = 1 - alpha
    df["final_score"] = alpha * sim_tfidf + beta * sim_bert

    top_hybrid = df.sort_values(by="final_score", ascending=False).head(5)

    if top_hybrid.empty or top_hybrid.iloc[0]["final_score"] < 0.22:
        flash("Tidak ditemukan rekomendasi berdasarkan input tersebut.", "error")
        return render_template("dashboard.html", rekomendasi=None)

    # ✅ Simpan hasil ke database
    hasil = HasilRekomendasi(
        input_minat=minat_input,
        id_jurusan=int(top_hybrid.iloc[0]["id_jurusan"]),
        id_user=current_user.id_user,
        tanggal=datetime.now()
    )
    db.session.add(hasil)
    db.session.commit()

    return render_template("dashboard.html", rekomendasi=top_hybrid)

@app.route('/lapor', methods=['GET', 'POST'])
@login_required
def lapor_kendala():
    if request.method == "POST":
        email = request.form.get("email")
        deskripsi = request.form.get("description")

        if not deskripsi:  # validasi form
            flash("Deskripsi laporan wajib diisi!", "error")
            return redirect(url_for("lapor_kendala"))

        laporan = Laporan(
            id_user=current_user.id_user,     #  sesuai nama kolom
            email=email if email else current_user.email,  # jika tidak diisi pakai email user
            tanggal=datetime.utcnow(),
            deskripsi_laporan=deskripsi,
            status="Baru"
        )

        db.session.add(laporan)
        db.session.commit()

        flash("Laporan berhasil dikirim! Tim kami akan menindaklanjuti.", "success")
        return redirect(url_for("dashboard"))

    return render_template("lapor_kendala.html")

@app.route('/riwayat')
@login_required
def riwayat():
    history = (
        HasilRekomendasi.query
        .filter_by(id_user=current_user.id_user)
        .order_by(HasilRekomendasi.tanggal.desc())
        .all()
    )

    return render_template("riwayat.html", history=history)

@app.route('/ubah_password', methods=['GET', 'POST'])
@login_required
def ubah_password():
    if request.method == "POST":
        old = request.form['old_password']
        new = request.form['new_password']
        confirm = request.form['confirm_password']

        if not check_password_hash(current_user.password, old):
            flash("Password lama salah!", "error")
            return redirect(url_for("ubah_password"))

        if new != confirm:
            flash("Konfirmasi password tidak cocok!", "error")
            return redirect(url_for("ubah_password"))

        current_user.password = generate_password_hash(new)
        db.session.commit()

        flash("Password berhasil diperbarui!", "success")
        return redirect(url_for("dashboard"))

    return render_template("ubah_password.html")





if __name__ == '__main__':
    app.run(debug=True)